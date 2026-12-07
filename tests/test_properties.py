"""Accounting properties against real SQLite and abrupt process exits."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals.lab import NOON, PAYLOAD
from guard import Denied, Ledger, pool_info

PERIOD = "2026-10-21"
SCOPE = "openai:B"
CRASH_EXIT = 73


def clock():
    return NOON


def die_after(root, phase, ceiling, amount, actual):
    import os
    ledger = Ledger(root, clock=clock)
    if phase == "commit-without-witness":
        ledger._write_witness = lambda: os._exit(CRASH_EXIT)
    if phase != "before-reserve":
        identity = ledger.reserve_daily("B", ceiling, amount, PAYLOAD)
        if phase in {"dispatched", "settled"}:
            ledger.dispatch_daily(identity)
        if phase == "settled":
            ledger.settle(identity, actual)
    os._exit(CRASH_EXIT)


def try_owned_ledger(root):
    try:
        ledger = Ledger(root, clock=clock)
    except Denied as error:
        return 0 if str(error) == "Another gateway or a quota reader owns the ledger" else 2
    ledger.close()
    return 1


def child(*args):
    return subprocess.run([sys.executable, "-m", "tests.test_properties", *map(str, args)],
                          cwd=ROOT, capture_output=True, text=True, timeout=10)


class LedgerProperties(unittest.TestCase):
    def test_randomized_thread_races_never_overspend(self):
        for seed in (1729, 24301, 65537):
            rng = random.Random(seed)
            ceiling, baseline = rng.randint(39, 68), rng.randint(5, 20)
            amounts = [rng.randint(3, 17) for _ in range(24)]
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as directory:
                ledger = Ledger(directory, initialize=True, clock=clock)
                self.addCleanup(ledger.close)
                ledger.configure_budget(SCOPE, PERIOD, ceiling, baseline)
                ledger.pause(False)
                gate = threading.Barrier(len(amounts), timeout=5)

                def attempt(amount, *, gate=gate, ledger=ledger, ceiling=ceiling):
                    gate.wait()
                    try:
                        return ledger.reserve_daily("B", ceiling, amount, PAYLOAD), amount
                    except Denied as error:
                        if error.code != "daily_token_limit":
                            raise
                        return None, amount

                with ThreadPoolExecutor(max_workers=len(amounts)) as pool:
                    outcomes = list(pool.map(attempt, amounts))
                admitted = {identity: amount for identity, amount in outcomes if identity is not None}
                rejected = [amount for identity, amount in outcomes if identity is None]
                actual = dict(ledger.db.execute("SELECT id,reserved FROM requests WHERE phase='reserved'"))
                remaining = ceiling - baseline - sum(admitted.values())
                self.assertTrue(admitted and rejected)
                self.assertEqual(actual, admitted)
                self.assertGreaterEqual(remaining, 0)
                self.assertLess(remaining, min(rejected))
                self.assertEqual(pool_info(ledger.db, "B", ceiling, PERIOD)["remaining"], remaining)
                ledger.close()

    def test_other_processes_cannot_bypass_the_ledger_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(directory, initialize=True, clock=clock)
            self.addCleanup(ledger.close)
            ledger.pause(False)
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: child("probe", directory), range(4)))
            self.assertEqual([(result.returncode, result.stderr) for result in results], [(0, "")] * 4)
            self.assertEqual(ledger.status()["requests"], 0)
            ledger.close()
            result = child("probe", directory)
            self.assertEqual((result.returncode, result.stderr), (1, ""))

    def test_seeded_crash_points_preserve_unconfirmed_and_settled_debits(self):
        rng = random.Random(8675309)
        stages = ["before-reserve", "reserved", "dispatched", "settled"] * 2
        rng.shuffle(stages)
        ceiling, baseline = 125, 7
        expected = []
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(directory, initialize=True, clock=clock)
            self.addCleanup(ledger.close)
            ledger.configure_budget(SCOPE, PERIOD, ceiling, baseline)
            ledger.pause(False)
            ledger.close()
            for phase in stages:
                amount = rng.randint(7, 15)
                actual = rng.randint(1, amount - 1)
                with self.subTest(phase=phase, amount=amount):
                    result = child("crash", directory, phase, ceiling, amount, actual)
                    self.assertEqual((result.returncode, result.stderr), (CRASH_EXIT, ""))
                    if phase == "reserved":
                        expected.append(("reserved", amount, None))
                    elif phase == "dispatched":
                        expected.append(("unknown", amount, None))
                    elif phase == "settled":
                        expected.append(("settled", amount, actual))
                    ledger = Ledger(directory, clock=clock)
                    try:
                        self.assertEqual(ledger.db.execute("SELECT phase,reserved,actual FROM requests ORDER BY rowid").fetchall(),
                                         expected)
                        charged = sum(reserved if actual is None else actual for _, reserved, actual in expected)
                        remaining = ceiling - baseline - charged
                        self.assertEqual(pool_info(ledger.db, "B", ceiling, PERIOD)["remaining"], remaining)
                        with self.assertRaises(Denied) as error:
                            ledger.reserve_daily("B", ceiling, remaining + 1, PAYLOAD)
                        self.assertEqual(error.exception.code, "daily_token_limit")
                    finally:
                        ledger.close()

    def test_crash_between_sqlite_commit_and_witness_update_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(directory, initialize=True, clock=clock)
            self.addCleanup(ledger.close)
            ledger.configure_budget(SCOPE, PERIOD, 50)
            ledger.pause(False)
            ledger.close()
            result = child("crash", directory, "commit-without-witness", 50, 10, 5)
            self.assertEqual((result.returncode, result.stderr), (CRASH_EXIT, ""))
            with self.assertRaisesRegex(Denied, "Ledger/witness mismatch"):
                Ledger(directory, clock=clock)


if __name__ == "__main__":
    if sys.argv[1:2] == ["crash"]:
        _, _, root, phase, ceiling, amount, actual = sys.argv
        die_after(root, phase, int(ceiling), int(amount), int(actual))
    elif sys.argv[1:2] == ["probe"]:
        raise SystemExit(try_owned_ledger(sys.argv[2]))
    else:
        unittest.main()
