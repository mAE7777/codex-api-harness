"""Measure local gateway latency and ledger throughput with a synthetic provider."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import math
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import tempfile
import threading
import time

from evals.lab import GENERATE, NOON, PAYLOAD, TOKEN, USAGE, context_lab, post, serving
from gateway import make_server
from guard import Ledger

PERCENTILES = (50, 95, 99)
LIMITERS = {
    "reserve_dispatch_settle_ms": "SQLite WAL commits and durable witness replacement on the VM filesystem, plus daily-pool scans as history grows.",
    "ledger_cycles_per_second": "One ledger writer serializes transactions and witness updates; workers contend on the same mutex and share the filesystem.",
    "direct_ms": "Synthetic response over a fresh loopback TCP connection with Python HTTP handling; no inference, TLS, or WAN.",
    "gateway_ms": "The above plus a second loopback provider request for token count, policy and controls, request-control scheduling, and durable accounting.",
    "gateway_added_ms": "Paired difference of gateway and direct percentiles for these local request paths; not a percentile of individual request differences.",
}


def clock():
    return NOON


def latency(samples):
    ordered = sorted(samples)
    return {f"p{p}": round(ordered[math.ceil(len(ordered) * p / 100) - 1] / 1e6, 6)
            for p in PERCENTILES} if ordered else {}


def summary(values):
    return {name: round(value, 6) for name, value in (
        ("median", statistics.median(values)), ("min", min(values)), ("max", max(values)),
        ("stdev", statistics.stdev(values)),
    )}


def verify(ledger, expected):
    actual = ledger.db.execute(
        "SELECT COUNT(*),COALESCE(SUM(actual),0) FROM requests WHERE phase='settled' AND reserved=15 AND actual=9"
    ).fetchone()
    if actual != (expected, 9 * expected) or ledger.status() != {
        "requests": expected, "unresolved": 0, "paused": False
    }:
        raise RuntimeError(f"ledger work mismatch: expected {expected} settled cycles, found {actual}")


def commits(ledger):
    """Witnessed commits so far: each costs one WAL fsync and two witness fsyncs."""
    return ledger.db.execute("SELECT sequence FROM meta").fetchone()[0]


def ledger_trial(workers, per_worker, warmup):
    with tempfile.TemporaryDirectory() as directory:
        ledger = Ledger(directory, initialize=True, clock=clock)
        ledger.pause(False)
        ceiling = 15 * (warmup + workers * per_worker + 1)
        try:
            def cycle():
                start = time.perf_counter_ns()
                identity = ledger.reserve_daily("B", ceiling, 15, PAYLOAD)
                ledger.dispatch_daily(identity)
                ledger.settle(identity, 9)
                return time.perf_counter_ns() - start

            warmup_errors = []
            for _ in range(warmup):
                try:
                    cycle()
                except Exception as error:
                    warmup_errors.append(type(error).__name__)

            first = commits(ledger)
            starts = []
            barrier = threading.Barrier(workers + 1, action=lambda: starts.append(time.perf_counter_ns()), timeout=10)

            def worker():
                barrier.wait()
                samples, errors = [], []
                for _ in range(per_worker):
                    try:
                        samples.append(cycle())
                    except Exception as error:
                        errors.append(type(error).__name__)
                return samples, errors

            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(worker) for _ in range(workers)]
                barrier.wait()
                rows = [future.result() for future in futures]
                elapsed = (time.perf_counter_ns() - starts[0]) / 1e9

            samples = [sample for group, _ in rows for sample in group]
            errors = warmup_errors + [error for _, group in rows for error in group]
            work_verified = True
            try:
                verify(ledger, warmup + workers * per_worker)
            except RuntimeError:
                work_verified = False
            return {"completed": len(samples), "errors": len(errors), "error_types": sorted(set(errors)),
                    "work_verified": work_verified, "latency_ms": latency(samples),
                    "cycles_per_second": round(len(samples) / elapsed, 6),
                    "commits_per_cycle": round((commits(ledger) - first) / max(1, len(samples)), 6)}
        finally:
            ledger.close()


def gateway_trial(requests, warmup, gateway_first):
    with tempfile.TemporaryDirectory() as directory, context_lab(
        Path(directory), clock, 15 * (requests + warmup + 1)
    ) as lab:
        server = make_server(lab.root, lab.ledger, port=0, transport=lab.provider.transport)
        server.broker.clock = clock
        with serving(server) as gateway_port:
            sides = {
                "direct": (lab.provider.port, {}),
                "gateway": (gateway_port, {"Authorization": "Bearer " + TOKEN}),
            }
            order = ("gateway", "direct") if gateway_first else ("direct", "gateway")

            def sample(side):
                endpoint, headers = sides[side]
                start = time.perf_counter_ns()
                conn, response = post(endpoint, GENERATE, PAYLOAD, headers)
                try:
                    raw = response.read()
                    elapsed = time.perf_counter_ns() - start
                    if response.status != 200 or json.loads(raw) != {"output": [], "usage": USAGE}:
                        raise RuntimeError(f"invalid {side} response (HTTP {response.status})")
                    return elapsed
                finally:
                    conn.close()

            errors = {side: [] for side in sides}
            for _ in range(warmup):
                for side in order:
                    try:
                        sample(side)
                    except Exception as error:
                        errors[side].append(type(error).__name__)
            results = {}
            for side in order:
                first = commits(lab.ledger)
                samples = []
                for _ in range(requests):
                    try:
                        samples.append(sample(side))
                    except Exception as error:
                        errors[side].append(type(error).__name__)
                results[side] = {"completed": len(samples), "errors": len(errors[side]),
                                 "error_types": sorted(set(errors[side])), "latency_ms": latency(samples),
                                 "commits_per_request": round((commits(lab.ledger) - first) / max(1, len(samples)), 6)}

        provider_calls = {"count": lab.provider.count_calls, "generation": lab.provider.generation_calls}
        work_verified = provider_calls == {"count": requests + warmup, "generation": 2 * (requests + warmup)}
        try:
            verify(lab.ledger, requests + warmup)
        except RuntimeError:
            work_verified = False
        return {"order": order, **results, "provider_calls_with_warmup": provider_calls,
                "work_verified": work_verified}


def machine():
    cpu = platform.processor() or platform.machine()
    info = Path("/proc/cpuinfo")
    if info.is_file():
        cpu = next((line.partition(":")[2].strip() for line in info.read_text().splitlines()
                    if line.startswith("model name")), cpu)
    elif platform.system() == "Darwin":
        try:
            result = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True)
        except FileNotFoundError:
            pass
        else:
            if result.returncode == 0:
                cpu = result.stdout.strip() or cpu
    return {"os": platform.system(), "kernel": platform.release(), "arch": platform.machine(),
            "cpu": cpu, "logical_cpus": os.cpu_count(),
            "available_cpus": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count(),
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "load_average_at_start": os.getloadavg(),
            "temp_fs_block_bytes": os.statvfs(tempfile.gettempdir()).f_frsize}


def run(trials, requests, cycles, workers, warmup):
    report = {"version": 1, "measured_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
              "machine": machine(),
              "workload": {"trials": trials, "http_requests_per_side": requests,
                           "cycles_per_worker": cycles, "contention_workers": workers, "warmup": warmup,
                           "warmup_unit": "cycles per ledger trial; requests per HTTP side"},
              "limiters": LIMITERS, "trials": []}
    for index in range(trials):
        if index % 2:
            contended = ledger_trial(workers, cycles, warmup)
            serial = ledger_trial(1, cycles, warmup)
        else:
            serial = ledger_trial(1, cycles, warmup)
            contended = ledger_trial(workers, cycles, warmup)
        paired = gateway_trial(requests, warmup, gateway_first=bool(index % 2))
        report["trials"].append({"serial": serial, "contended": contended, "http": paired})

    rows = report["trials"]
    report["errors"] = sum(row["serial"]["errors"] + row["contended"]["errors"]
                           + row["http"]["direct"]["errors"] + row["http"]["gateway"]["errors"] for row in rows)
    report["invalid_trials"] = sum(not all(row[k]["work_verified"] for k in ("serial", "contended", "http"))
                                   for row in rows)
    if report["errors"] or report["invalid_trials"]:
        return report
    report["summary"] = {
        "reserve_dispatch_settle_ms": {k: summary([r["serial"]["latency_ms"][k] for r in rows])
                                      for k in rows[0]["serial"]["latency_ms"]},
        "ledger_cycles_per_second": {side: summary([r[side]["cycles_per_second"] for r in rows])
                                     for side in ("serial", "contended")},
        "ledger_commits_per_cycle": summary([r["serial"]["commits_per_cycle"] for r in rows]),
        "gateway_commits_per_request": summary([r["http"]["gateway"]["commits_per_request"] for r in rows]),
    }
    for side in ("direct", "gateway"):
        report["summary"][side + "_ms"] = {k: summary([r["http"][side]["latency_ms"][k] for r in rows])
                                           for k in rows[0]["http"][side]["latency_ms"]}
    report["summary"]["gateway_added_ms"] = {
        k: summary([r["http"]["gateway"]["latency_ms"][k] - r["http"]["direct"]["latency_ms"][k] for r in rows])
        for k in rows[0]["http"]["gateway"]["latency_ms"]
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--requests", type=int, default=60, help="timed requests per HTTP side and trial")
    parser.add_argument("--cycles", type=int, default=100, help="timed cycles per ledger worker per trial")
    parser.add_argument("--workers", type=int, default=4, help="threads in the contended ledger trial")
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--output", type=Path, help="also write the full JSON report here")
    args = parser.parse_args()
    if args.trials < 5 or min(args.requests, args.cycles, args.warmup) < 1 or not 2 <= args.workers <= 64:
        parser.error("require at least 5 trials, positive request/cycle/warmup counts and 2–64 workers")
    report = run(args.trials, args.requests, args.cycles, args.workers, args.warmup)
    raw = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(raw)
        print(json.dumps({k: v for k, v in report.items() if k not in {"trials", "limiters"}}, indent=2))
    else:
        print(raw, end="")
    return int(bool(report["errors"] or report["invalid_trials"]))


if __name__ == "__main__":
    raise SystemExit(main())
