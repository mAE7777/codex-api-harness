"""Contracts for local setup and diagnostic automation."""
import ast
import contextlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import controller
from diagnostics import ERROR_REGISTRY, EXPLANATIONS, lookup_error_code


ROOT = Path(__file__).resolve().parents[1]
CODE_FIELDS = {'code', 'error_code', 'reason', 'quota_error', 'state_error'}


def literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def alternatives(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from alternatives(node.body)
        yield from alternatives(node.orelse)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            yield from alternatives(value)
    elif isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        for value in node.elts:
            yield from alternatives(value)


class ErrorProducers(ast.NodeVisitor):
    def __init__(self, filename):
        self.filename = filename
        self.function = ''
        self.codes = {'local':set(), 'doctor':set(), 'external':set()}
        self.tool_states = set()

    def collect(self, node, source=None):
        source = source or ('doctor' if self.filename=='controller.py' and self.function=='doctor' else 'local')
        self.codes[source].update(value for value in alternatives(node) if re.fullmatch(r'[a-z][a-z0-9_]*', value))

    def visit_FunctionDef(self, node):
        previous, self.function = self.function, node.name
        if node.name=='fail':
            for parameter, value in zip(reversed(node.args.args), reversed(node.args.defaults)):
                if parameter.arg=='code': self.collect(value)
        self.generic_visit(node)
        self.function = previous

    def visit_Dict(self, node):
        for key, value in zip(node.keys, node.values):
            if literal(key) in CODE_FIELDS: self.collect(value)
        self.generic_visit(node)

    def visit_keyword(self, node):
        if node.arg in CODE_FIELDS: self.collect(node.value)
        self.generic_visit(node)

    def visit_Call(self, node):
        name = node.func.id if isinstance(node.func, ast.Name) else ''
        args = node.args
        if name=='fail' and len(args)>1:
            if self.filename in {'harness_tools.py', 'runtime_controls.py'}: self.collect(args[1])
            elif self.filename=='tool-client.py': self.collect(args[0])
        elif name=='check' and self.filename=='controller.py' and self.function=='doctor' and len(args)>2:
            self.collect(args[2])
        elif name=='getattr' and len(args)>2 and literal(args[1])=='code':
            self.collect(args[2])
        elif name in {'ToolError', 'Error', 'json_error', 'public_error'} and args:
            self.collect(args[0])
        self.generic_visit(node)

    def visit_Assign(self, node):
        for target in node.targets:
            self.assignment(target, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        self.assignment(node.target, node.value)
        self.generic_visit(node)

    def assignment(self, target, value):
        if isinstance(target, ast.Subscript) and literal(target.slice) in CODE_FIELDS:
            self.collect(value)
        elif isinstance(target, ast.Attribute) and target.attr in CODE_FIELDS:
            self.collect(value)
        elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
            for name, item in zip(target.elts, value.elts):
                self.assignment(name, item)
        elif isinstance(target, ast.Name):
            if target.id in CODE_FIELDS and self.function:
                self.collect(value)
            elif self.filename=='gateway.py' and self.function=='public_error' and target.id=='mapping':
                for row in value.elts: self.collect(row.elts[1])
            elif self.filename=='harness_tools.py' and self.function=='status' and target.id=='state':
                self.tool_states.update(alternatives(value))

    def visit_Compare(self, node):
        if (self.filename=='gateway.py' and self.function in {'provider_error','stream_failure'}
                and isinstance(node.left, ast.Name) and node.left.id=='code'):
            for value in node.comparators: self.collect(value, 'external')
        self.generic_visit(node)


class ErrorRegistryTests(unittest.TestCase):
    def test_registry_matches_fixed_code_producers_in_both_directions(self):
        sources = {'local':set(), 'doctor':set(), 'external':set()}
        for directory in ('app','kit'):
            for path in sorted((ROOT/directory).glob('*.py')):
                if path.name=='diagnostics.py': continue
                collector = ErrorProducers(path.name)
                collector.visit(ast.parse(path.read_text(), filename=str(path)))
                if collector.tool_states:
                    collector.codes['local'].update('tool_'+state for state in collector.tool_states-{'ready'})
                for source, codes in collector.codes.items(): sources[source].update(codes)
        sources['external'] -= sources['local']
        sources['doctor'] -= sources['local'] | sources['external']
        self.assertEqual(set(ERROR_REGISTRY), set().union(*sources.values()))
        for source, expected in sources.items():
            with self.subTest(source=source):
                self.assertEqual({code for code, entry in ERROR_REGISTRY.items() if entry.source==source}, expected)

    def test_registry_entries_and_doc_links(self):
        self.assertEqual(set(EXPLANATIONS), set(ERROR_REGISTRY))
        for code, entry in ERROR_REGISTRY.items():
            with self.subTest(code=code):
                self.assertEqual(entry.code, code)
                self.assertTrue(entry.meaning and entry.next_step)
                self.assertEqual(EXPLANATIONS[code], (entry.meaning, entry.next_step))
                name, _, anchor = entry.docs_anchor.partition('#')
                path = ROOT/name
                self.assertTrue(path.is_relative_to(ROOT) and path.is_file(), entry.docs_anchor)
                if anchor:
                    headings = re.findall(r'^#{1,6} +(.+?)\s*$', path.read_text(), flags=re.MULTILINE)
                    self.assertIn(anchor, [re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-') for title in headings])


class DiagnosticCLITests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        self.enterContext(patch.object(controller, 'ROOT', self.root))

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with patch('sys.argv', ['codex-api', *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            returncode = controller.main()
        return returncode, out.getvalue(), err.getvalue()

    def test_explain_code_human_and_json(self):
        code = 'daily_token_limit'
        entry = lookup_error_code(code)
        self.assertEqual(entry.meaning, 'The daily pool cannot cover the full input and output reservation.')
        rc, out, err = self.cli('explain', code)
        self.assertEqual((rc, err), (0, ''))
        self.assertEqual(out.splitlines(), ['['+code+'] '+entry.meaning, 'Next: '+entry.next_step, 'Docs: '+entry.docs_anchor])
        rc, out, err = self.cli('explain', code, '--json')
        self.assertEqual((rc, err), (0, ''))
        self.assertEqual(json.loads(out), {'code':code, 'meaning':entry.meaning, 'summary':entry.meaning,
                         'next_step':entry.next_step, 'docs_anchor':'docs/OPERATIONS.md#common-messages',
                         'registered':True, 'source':'local'})

    def test_list_and_empty_history_are_json(self):
        rc, out, err = self.cli('explain', '--list', '--json')
        self.assertEqual((rc, err), (0, ''))
        self.assertEqual(json.loads(out), [ERROR_REGISTRY[code].to_dict() for code in sorted(ERROR_REGISTRY)])
        rc, out, err = self.cli('explain', '--json')
        self.assertEqual((rc, err), (0, ''))
        self.assertEqual(json.loads(out), {'status':'no_recent_error', 'code':None,
                         'next_step':'Run codex-api doctor or list codes with codex-api explain --list.'})

    def test_explain_enriches_saved_error_and_falls_back_for_unknown_provider_code(self):
        path = self.root/'last-error.json'
        path.write_text(json.dumps({'code':'daily_token_limit', 'message':'No model request was sent.', 'status':429,
                                    'upstream_detail':'unsafe-detail-not-for-output'}))
        rc, out, err = self.cli('explain', '--json')
        self.assertEqual((rc, err), (0, ''))
        result = json.loads(out)
        self.assertTrue(result['registered'])
        self.assertEqual(result['message'], 'No model request was sent.')
        self.assertEqual(result['status'], 429)
        self.assertNotIn('unsafe-detail-not-for-output', out)
        secret = 'sk-'+'a'*32
        path.write_text(json.dumps({'code':'future_provider_error', 'message':'Unexpected value '+secret}))
        rc, out, err = self.cli('explain', '--json')
        self.assertEqual((rc, err), (0, ''))
        self.assertNotIn(secret, out)
        result = json.loads(out)
        self.assertFalse(result['registered'])
        self.assertEqual(result['docs_anchor'], 'docs/OPERATIONS.md#common-messages')

    def test_explain_rejects_conflicting_options_with_usage_status(self):
        with self.assertRaises(SystemExit) as error:
            self.cli('explain', 'daily_token_limit', '--list')
        self.assertEqual(error.exception.code, 2)

    def test_doctor_prints_registered_actions_and_preserves_exit_status(self):
        (self.root/'verification.json').write_text('{"openai":{}}')
        with (patch.object(controller, 'integrity'),
              patch.object(controller, 'workspace_check'),
              patch.object(controller, 'credentials', return_value={'OPENAI_API_KEY':'fake-unit-test-value'}),
              patch.object(controller, 'verify_guest'),
              patch.object(controller, 'quota_snapshot', return_value={'unresolved_requests':0, 'safety_stop':False}),
              patch.object(controller, 'subscription_unchanged', return_value=False),
              patch.object(controller, 'runtime_state', return_value='stopped')):
            rc, out, err = self.cli('doctor', '--json')
            self.assertEqual((rc, err), (1, ''))
            result = json.loads(out)
            self.assertFalse(result['passed'])
            self.assertEqual(result['provider_requests'], 0)
            self.assertTrue(result['redacted'])
            items = {item['code']:item for item in result['checks'] if 'code' in item}
            for code in ('subscription_config_changed','free_eligibility_unconfirmed','isolation_acceptance_missing'):
                entry = ERROR_REGISTRY[code]
                self.assertEqual(items[code]['next_step'], entry.next_step)
                self.assertEqual(items[code]['docs_anchor'], entry.docs_anchor)
            rc, out, err = self.cli('doctor')
            self.assertEqual((rc, err), (1, ''))
            self.assertIn('Next: Run codex-api prepare to verify the dedicated sandbox. (SETUP.md)', out)
            (self.root/'readiness.json').write_text(json.dumps(dict.fromkeys(
                ('filesystem_tested', 'network_tested', 'host_integrations_absent'), True)))
            self.assertEqual(self.cli('doctor', '--json')[0], 0)
