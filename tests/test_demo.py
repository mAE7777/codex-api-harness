"""Exercise the offline demo as a receipt, command, and distributable SVG."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT/'demo/demo.svg'
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))

from demo.scenario import run_demo
from diagnostics import explanation
import gateway
from tests import run_child


class DemoReceiptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt = run_demo()
        cls.steps = {step.id:step for step in cls.receipt.steps}

    def test_demo_does_not_reverse_resolve_listener_addresses(self):
        with patch('socket.getfqdn', side_effect=AssertionError('No loopback hostname lookup')):
            self.assertTrue(all(run_demo().invariants.values()))

    def test_receipt_balances_and_invariants(self):
        self.assertEqual(self.receipt.invariants, {
            'balance_conserved':True, 'hold_survived_restart':True, 'no_overspend':True,
            'reconcile_idempotent':True, 'reconcile_requires_evidence':True, 'zero_unresolved_at_end':True})
        for step in self.receipt.steps:
            with self.subTest(step=step.id):
                ledger = step.ledger
                self.assertGreaterEqual(ledger.settled,0)
                self.assertGreaterEqual(ledger.reserved,0)
                self.assertGreaterEqual(ledger.remaining,0)
                self.assertLessEqual(ledger.settled+ledger.reserved,ledger.limit)
                self.assertEqual(ledger.settled+ledger.reserved+ledger.remaining,ledger.limit)
        final = self.steps['final_receipt'].ledger
        self.assertEqual((final.settled,final.reserved,final.unresolved,final.remaining,final.limit), (70,0,0,30,100))

    def test_policy_review_and_admitted_settlement(self):
        review = self.steps['policy_review'].details
        self.assertEqual(review['wrong_digest_code'],'policy_review_required')
        self.assertIs(review['approved'],True)
        self.assertEqual(review['digest'],'48f167a7e1983166a072f7b1d0bed09cac6c628e54d7a3e579774c25fe486fe2')
        admitted = self.steps['admit_and_settle']
        self.assertEqual(admitted.details, {
            'status':200, 'reserved_tokens':30, 'actual_tokens':18, 'released_tokens':12})
        self.assertEqual((admitted.ledger.settled,admitted.ledger.remaining),(18,82))

    def test_denials_explain_without_dispatch(self):
        denial = self.steps['policy_denials'].details
        self.assertEqual(denial['generation_dispatches'],0)
        expected = [(403,'model_not_allowed'), (403,'tool_disabled'), (429,'daily_token_limit')]
        self.assertEqual([(item['status'],item['code']) for item in denial['denials']],expected)
        for item in denial['denials']:
            with self.subTest(code=item['code']):
                self.assertTrue(item['summary'])
                self.assertTrue(item['next_step'])
                self.assertEqual(item, {'status':item['status'], **explanation(item['code'])})

    def test_sequential_denials_wait_for_previous_handler_to_release_admission(self):
        make_server = gateway.make_server
        reached_delayed_reply = threading.Event()

        def delayed_server(*args, **kwargs):
            server = make_server(*args, **kwargs)
            lock = server.broker.admission
            reply = server.RequestHandlerClass.reply
            denial_pending = threading.Event()
            next_lock_attempt = threading.Event()

            class AdmissionProbe:
                def acquire(self, blocking=True, timeout=-1):
                    if blocking and denial_pending.is_set():
                        next_lock_attempt.set()
                    acquired = lock.acquire(blocking, timeout)
                    if not blocking and denial_pending.is_set():
                        next_lock_attempt.set()
                    return acquired

                def release(self): lock.release()

            def delayed_reply(handler, status, body):
                is_model_denial = body.get('error', {}).get('code') == 'model_not_allowed'
                if is_model_denial: denial_pending.set()
                reply(handler, status, body)
                if is_model_denial:
                    if next_lock_attempt.wait(5): reached_delayed_reply.set()
                    denial_pending.clear()

            server.broker.admission = AdmissionProbe()
            server.RequestHandlerClass.reply = delayed_reply
            return server

        with patch.object(gateway,'make_server',side_effect=delayed_server):
            receipt = run_demo()
        self.assertTrue(reached_delayed_reply.is_set())
        denials = next(step.details['denials'] for step in receipt.steps if step.id == 'policy_denials')
        self.assertEqual([item['code'] for item in denials], ['model_not_allowed','tool_disabled','daily_token_limit'])

    def test_concurrent_reservations_cannot_overspend(self):
        race = self.steps['concurrent_overspend'].details
        self.assertEqual((race['counted'],race['generation_dispatches'],race['denied']), (2,1,1))
        self.assertEqual(race['denial_code'],'daily_token_limit')
        self.assertEqual(race['overspend'],0)
        held = race['in_flight']
        self.assertEqual((held['reserved'],held['settled'],held['remaining'],held['limit']), (50,18,32,100))

    def test_stream_loss_preserves_hold_and_reconcile_requires_evidence(self):
        lost = self.steps['mid_stream_loss_and_restart']
        self.assertEqual(lost.details['event_types'],['response.output_text.delta','response.failed'])
        self.assertEqual(lost.details['error_code'],'terminal_usage_missing')
        self.assertEqual((lost.ledger.reserved,lost.ledger.unresolved),(40,1))
        self.assertEqual((lost.details['retry_status'],lost.details['retry_code']),(429,'daily_token_limit'))

        reconciled = self.steps['operator_reconcile']
        self.assertIs(reconciled.details['missing_evidence_rejected'],True)
        self.assertIs(reconciled.details['applied'],True)
        self.assertIs(reconciled.details['replay_applied'],False)
        self.assertEqual((reconciled.details['charged_tokens'],reconciled.details['released_tokens']), (22,18))
        self.assertEqual((reconciled.ledger.settled,reconciled.ledger.reserved,reconciled.ledger.unresolved),(70,0,0))


class DemoCLITests(unittest.TestCase):
    def cli(self, *args, direct=False, no_color=None):
        env = os.environ.copy()
        env.pop('PYTHONPATH',None)
        env.pop('NO_COLOR',None)
        if no_color is not None: env['NO_COLOR'] = no_color
        entrypoint = ['script', str(ROOT/'demo/run.py')] if direct else ['-m','demo.run']
        result = run_child(entrypoint,args,cwd=ROOT,env=env,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        self.assertEqual(result.stderr,b'')
        return result.stdout

    def assertReceiptShape(self, value, node, definitions):
        if '$ref' in node:
            return self.assertReceiptShape(value,definitions[node['$ref'].removeprefix('#/$defs/')],definitions)
        if 'const' in node:
            self.assertIs(type(value),type(node['const']))
            self.assertEqual(value,node['const'])
        if 'type' not in node: return
        kind = node['type']
        self.assertIs(type(value),{'object':dict,'array':list,'integer':int,'boolean':bool,'string':str}[kind])
        if kind == 'object':
            self.assertEqual(set(value),set(node['required']))
            for key, item in value.items():
                with self.subTest(key=key):
                    self.assertReceiptShape(item,node['properties'][key],definitions)
        if kind == 'array':
            if 'prefixItems' in node:
                self.assertEqual(len(value),len(node['prefixItems']))
                for item, shape in zip(value,node['prefixItems']):
                    self.assertReceiptShape(item,shape,definitions)
            else:
                for item in value:
                    self.assertReceiptShape(item,node['items'],definitions)

    def test_json_is_canonical_and_matches_schema(self):
        output = self.cli('--json')
        self.assertEqual(output,self.cli('--json',direct=True))
        receipt = json.loads(output)
        self.assertEqual(output,(json.dumps(receipt,indent=2,sort_keys=True)+'\n').encode())
        schema = json.loads((ROOT/'demo/receipt.schema.json').read_text())
        self.assertReceiptShape(receipt,schema,schema['$defs'])

    def test_color_precedence_and_terminal_transcript(self):
        without_color = self.cli(no_color='1')
        self.assertEqual(without_color,self.cli('--color','--no-color'))
        self.assertNotIn(b'\x1b',without_color)
        for index in range(1,8):
            self.assertIn(f'[{index}/7]'.encode(),without_color)
        self.assertIn(b'INVARIANTS  PASS  6/6',without_color)
        self.assertLessEqual(max(map(len,without_color.splitlines())),88)
        self.assertIn(b'\x1b[',self.cli('--color',no_color='1'))

    def test_svg_export_matches_committed_transcript(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'recording.svg'
            json_output = self.cli('--json','--write-svg',str(path),direct=True)
            self.assertTrue(all(json.loads(json_output)['invariants'].values()))
            exported = path.read_bytes()
        self.assertEqual(ElementTree.fromstring(exported).tag,'{http://www.w3.org/2000/svg}svg')
        self.assertEqual(exported,SVG.read_bytes())

    def test_committed_svg_is_nonempty_public_xml(self):
        data = SVG.read_bytes()
        self.assertTrue(data)
        self.assertEqual(ElementTree.fromstring(data).tag,'{http://www.w3.org/2000/svg}svg')
        for host_path in (b'/home/', b'/Users/', b'/tmp/'):
            self.assertNotIn(host_path,data)

    def test_svg_rows_share_monospace_style_and_preserve_terminal_spacing(self):
        svg = ElementTree.fromstring(SVG.read_bytes())
        ns = {'svg':'http://www.w3.org/2000/svg'}
        style = svg.find('svg:style',ns).text
        self.assertRegex(style,r'\.terminal-text\s*\{[^}]*font-family:\s*[^;}]*monospace\s*;')
        self.assertRegex(style,r'\.terminal-text\s*\{[^}]*font-size:\s*14px\s*;')
        self.assertRegex(style,r'\.terminal-text\s*\{[^}]*white-space:\s*pre\s*;')
        rows = svg.findall('.//svg:text',ns)
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row.get('class'),'terminal-text')
            self.assertEqual(row.get('{http://www.w3.org/XML/1998/namespace}space'),'preserve')
        lines = [''.join(row.itertext()) for row in rows]
        self.assertIn('         allowlist.',lines)
        self.assertIn('         output reservation.',lines)
        balances = [line.index(' settled /') for line in lines if ' settled /' in line]
        self.assertEqual(len(balances),7)
        self.assertEqual(len(set(balances)),1)


if __name__ == '__main__': unittest.main()
