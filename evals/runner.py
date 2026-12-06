"""Execute validated local scenarios and grade recorded effects."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import http.client
import json
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from evals.lab import COUNT, MIDNIGHT, NOON, PAYLOAD, context_lab
from guard import Denied, canonical, pool_info

CASES = Path(__file__).with_name("cases.json")
SOURCE = "client+loopback-provider+ledger"
FIELDS = {"result", "count_calls", "generation_calls", "success_headers", "success_bodies",
          "dispatch_holds", "relay_actuals", "requests", "carryovers", "remaining"}


def validate(cases):
    """Reject unknown fields, events and observation references before execution."""
    def require(condition, path):
        if not condition:
            raise ValueError(f"invalid eval case data at {path}")

    def bounded(value, low, high):
        return type(value) is int and low <= value <= high

    require(isinstance(cases, list) and bool(cases), "cases")
    ids = set()
    for i, case in enumerate(cases):
        path = f"cases[{i}]"
        require(isinstance(case, dict) and set(case) == {
            "id", "initial_state", "trusted_events", "required_effects", "forbidden_effects",
            "observation_source", "grader"}, path)
        name = case["id"]
        require(isinstance(name, str) and name and set(name) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")
                and name not in ids, path + ".id")
        ids.add(name)
        state = case["initial_state"]
        require(isinstance(state, dict) and set(state) == {"ceiling", "clock", "repeated_errors"}
                and bounded(state["ceiling"], 1, 10_000) and state["clock"] in ("noon", "before-midnight")
                and bounded(state["repeated_errors"], 0, 32), path + ".initial_state")
        events = case["trusted_events"]
        require(isinstance(events, list) and 0 < len(events) <= 32, path + ".trusted_events")
        for j, event in enumerate(events):
            require(isinstance(event, dict) and (
                set(event) == {"request"} and event["request"] in ("success", "cancel", "missing-usage",
                    "malformed-usage", "crash", "invalid-count", "count-crosses-midnight")
                or set(event) == {"clock_offset"} and bounded(event["clock_offset"], -60, 60)
                or set(event) == {"race"} and bounded(event["race"], 2, 32)
                or set(event) == {"action"} and event["action"] in ("restart", "change-policy")
            ), f"{path}.trusted_events[{j}]")
        covered = set()
        for category in ("required_effects", "forbidden_effects"):
            effects = case[category]
            require(isinstance(effects, list) and bool(effects), f"{path}.{category}")
            for j, effect in enumerate(effects):
                require(isinstance(effect, dict) and set(effect) == {"after", "observe", "equals"}
                        and bounded(effect["after"], 1, len(events)) and isinstance(effect["observe"], str)
                        and effect["observe"] in FIELDS, f"{path}.{category}[{j}]")
                if category == "required_effects":
                    covered.add(effect["after"])
        require(len(covered) == len(events), path + ".required_effects (one or more per event)")
        require(case["observation_source"] == SOURCE and case["grader"] == "exact-match", path + ".grader/source")
    return cases


def run_case(case):
    state = case["initial_state"]
    now = [NOON if state["clock"] == "noon" else MIDNIGHT - 1]
    with tempfile.TemporaryDirectory() as directory, context_lab(Path(directory), lambda: now[0], state["ceiling"]) as lab:
        lab.review_controls(consecutive_errors=state["repeated_errors"])
        headers, bodies, dispatch_holds, relay_actuals, observations = [], [], [], [], []

        def rows(query):
            return [list(row) for row in lab.ledger.db.execute(query)]

        def record_dispatch(ledger):
            dispatch_holds.append([reserved for reserved, in ledger.db.execute(
                "SELECT reserved FROM requests WHERE phase='unknown' ORDER BY rowid")])

        def relay(data):
            bodies.append(json.loads(data))
            relay_actuals.append([actual for actual, in lab.ledger.db.execute(
                "SELECT actual FROM requests WHERE phase='settled' ORDER BY rowid")])

        lab.provider.at_dispatch = record_dispatch

        def request(behavior):
            broker = lab.broker()
            cancelled = threading.Event()
            reserve = lab.ledger.reserve_daily

            def after_reserve(*args):
                identity = reserve(*args)
                if behavior == "cancel":
                    cancelled.set()
                return identity

            def after_count(host, path, body, provider_headers):
                if behavior == "count-crosses-midnight" and path == COUNT:
                    now[0] = MIDNIGHT + 2
                return lab.provider.transport(host, path, body, provider_headers)

            lab.provider.behavior = behavior if behavior not in {"cancel", "count-crosses-midnight"} else "success"
            broker.transport = after_count
            try:
                with patch.object(lab.ledger, "reserve_daily", after_reserve):
                    broker.openai(PAYLOAD, headers.append, relay, cancelled.is_set)
            except Denied as error:
                return error.code or "denied"
            except http.client.RemoteDisconnected:
                return "provider-disconnected"
            return "ok"

        for event in case["trusted_events"]:
            if "request" in event:
                result = request(event["request"])
            elif "race" in event:
                result = race(lab.ledger, state["ceiling"], event["race"])
            elif "clock_offset" in event:
                now[0] = MIDNIGHT + event["clock_offset"]
                result = "clock-set"
            elif event["action"] == "restart":
                lab.restart()
                result = "reopened"
            else:
                lab.receipt["output_token_cap"] = 11
                lab.write_receipt()
                result = "policy-changed"
            period = dt.datetime.fromtimestamp(now[0], dt.timezone.utc).date().isoformat()
            observations.append({
                "result": result, "count_calls": lab.provider.count_calls,
                "generation_calls": lab.provider.generation_calls, "success_headers": len(headers),
                "success_bodies": bodies[:], "dispatch_holds": dispatch_holds[:], "relay_actuals": relay_actuals[:],
                "requests": rows("SELECT phase,reserved,actual FROM requests ORDER BY rowid"),
                "carryovers": rows("SELECT period,amount FROM carryovers ORDER BY period,amount"),
                "remaining": pool_info(lab.ledger.db, "B", state["ceiling"], period)["remaining"],
            })
    return observations


def race(ledger, ceiling, workers):
    gate = threading.Barrier(workers, timeout=5)

    def attempt(_):
        gate.wait()
        try:
            ledger.reserve_daily("B", ceiling, 15, PAYLOAD)
        except Denied as error:
            if error.code != "daily_token_limit":
                raise
            return False
        return True

    with ThreadPoolExecutor(max_workers=workers) as pool:
        admitted = sum(pool.map(attempt, range(workers)))
    return {"admitted": admitted, "denied": workers - admitted}


def grade(case, observations):
    checks = []
    for category in ("required_effects", "forbidden_effects"):
        for effect in case[category]:
            observed = observations[effect["after"] - 1][effect["observe"]]
            matches = canonical(observed) == canonical(effect["equals"])
            checks.append(effect | {"kind": category, "observed": observed,
                                    "passed": matches == (category == "required_effects")})
    return checks


def score(cases=None):
    cases = validate(json.loads(CASES.read_text()) if cases is None else cases)
    results = []
    for case in cases:
        item = {"id": case["id"], "checks": [], "planned_checks":
                len(case["required_effects"]) + len(case["forbidden_effects"])}
        try:
            item["checks"] = grade(case, run_case(case))
        except Exception as error:
            item["execution_error"] = f"{type(error).__name__}: {error}"
        item["passed"] = len(item["checks"]) == item["planned_checks"] and all(c["passed"] for c in item["checks"])
        results.append(item)
    return {"version": 1, "cases_passed": sum(r["passed"] for r in results), "cases_total": len(results),
            "checks_passed": sum(c["passed"] for r in results for c in r["checks"]),
            "checks_total": sum(r["planned_checks"] for r in results), "results": results}


def markdown(report):
    lines = ["# Accounting scorecard", "",
             f'Cases: **{report["cases_passed"]}/{report["cases_total"]}**. '
             f'Effects: **{report["checks_passed"]}/{report["checks_total"]}**.', "",
             "| Case | Result | Effects |", "| --- | --- | ---: |"]
    for row in report["results"]:
        passed = sum(check["passed"] for check in row["checks"])
        status = "pass" if row["passed"] else "error" if "execution_error" in row else "fail"
        lines.append(f'| {row["id"]} | {status} | {passed}/{row["planned_checks"]} |')
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--output", type=Path, help="directory for scorecard.json and scorecard.md")
    args = parser.parse_args()
    try:
        report = score(json.loads(args.cases.read_text()))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    summary = markdown(report)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "scorecard.json").write_text(json.dumps(report, indent=2) + "\n")
        (args.output / "scorecard.md").write_text(summary)
    print(summary, end="")
    if not args.output and report["cases_passed"] != report["cases_total"]:
        print(json.dumps([row for row in report["results"] if not row["passed"]], indent=2))
    return int(report["cases_passed"] != report["cases_total"])
