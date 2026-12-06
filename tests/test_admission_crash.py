"""Abrupt exits at each gateway commit point keep exactly the promised ledger state."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals.lab import COUNT, GENERATE, NOON, PAYLOAD, context_lab
from guard import Denied, Ledger

CRASH_EXIT = 73


def clock():
    return NOON


def die_at(root, point):
    import os
    with context_lab(Path(root), clock, 1000) as lab:
        broker = lab.broker()
        ledger = lab.ledger

        def transport(host, path, body, headers):
            if (point, path) in {("count", COUNT), ("generate", GENERATE)}: os._exit(CRASH_EXIT)
            return lab.provider.transport(host, path, body, headers)

        def relay(_chunk):
            if point == "relay": os._exit(CRASH_EXIT)

        mark = ledger.mark_operation

        def mark_then_die(identity, phase, *args, **kwargs):
            mark(identity, phase, *args, **kwargs)
            if point == "inside-batch" and phase == "counting": os._exit(CRASH_EXIT)

        broker.transport = transport
        ledger.mark_operation = mark_then_die
        if point == "batch-without-witness": ledger._write_witness = lambda: os._exit(CRASH_EXIT)
        broker.openai(PAYLOAD, lambda _: None, relay)
    os._exit(0)


class AdmissionCrashPoints(unittest.TestCase):
    def crash(self, point):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        result = subprocess.run([sys.executable, "-m", "tests.test_admission_crash", "crash", directory.name, point],
                                cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (CRASH_EXIT, ""))
        return Path(directory.name) / "state"

    def state(self, root):
        ledger = Ledger(root, clock=clock)
        try:
            db = ledger.db
            return (db.execute("SELECT phase FROM operations").fetchall(),
                    db.execute("SELECT phase,reserved,actual FROM requests").fetchall(),
                    db.execute("SELECT phase,counted,reserved_tokens,actual_tokens FROM runtime_requests").fetchall()
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='runtime_requests'").fetchone() else [])
        finally:
            ledger.close()

    def test_admission_is_durable_before_the_counting_call(self):
        self.assertEqual(self.state(self.crash("count")), ([("counting",)], [], [("counting", 1, 0, None)]))

    def test_full_hold_is_durable_before_the_generation_call(self):
        self.assertEqual(self.state(self.crash("generate")),
                         ([("dispatched",)], [("unknown", 15, None)], [("unknown", 1, 15, None)]))

    def test_settlement_is_durable_before_the_client_receives_the_response(self):
        self.assertEqual(self.state(self.crash("relay")),
                         ([("dispatched",)], [("settled", 15, 9)], [("settled", 1, 15, 9)]))

    def test_exit_inside_an_open_batch_leaves_no_partial_admission(self):
        self.assertEqual(self.state(self.crash("inside-batch")), ([], [], []))

    def test_batch_commit_without_witness_fails_closed(self):
        root = self.crash("batch-without-witness")
        with self.assertRaisesRegex(Denied, "Ledger/witness mismatch"):
            Ledger(root, clock=clock)


class BatchSteps(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(directory.name, initialize=True, clock=clock)
        self.addCleanup(self.ledger.close)
        self.ledger.pause(False)
        self.ledger.configure_budget("openai:B", "2026-10-21", 100)

    def test_a_failed_step_rolls_back_alone_and_earlier_steps_commit_once(self):
        head = self.ledger._head()["sequence"]
        with self.assertRaises(Denied), self.ledger.batch():
            identity = self.ledger.begin_operation(PAYLOAD)
            self.ledger.mark_operation(identity, "counting")
            self.ledger.mark_operation(identity, "completed")
        self.assertEqual(self.ledger.db.execute("SELECT phase FROM operations").fetchall(), [("counting",)])
        self.assertEqual(self.ledger._head()["sequence"], head + 1)

    def test_a_batch_without_completed_steps_writes_nothing(self):
        head = self.ledger._head()
        with self.assertRaises(Denied), self.ledger.batch():
            self.ledger.reserve("openai:B", "2026-10-21", 101, PAYLOAD)
        self.assertEqual((self.ledger._head(), self.ledger.status()["requests"]), (head, 0))


if __name__ == "__main__":
    if sys.argv[1:2] == ["crash"]:
        die_at(sys.argv[2], sys.argv[3])
    else:
        unittest.main()
