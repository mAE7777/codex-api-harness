"""Run the real admission, settlement, and recovery path with synthetic inputs."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import partial
from http.client import HTTPConnection
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import threading
from unittest.mock import patch

from .provider import LOOPBACK, TIMEOUT, Script, ScriptedProvider, running_server

APP = str(Path(__file__).resolve().parents[1]/'app')
if APP not in sys.path: sys.path.insert(0, APP)

import configuration
import diagnostics
import gateway
import guard
import policy
import recovery

INSTANT = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)
MODEL = 'gpt-5.4'
POOL = 'standard'
RESPONSES = '/v1/responses'
COUNT = RESPONSES+'/input_tokens'
DEMO_BEARER = 'synthetic-loopback-bearer-never-accepted-outside-demo'


@dataclass(frozen=True)
class LedgerSnapshot:
    limit: int
    settled: int
    reserved: int
    remaining: int
    unresolved: int


@dataclass(frozen=True)
class StepResult:
    id: str
    ledger: LedgerSnapshot
    details: dict[str, object]


@dataclass(frozen=True)
class DemoReceipt:
    schema_version: int
    steps: list[StepResult]
    invariants: dict[str, bool]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _clock():
    return INSTANT.timestamp()


def _check(condition, message):
    if not condition: raise RuntimeError('Demo invariant failed: '+message)


def _review(root):
    draft = {'version':1, 'reset':'daily_utc', 'safety_margin_percent':0, 'warning_percent':80,
             'pools':{POOL:{'label':'Standard', 'daily_tokens':100}},
             'models':{MODEL:{'pool':POOL, 'context_window':1050000, 'max_output_tokens':128000,
                              'reasoning_efforts':['medium'], 'service_tiers':['default'],
                              'reference':'https://developers.openai.com/api/docs/models/gpt-5.4'}},
             'defaults':{'model':MODEL, 'reasoning_effort':'medium', 'service_tier':'default',
                         'output_token_cap':90, 'request_deadline_seconds':30}}
    checked = policy.validate(draft)
    digest = policy.digest(checked)
    path = root/'policy-draft.json'
    guard.atomic_json(path, draft)
    try:
        configuration.candidate(path, '0'*64)
    except guard.Denied as error:
        _check(error.code == 'policy_review_required', 'wrong digest returned unexpected error')
        rejected = error.code
    else:
        raise RuntimeError('Demo invariant failed: wrong policy digest accepted')
    approved = configuration.candidate(path, digest)
    _check(approved == checked, 'accepted policy differs from reviewed policy')
    guard.atomic_json(root/'verification.json', {'openai':{
        'enabled':True, 'billing_policy':'metered', 'quota_guard':True, 'org_exclusive':True,
        'organization_id':'synthetic-org', 'project_id':'synthetic-project', 'policy':approved}})
    (root/'gateway.token').write_text(DEMO_BEARER, encoding='utf-8')
    key = root/'openai-key.env'
    key.touch(mode=0o600)
    key.write_text('OPENAI_API_KEY=synthetic-provider-placeholder\n', encoding='utf-8')
    return approved, {'digest':digest, 'model':MODEL, 'pool':POOL,
                      'wrong_digest_code':rejected, 'approved':True}


def _snapshot(root, reviewed_policy):
    quota = guard.read_quota(root/'state', policy.limits(reviewed_policy), now=_clock(), policy=reviewed_policy)
    pool = quota['daily_pools'][POOL]
    with guard.readonly_database(root/'state') as db:
        settled, reserved = db.execute("""
            SELECT COALESCE(SUM(CASE WHEN phase='settled' THEN actual END), 0),
                   COALESCE(SUM(CASE WHEN phase IN ('reserved','unknown') THEN reserved END), 0)
            FROM requests
            WHERE scope=?""", ('openai:'+POOL,)).fetchone()
    _check(pool['used_or_reserved'] == settled+reserved, 'ledger liabilities differ from quota view')
    return LedgerSnapshot(pool['limit'], settled, reserved, pool['remaining'], quota['unresolved_requests'])


@contextmanager
def _gateway(root, ledger, provider):
    server = gateway.make_server(root, ledger, port=0, transport=provider.transport)
    server.broker.clock = _clock
    with running_server(server):
        yield server


def _request(port, input_text, maximum, **overrides):
    payload = {'model':MODEL, 'input':input_text, 'max_output_tokens':maximum, **overrides}
    with closing(HTTPConnection(LOOPBACK, port, timeout=TIMEOUT)) as connection:
        connection.request('POST', RESPONSES, json.dumps(payload),
                           {'Authorization':'Bearer '+DEMO_BEARER, 'Content-Type':'application/json'})
        with connection.getresponse() as response:
            raw = response.read()
            if response.getheader('Content-Type') == 'text/event-stream':
                return response.status, [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: ')]
            return response.status, json.loads(raw)


def _await_admission_release(server):
    admission = server.broker.admission
    _check(admission.acquire(timeout=TIMEOUT), 'gateway admission did not release after response')
    admission.release()


def _sequential_request(server, input_text, maximum, **overrides):
    response = _request(server.server_port, input_text, maximum, **overrides)
    _await_admission_release(server)
    return response


def _denial(response, expected_status, expected_code, *, required=None):
    status, body = response
    _check(status == expected_status and body.get('error', {}).get('code') == expected_code,
           'expected '+expected_code+' (HTTP '+str(expected_status)+')')
    if required is not None:
        _check(body['error'].get('required') == required, 'denial did not account for exact input and maximum output')
    return {'status':status, **diagnostics.explanation(body['error']['code'])}


def _reservation(root, phase):
    with guard.readonly_database(root/'state') as db:
        return db.execute('SELECT reserved,actual FROM requests WHERE phase=?', (phase,)).fetchone()


def _race(root, ledger, provider, primary, reviewed_policy):
    count_before, dispatch_before = provider.calls(COUNT), provider.calls(RESPONSES)
    with _gateway(root, ledger, provider) as secondary, ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(_request, listener.server_port, 'race', 40) for listener in (primary,secondary)]
        try:
            done, pending = wait(futures, timeout=TIMEOUT, return_when=FIRST_COMPLETED)
            _check(len(done) == len(pending) == 1, 'expected one denial while the winner is parked')
            denied = _denial(next(iter(done)).result(), 429, 'daily_token_limit', required=50)
            _check(provider.race_dispatched.wait(TIMEOUT), 'winning race request never dispatched')
            held = _snapshot(root, reviewed_policy)
        finally:
            provider.release_race.set()
        status, response = pending.pop().result(timeout=TIMEOUT)
    _await_admission_release(primary)
    dispatches = provider.calls(RESPONSES)-dispatch_before
    counted = provider.calls(COUNT)-count_before
    _check(status == 200 and gateway.terminal_tokens(response['usage']) == 30, 'race winner did not settle at 30')
    _check(dispatches == 1 and counted == 2, 'expected two counts and one generation')
    _check(held == LedgerSnapshot(100,18,50,32,1), 'unexpected in-flight race balance')
    return {'counted':counted, 'generation_dispatches':dispatches, 'denied':len(done),
            'denial_code':denied['code'], 'in_flight':asdict(held),
            'overspend':max(0,held.settled+held.reserved-held.limit)}


def _reconcile(root, provider, reviewed_policy, held):
    (root/'paused').touch()
    inspection = recovery.inspect(root)
    _check(inspection['verified'] and len(inspection['requests']) == 1, 'expected one inspected hold')
    hold = inspection['requests'][0]
    _check(hold['phase'] == 'unknown' and hold['reserved_tokens'] == held.reserved,
           'inspection did not find the persisted unknown hold')
    with guard.readonly_database(root/'state') as db:
        provider_id, = db.execute('SELECT provider_request_id FROM operations WHERE request_id=?',
                                 (hold['id'],)).fetchone()
    evidence = provider.evidence(provider_id)
    path = recovery.template(root, hold['id'])
    _check(stat.S_IMODE(path.stat().st_mode) == 0o600, 'reconciliation template is not owner-only')
    plan = json.loads(path.read_text())
    with patch.object(recovery, 'Ledger', partial(guard.Ledger, clock=_clock)):
        try:
            recovery.apply(root, path)
        except guard.Denied as error:
            _check('evidence reference' in str(error), 'placeholder was rejected for a reason other than evidence')
        else:
            raise RuntimeError('Demo invariant failed: placeholder evidence accepted')
        unchanged = _snapshot(root, reviewed_policy) == held and recovery.inspect(root) == inspection
        _check(unchanged, 'evidence rejection changed the ledger')
        plan['actual_tokens'] = evidence.input_tokens+evidence.output_tokens
        plan['evidence'].update(reference='synthetic provider audit '+evidence.provider_request_id, request_finished=True)
        guard.atomic_json(path, plan)
        result = recovery.apply(root, path)
        resolved = _snapshot(root, reviewed_policy)
        replay = recovery.apply(root, path)
        idempotent = not replay['applied'] and _snapshot(root, reviewed_policy) == resolved
    _check(result['applied'] and result['charged_tokens'] == 22, 'confirmed provider usage was not recorded')
    _check(idempotent, 'replaying the receipt changed the ledger')
    return resolved, {'missing_evidence_rejected':unchanged, 'applied':result['applied'],
                      'replay_applied':replay['applied'], 'confirmed_input_tokens':evidence.input_tokens,
                      'confirmed_output_tokens':evidence.output_tokens, 'charged_tokens':result['charged_tokens'],
                      'released_tokens':held.reserved-result['charged_tokens']}


def run_demo() -> DemoReceipt:
    steps = []
    scripts = {'settle':Script('complete',10,8), 'blocked':Script('complete',10,8),
               'race':Script('hold_for_race',10,20), 'interrupt':Script('drop_mid_stream',10,12),
               'retry':Script('complete',10,8)}
    with TemporaryDirectory(prefix='codex-api-demo-') as temp:
        root = Path(temp)
        approved, review = _review(root)
        provider = ScriptedProvider(scripts, format_datetime(INSTANT,usegmt=True), count_barrier=threading.Barrier(2))
        with running_server(provider.server):
            with closing(guard.Ledger(root/'state', initialize=True, clock=_clock)) as ledger:
                ledger.configure_budget('openai:'+POOL, INSTANT.date().isoformat(), policy.limits(approved)[POOL])
                ledger.pause(False)
                steps.append(StepResult('policy_review', _snapshot(root, approved), review))
                with _gateway(root, ledger, provider) as server:
                    status, response = _sequential_request(server, 'settle', 20)
                    _check(status == 200, 'first request was not admitted')
                    reserved, settled = _reservation(root, 'settled')
                    actual = gateway.terminal_tokens(response['usage'])
                    _check((reserved,settled,actual) == (30,18,18), 'first reservation or actual usage differs')
                    steps.append(StepResult('admit_and_settle', _snapshot(root, approved), {
                        'status':status, 'reserved_tokens':reserved, 'actual_tokens':actual,
                        'released_tokens':reserved-settled}))

                    count_before, dispatch_before = provider.calls(COUNT), provider.calls(RESPONSES)
                    denials = [_denial(_sequential_request(server, 'blocked', 20, model='gpt-5.4-pro'), 403, 'model_not_allowed'),
                               _denial(_sequential_request(server, 'blocked', 20, tools=[{'type':'web_search'}]), 403, 'tool_disabled'),
                               _denial(_sequential_request(server, 'blocked', 90), 429, 'daily_token_limit')]
                    counts, dispatches = provider.calls(COUNT)-count_before, provider.calls(RESPONSES)-dispatch_before
                    _check(counts == dispatches == 0, 'a policy denial sent upstream traffic')
                    steps.append(StepResult('policy_denials', _snapshot(root, approved), {
                        'counted':counts, 'generation_dispatches':dispatches, 'denials':denials}))

                    race = _race(root, ledger, provider, server, approved)
                    after_race = _snapshot(root, approved)
                    _check(after_race == LedgerSnapshot(100,48,0,52,0), 'unexpected balance after race')
                    steps.append(StepResult('concurrent_overspend', after_race, race))

                    status, events = _sequential_request(server, 'interrupt', 30, stream=True)
                    event_types = [event['type'] for event in events]
                    _check(status == 200 and event_types == ['response.output_text.delta','response.failed'],
                           'expected a partial delta followed by a terminal failure')
                    failure = events[-1]['response']['error']['message']
                    _check(failure.startswith('[terminal_usage_missing] '), 'expected missing terminal usage')
                    held = _snapshot(root, approved)
                    _check(held == LedgerSnapshot(100,48,40,12,1) and _reservation(root,'unknown') == (40,None),
                           'stream failure did not retain the full reservation')

            with closing(guard.Ledger(root/'state', clock=_clock)) as restarted:
                with _gateway(root, restarted, provider) as server:
                    restored = _snapshot(root, approved)
                    dispatch_before = provider.calls(RESPONSES)
                    retry = _denial(_sequential_request(server, 'retry', 10), 429, 'daily_token_limit', required=20)
                    survived = restored == held == _snapshot(root, approved)
                    _check(survived and provider.calls(RESPONSES) == dispatch_before, 'restart lost the hold')
            steps.append(StepResult('mid_stream_loss_and_restart', restored, {
                'event_types':event_types, 'error_code':'terminal_usage_missing', 'retry_code':retry['code'],
                'retry_status':retry['status']}))
            reconciled, reconciliation = _reconcile(root, provider, approved, held)
            steps.append(StepResult('operator_reconcile', reconciled, reconciliation))

        final = _snapshot(root, approved)
        inspection = recovery.inspect(root)
        _check(final == reconciled == LedgerSnapshot(100,70,0,30,0) and inspection['verified'],
               'unexpected or unverified final balance')
        steps.append(StepResult('final_receipt', final, {'verified':inspection['verified']}))
        balances = [step.ledger for step in steps]+[LedgerSnapshot(**race['in_flight'])]
        invariants = {'no_overspend':all(s.settled+s.reserved <= s.limit for s in balances),
                      'hold_survived_restart':survived,
                      'reconcile_requires_evidence':reconciliation['missing_evidence_rejected'],
                      'reconcile_idempotent':not reconciliation['replay_applied'],
                      'zero_unresolved_at_end':final.unresolved == 0 and not inspection['requests'],
                      'balance_conserved':all(s.settled+s.reserved+s.remaining == s.limit for s in balances)}
        _check(all(invariants.values()), 'final receipt invariants did not all hold')
    return DemoReceipt(1, steps, invariants)
