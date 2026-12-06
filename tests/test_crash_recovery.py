"""Hard exits at recovery boundaries, with no live provider credentials."""
import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals.lab import COUNT, GENERATE, NOON, PAYLOAD, context_lab
from activity import session
from guard import Denied, Ledger, atomic_json, canonical, read_quota
from policy import digest, legacy, limits, verify_guest
from recovery import command as reconcile, inspect
from runtime_controls import Runtime, command, defaults, ensure_schema
from shared import MemberBroker, Team, command as team_command
from tests.test_guard import Connection, Response


def clock():
    return NOON


def controller_main(root, args):
    import controller
    with patch.object(controller, 'ROOT', root), patch.object(sys, 'argv', ['codex-api', *args]):
        return controller.main()


def policy_apply_args(root):
    draft = root / 'review.json'
    return ['policy', 'apply', str(draft), '--reviewed-digest', digest(json.loads(draft.read_text()))]


def crash_policy_apply(root):
    p = legacy({'daily_token_limits': {'A': 1000, 'B': 1000}})
    atomic_json(root / 'verification.json', {'openai': {'policy': p}})
    (root / 'paused').touch()
    shutil.copytree(ROOT / 'kit', root / 'kit', ignore=shutil.ignore_patterns('__pycache__'))
    (root / 'kit').chmod(0o700)
    ledger = Ledger(root / 'state', initialize=True, clock=clock)
    try:
        ledger.pause(False)
        ledger.configure_budget('openai:B', '2026-10-21', 1000, baseline=7)
        request = ledger.reserve_daily('B', 1000, 15, PAYLOAD)
        ledger.dispatch_daily(request)
        ledger.settle(request, 9)
        ledger.pause()
    finally:
        ledger.close()
    p['pools']['B']['daily_tokens'] += 100
    atomic_json(root / 'review.json', p)

    class FixedDay(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(NOON, tz)

    with patch('configuration.dt', SimpleNamespace(datetime=FixedDay, timezone=dt.timezone)):
        with patch.object(Ledger, '_write_witness', side_effect=lambda:os._exit(73)):
            controller_main(root, policy_apply_args(root))


def crash(root, point):
    if point == 'policy-witness':
        crash_policy_apply(root)
    elif point in {'legacy-metered-send', 'generation-witness'}:
        with context_lab(root, clock, 1000) as lab:
            broker = lab.broker()
            if point == 'legacy-metered-send':
                lab.receipt['quota_guard'] = False
                lab.write_receipt()
            else:
                ledger = lab.ledger
                witness = ledger._write_witness

                def interrupted_witness():
                    if ledger.db.execute("SELECT 1 FROM operations WHERE phase='dispatched'").fetchone():
                        os._exit(73)
                    witness()

                ledger._write_witness = interrupted_witness

            def transport(host, path, body, headers):
                if path == GENERATE:
                    os._exit(73 if point == 'legacy-metered-send' else 74)
                return lab.provider.transport(host, path, body, headers)

            broker.transport = transport
            broker.openai(PAYLOAD, lambda _: None, lambda _: None)
    elif point == 'shared-after-count':
        team = Team.initialize(root / 'team', 'org-exampleteam', 0, 0,
                               all_traffic=True, clock=clock)
        team.add_member('alice', 'proj_exampleone', 100, 100)
        key = team.root / 'projects/proj_exampleone/openai-key.env'
        key.write_text('OPENAI_API_KEY=synthetic-test-only\n')
        key.chmod(0o600)
        receipt = team.root / 'members/alice/verification.json'
        value = json.loads(receipt.read_text())
        value['openai']['billing_policy'] = 'metered'
        atomic_json(receipt, value)
        atomic_json(root / 'verification.json', {'openai': {'policy': team.policy}})
        price = {'tier': 'default', 'input_micro_usd_per_million': 2000000,
                 'output_micro_usd_per_million': 5000000, 'reference': 'https://developers.openai.com/api/docs/pricing'}
        controls = defaults(team.policy) | {'spending': {
            'daily_micro_usd': 1000, 'monthly_micro_usd': None, 'baselines': {'2026-10-21': 0},
            'prices': dict.fromkeys(team.policy['models'], price),
            'valid_until': int(NOON + 3600), 'count_request_max_micro_usd': 7}}
        ensure_schema(team.ledger)
        with team.ledger.transaction():
            team.ledger.db.execute('INSERT INTO runtime_config VALUES(1,?)',
                                   (hashlib.sha256(canonical(controls)).hexdigest(),))
            team.ledger.db.execute("INSERT INTO runtime_baselines VALUES('2026-10-21',0)")
        atomic_json(root / 'controls.json', controls)

        def count_only(host, path, body, headers):
            if path != COUNT:
                os._exit(74)
            return Connection(), Response({'input_tokens': 5}, date=NOON)

        Runtime.reserve = lambda *args: os._exit(73)
        MemberBroker(team, 'alice', count_only).openai(PAYLOAD, lambda _: None, lambda _: None)
    os._exit(75)


class CrashRecovery(unittest.TestCase):
    def crash(self, point):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        child = subprocess.run([sys.executable, '-m', 'tests.test_crash_recovery', temporary.name, point],
                               cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(child.returncode, 73, child.stderr)
        return Path(temporary.name)

    def cli(self, root, *args):
        return subprocess.run([sys.executable, '-m', 'tests.test_crash_recovery', str(root), 'cli', *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=15)

    def test_reviewed_witness_repair_unblocks_pending_policy_apply(self):
        root = self.crash('policy-witness')
        journal = root / 'policy-pending.json'
        verification = root / 'verification.json'
        pending = journal.read_bytes()
        old = verification.read_bytes()
        proposed = json.loads((root / 'review.json').read_text())
        with contextlib.closing(sqlite3.connect(root / 'state/usage.sqlite3')) as db:
            self.assertEqual(db.execute("SELECT ceiling,baseline FROM budgets WHERE scope='openai:B'").fetchone(),
                             (limits(proposed)['B'], 7))
            requests = db.execute('SELECT * FROM requests').fetchall()
            self.assertEqual(db.execute('SELECT phase,reserved,actual FROM requests').fetchall(), [('settled', 15, 9)])
        blocked = self.cli(root, *policy_apply_args(root))
        self.assertEqual(blocked.returncode, 1)
        self.assertIn('Ledger/witness mismatch', blocked.stderr)
        repair = self.cli(root, 'reconcile', '--repair-witness', '--reviewed')
        self.assertEqual(repair.returncode, 0, repair.stderr)
        self.assertEqual(journal.read_bytes(), pending)
        self.assertEqual(verification.read_bytes(), old)
        retry = self.cli(root, *policy_apply_args(root))
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertFalse(journal.exists())
        self.assertEqual(verify_guest(root), proposed)
        quota = read_quota(root / 'state', limits(proposed), now=NOON, policy=proposed)
        self.assertEqual(quota['daily_pools']['B']['remaining'], limits(proposed)['B'] - 7 - 9)
        with contextlib.closing(sqlite3.connect(root / 'state/usage.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT * FROM requests').fetchall(), requests)

    def test_pending_policy_blocks_every_other_reconcile_form(self):
        root = self.crash('policy-witness')
        path = root / 'state/ledger-witness.json'
        witness = path.read_bytes()
        for args in ([], ['--dry-run'], ['--template', 'a'*32], ['--apply', 'receipt.json'],
                     ['--repair-witness'], ['--reviewed', '--repair-witness'],
                     ['--repair-witness', '--reviewed', '--json']):
            with self.subTest(args=args):
                result = self.cli(root, 'reconcile', *args)
                self.assertEqual(result.returncode, 1)
                if '--json' in args:
                    self.assertEqual(json.loads(result.stdout)['code'], 'policy_change_pending')
                else:
                    self.assertIn('[policy_change_pending]', result.stderr)
                self.assertEqual(path.read_bytes(), witness)

    def test_generation_hold_can_be_reconciled_after_crash_before_witness(self):
        root = self.crash('generation-witness')
        before = inspect(root)
        self.assertFalse(before['verified'])
        row, = before['requests']
        self.assertEqual((row['phase'], row['reserved_tokens']), ('unknown', 15))
        with self.assertRaisesRegex(Denied, 'Ledger/witness mismatch'):
            Ledger(root / 'state', clock=clock)
        with self.assertRaisesRegex(Denied, '--reviewed'):
            reconcile(root, ['--repair-witness'])
        with self.assertRaisesRegex(Denied, 'must verify'):
            reconcile(root, ['--template', row['id']])
        (root / 'paused').touch()
        for _ in range(2):
            reconcile(root, ['--repair-witness', '--reviewed'])
            self.assertEqual(inspect(root)['requests'], [row])
        quota = read_quota(root / 'state', {'A': 1000, 'B': 1000}, now=NOON)
        self.assertEqual(quota['daily_pools']['B']['remaining'], 985)
        reconcile(root, ['--template', row['id']])
        review, = (root / 'reconciliation').glob('review-*.json')
        with self.assertRaisesRegex(Denied, 'required evidence'):
            reconcile(root, ['--apply', str(review)])
        self.assertEqual(inspect(root)['requests'], [row])
        plan = json.loads(review.read_text())
        plan.update(action='confirm_unused', evidence={'kind': 'operator_verified_no_usage',
                    'reference': 'synthetic generation transport was never reached', 'request_finished': True})
        atomic_json(review, plan)
        self.assertTrue(reconcile(root, ['--apply', str(review)])['applied'])
        self.assertFalse(reconcile(root, ['--apply', str(review)])['applied'])

    def test_witness_repair_rejects_wrong_head_rollback_and_wrong_commit_seal(self):
        for fault in ('wrong-identity', 'gap', 'rollback', 'wrong-seal', 'wrong-prepared-head'):
            with self.subTest(fault=fault):
                root = self.crash('generation-witness')
                state = root / 'state'
                path = state / 'ledger-witness.json'
                witness = json.loads(path.read_text())
                prepared, = state.glob('ledger-witness.prepare-*')
                if fault == 'wrong-identity':
                    atomic_json(path, witness | {'identity': 'wrong'})
                elif fault == 'gap':
                    atomic_json(path, witness | {'sequence': witness['sequence'] - 1})
                elif fault == 'wrong-prepared-head':
                    atomic_json(prepared, witness)
                else:
                    with contextlib.closing(sqlite3.connect(state / 'usage.sqlite3')) as db, db:
                        if fault == 'rollback':
                            db.execute('UPDATE meta SET sequence=sequence-2')
                        else:
                            db.execute("UPDATE witness_commit SET seal=?", ('0' * 32,))
                original = path.read_bytes()
                with self.assertRaisesRegex(Denied, 'Ledger/witness mismatch'):
                    reconcile(root, ['--repair-witness', '--reviewed'])
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(inspect(root)['requests'][0]['reserved_tokens'], 15)

    def test_manually_advanced_sequence_without_prepare_remains_unrecoverable(self):
        root = self.crash('legacy-metered-send')
        with contextlib.closing(sqlite3.connect(root / 'state/usage.sqlite3')) as db, db:
            db.execute('UPDATE meta SET sequence=sequence+1')
        with self.assertRaisesRegex(Denied, 'Ledger/witness mismatch'):
            reconcile(root, ['--repair-witness', '--reviewed'])

    def test_clock_jump_blocks_admission_but_not_confirmed_settlement(self):
        with tempfile.TemporaryDirectory() as state:
            now = [NOON]
            ledger = Ledger(state, initialize=True, clock=lambda:now[0])
            try:
                ledger.pause(False)
                request = ledger.reserve_daily('B', 1000, 15, PAYLOAD)
                ledger.dispatch_daily(request)
                now[0] += 3600
                with self.assertRaisesRegex(Denied, 'Clock changed'):
                    ledger.reserve_daily('B', 1000, 15, PAYLOAD)
                ledger.settle(request, 9)
                self.assertEqual(ledger.db.execute('SELECT phase,actual FROM requests WHERE id=?',(request,)).fetchone(),
                                 ('settled', 9))
                now[0] = NOON
                with self.assertRaisesRegex(Denied, 'Ledger requires reconciliation'):
                    ledger.reserve_daily('B', 1000, 15, PAYLOAD)
            finally:
                ledger.close()

    def test_legacy_metered_no_use_receipt_survives_upgrade_rollback(self):
        root = self.crash('legacy-metered-send')
        row, = inspect(root)['requests']
        self.assertEqual((row['phase'], row['reserved_tokens']), ('unknown', 0))
        with self.assertRaisesRegex(Denied, 'unclassified usage is unknown'):
            read_quota(root / 'state', {'A': 1000, 'B': 1000}, now=NOON)
        (root / 'paused').touch()
        reconcile(root, ['--template', row['id']])
        review, = (root / 'reconciliation').glob('review-*.json')
        plan = json.loads(review.read_text())
        self.assertEqual(plan['action'], 'confirm_unused')
        with self.assertRaisesRegex(Denied, 'required evidence'):
            reconcile(root, ['--apply', str(review)])
        plan['evidence'].update(reference='synthetic transport exited before sending', request_finished=True)
        atomic_json(review, plan | {'action': 'record_actual', 'actual_tokens': 0,
                    'evidence': plan['evidence'] | {'kind': 'operator_verified_provider_usage'}})
        with self.assertRaisesRegex(Denied, 'verified no-use evidence'):
            reconcile(root, ['--apply', str(review)])
        self.assertEqual(inspect(root)['requests'], [row])
        atomic_json(review, plan)
        self.assertTrue(reconcile(root, ['--apply', str(review)])['applied'])
        self.assertFalse(reconcile(root, ['--apply', str(review)])['applied'])
        self.assertEqual(read_quota(root / 'state', {'A': 1000, 'B': 1000}, now=NOON)['unresolved_requests'], 0)
        with contextlib.closing(sqlite3.connect(root / 'state/usage.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT phase,actual FROM requests WHERE id=?',(row['id'],)).fetchone(),
                             ('settled', 0))
            self.assertEqual(db.execute('SELECT action FROM resolutions WHERE request_id=?',(row['id'],)).fetchall(),
                             [('confirm_unused',)])

    def test_shared_count_only_crash_can_be_resolved_before_controls_resume(self):
        root = self.crash('shared-after-count')
        view = team_command(root, ['reconcile'])
        self.assertEqual(view['requests'], [])
        row, = view['undispatched_operations']
        identity = row['operation_id']
        self.assertEqual((row['member_id'], row['phase'], row['count_may_have_been_sent']), ('alice', 'counting', True))
        with self.assertRaisesRegex(Denied, '--reviewed'):
            session(root, ['resolve', identity])
        with self.assertRaisesRegex(Denied, 'Resolve unfinished'):
            command(root, ['resume', '--reviewed'])
        team = Team(root / 'team', clock=clock)
        try:
            self.assertEqual(team.ledger.db.execute('SELECT phase,counted,request_id,cost_hold,cost_actual FROM runtime_requests').fetchone(),
                             ('counting', 1, None, 7, None))
            with self.assertRaisesRegex(Denied, 'owns the ledger'):
                session(root, ['resolve', identity, '--reviewed'])
        finally:
            team.close()
        session(root, ['resolve', identity, '--reviewed'])
        with patch('builtins.print') as output:
            session(root, ['resolve', identity, '--reviewed'])
        output.assert_called_once_with('Undispatched operation was already resolved.')
        self.assertEqual(team_command(root, ['reconcile'])['undispatched_operations'], [])
        with patch('runtime_controls.Runtime',side_effect=lambda *args:Runtime(*args,clock=clock)):
            command(root, ['resume', '--reviewed'])
        with contextlib.closing(sqlite3.connect(root / 'team/state/usage.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT phase,actual_tokens,cost_actual FROM runtime_requests').fetchone(),
                             ('unsent', 0, 7))

    def test_session_resolve_never_releases_an_unknown_generation_hold(self):
        root = self.crash('generation-witness')
        reconcile(root, ['--repair-witness', '--reviewed'])
        with contextlib.closing(sqlite3.connect(root / 'state/usage.sqlite3')) as db:
            identity, = db.execute('SELECT id FROM runtime_requests').fetchone()
        with self.assertRaisesRegex(Denied, 'Use reconcile for dispatched'):
            session(root, ['resolve', identity, '--reviewed'])
        self.assertEqual(inspect(root)['requests'][0]['reserved_tokens'], 15)


if __name__ == '__main__':
    root, point = Path(sys.argv[1]), sys.argv[2]
    if point == 'cli':
        raise SystemExit(controller_main(root, sys.argv[3:]))
    crash(root, point)
