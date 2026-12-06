"""Contracts for local setup and diagnostic automation."""
import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import controller
from diagnostics import ERROR_REGISTRY, EXPLANATIONS, ErrorCodeEntry, _build_registry, lookup_error_code
from guard import Denied, atomic_json
from harness_tools import defaults as tool_defaults
from onboarding import READINESS, configure
from policy import legacy
from shared import Team
from test_install import setup


ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = not sys.flags.isolated or (ROOT/'scripts/check_public.py').is_file()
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
    def test_registry_rejects_duplicate_codes(self):
        first = ErrorCodeEntry('same_code','First meaning','First action','SETUP.md','local')
        second = ErrorCodeEntry('same_code','Different meaning','Second action','SETUP.md','doctor')
        with self.assertRaisesRegex(ValueError,'Duplicate error code: same_code'):
            _build_registry((first,second))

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
                if not CHECKOUT: continue
                name, _, anchor = entry.docs_anchor.partition('#')
                path = ROOT/name
                self.assertTrue(path.is_relative_to(ROOT) and path.is_file(), entry.docs_anchor)
                if anchor:
                    headings = re.findall(r'^#{1,6} +(.+?)\s*$', path.read_text(), flags=re.MULTILINE)
                    self.assertIn(anchor, [re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-') for title in headings])


def controller_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with patch('sys.argv', ['codex-api', *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        returncode = controller.main()
    return returncode, out.getvalue(), err.getvalue()


class DiagnosticCLITests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        self.enterContext(patch.object(controller, 'ROOT', self.root))

    def cli(self, *args):
        return controller_cli(*args)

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

    def test_credentials_json_never_opens_key_and_human_has_next(self):
        path = self.root/'openai-key.env'
        sentinel = 'PRIVATE_CREDENTIAL_SENTINEL'
        path.write_text(sentinel)
        with patch.object(Path,'open',side_effect=AssertionError('The key file must not be opened')):
            rc, out, err = self.cli('credentials','--json')
            self.assertEqual((rc,err),(0,''))
            self.assertNotIn(sentinel,out)
            result = json.loads(out)
            self.assertEqual(set(result),{'path','exists','instructions','next_step'})
            self.assertEqual(result['path'],str(path))
            self.assertIs(result['exists'],True)
            self.assertIn('Do not paste',result['instructions'])
            human = self.cli('credentials')[1]
            self.assertNotIn(sentinel,human)
            self.assertIn('Next: '+result['next_step'],human)
        path.unlink()
        self.assertIs(json.loads(self.cli('credentials','--json')[1])['exists'],False)

    def test_help_and_protected_paths_json_and_human_next(self):
        rc, out, err = self.cli('help','--json')
        self.assertEqual((rc,err),(0,''))
        help_result = json.loads(out)
        self.assertEqual(set(help_result),{'schema_version','commands','exit_codes'})
        self.assertEqual(help_result['schema_version'],'1.0')
        self.assertTrue({'help','credentials','protect','status','doctor','explain'} <= set(help_result['commands']))
        self.assertEqual(help_result['exit_codes'],{'ok':0,'error':1,'usage':2,'interrupted':130})
        self.assertIn('Next: Run codex-api doctor',self.cli('help')[1])
        self.assertEqual(json.loads(self.cli('protect','list','--json')[1]),{'protected_paths':[]})
        atomic_json(self.root/'protected-paths.json',['private/notes.txt'])
        rc, out, err = self.cli('protect','list','--json')
        self.assertEqual((rc,err),(0,''))
        self.assertEqual(json.loads(out),{'protected_paths':['private/notes.txt']})
        self.assertIn('private/notes.txt\nNext: ',self.cli('protect','list')[1])

    def test_status_next_and_handled_error_exit_codes(self):
        with (patch.object(controller,'runtime_state',return_value='stopped'),
              patch.object(controller,'blockers',return_value=[]),
              patch.object(controller,'quota_snapshot',return_value={}),
              patch.object(controller,'subscription_unchanged',return_value=True)):
            self.assertIn('Next: '+ERROR_REGISTRY['gateway_stopped'].next_step,self.cli('status')[1])
        with (patch.object(controller,'runtime_state',return_value='running'),
              patch.object(controller,'blockers',return_value=['Startup verification is incomplete']),
              patch.object(controller,'quota_snapshot',return_value={}),
              patch.object(controller,'subscription_unchanged',return_value=True)):
            self.assertIn('Next: Run codex-api doctor',self.cli('status')[1])
        code = 'quota_history_unknown'
        with patch.object(controller,'status',side_effect=Denied('Prior usage needs review.',code=code)):
            rc, out, err = self.cli('usage')
            self.assertEqual((rc,out),(1,''))
            self.assertIn('Next: '+ERROR_REGISTRY[code].next_step,err)
            rc, out, err = self.cli('usage','--json')
            self.assertEqual((rc,err),(1,''))
            self.assertEqual(json.loads(out)['code'],code)
        with patch.object(controller,'status',side_effect=KeyboardInterrupt):
            rc, out, err = self.cli('status','--json')
            self.assertEqual((rc,err),(130,''))
            self.assertEqual(json.loads(out)['status'],'interrupted')
        with self.assertRaises(SystemExit) as error:
            self.cli('help','--invalid')
        self.assertEqual(error.exception.code,2)
        with self.assertRaises(SystemExit) as error:
            self.cli('session','native','--invalid')
        self.assertEqual(error.exception.code,2)

    def test_policy_check_preserves_field_error_and_registry_guidance(self):
        draft = self.root/'draft.json'
        policy = legacy()
        policy['defaults']['output_token_cap'] = 0
        atomic_json(draft,policy)
        rc, out, err = self.cli('policy','check',str(draft),'--json')
        self.assertEqual((rc,err),(1,''))
        result = json.loads(out)
        entry = ERROR_REGISTRY['policy_invalid']
        self.assertEqual(result['code'],entry.code)
        self.assertIn('Output reservation cap must be an integer between',result['message'])
        self.assertEqual((result['meaning'],result['next_step'],result['docs_anchor']),
                         (entry.meaning,entry.next_step,entry.docs_anchor))
        rc, out, err = self.cli('policy','check',str(draft))
        self.assertEqual((rc,out),(1,''))
        self.assertIn(result['message'],err)
        self.assertIn('Next: '+entry.next_step,err)
        self.assertIn('Docs: '+entry.docs_anchor,err)

    def test_read_only_team_json_does_not_show_invitation_token(self):
        owner_state = {'period':'today','revision':7,'members':[],'requests':[]}
        with patch('shared._owner_call',return_value=owner_state):
            for action, expected in (
                ('status',owner_state),('allocations',{'period':'today','revision':7,'members':[]}),
                ('requests',{'requests':[]}),('reconcile',owner_state)):
                with self.subTest(action=action):
                    rc, out, err = self.cli('team',action,'--json')
                    self.assertEqual((rc,err),(0,''))
                    self.assertEqual(json.loads(out),expected)
        invite = self.root/'private-invite.json'
        sentinel = 'INVITATION_SENTINEL_'*4
        atomic_json(invite,{'version':1,'coordinator_id':'example','member_id':'member',
                          'endpoint':'http://127.0.0.1:49189','token':sentinel})
        atomic_json(self.root/'verification.json',{'openai':{}})
        rc, out, err = self.cli('team','join','--json','--invite',str(invite),'--inspect')
        self.assertEqual((rc,err),(0,''))
        self.assertIn('effective_daily_limits',json.loads(out))
        self.assertNotIn(sentinel,out)
        self.assertFalse((self.root/'team-client.json').exists())

    def test_json_flag_does_not_enable_mutations_or_change_positionals(self):
        for args in (
            ('policy','template'),('controls','draft',str(self.root/'draft')),('tools','template'),
            ('checkpoint','create','file'),('extensions','stage','file'),('upgrade','recover'),
            ('credentials','stage'),('protect','add','file'),('team','join','--invite','file'),
            ('team','reconcile','--apply=receipt'),('team','reconcile','--templ','report'),
            ('reconcile','--template','request')):
            with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                self.cli(*args,'--json')
            self.assertEqual(error.exception.code,2)
        self.assertEqual(list(self.root.iterdir()),[])
        rc, out, err = self.cli('policy','check','--','--json')
        self.assertEqual((rc,out),(1,''))
        self.assertIn('policy_invalid',err)


class SetupContractTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home, self.launcher = self.base/'private', self.base/'bin/codex-api'
        self.owner, self.project = self.base/'owner', self.base/'project'
        self.owner.mkdir()
        self.sbx = self.base/'sbx'
        self.sbx.write_text('#!'+sys.executable+'\nprint("sbx version v'+setup.SBX_VERSION+'")\n')
        self.sbx.chmod(0o700)
        self.enterContext(patch.object(Path,'home',return_value=self.owner))
        self.enterContext(patch.object(setup,'default_sbx',return_value=self.sbx))
        self.enterContext(patch.object(setup.platform,'system',return_value='Darwin'))
        self.enterContext(patch.object(setup.platform,'machine',return_value='arm64'))

    def cli(self, command, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = setup.main([command,'--home',str(self.home),'--launcher',str(self.launcher),*args])
        return rc,out.getvalue(),err.getvalue()

    def contract(self, command, *args):
        rc, out, err = self.cli(command,'--json',*args)
        self.assertEqual((rc,err),(0,''))
        result = json.loads(out)
        self.assert_schema(result,command)
        return result

    def assert_schema(self, result, command):
        expected = {'schema_version','command','mode','phase','resumable','progress','next_action','owner_choices','target','blockers'}
        if command!='next': expected.add('steps')
        if command=='inspect':
            expected.update({'os','architecture','python_version','supported','sandbox_cli_found','sandbox_cli_version',
                             'python_requirement','sandbox_requirement','existing_subscription_config','existing_launcher',
                             'existing_harness','install_directory','launcher_directory','launcher_on_path','provider_requests','secret_contents_read'})
        self.assertEqual(set(result),expected)
        self.assertEqual((result['schema_version'],result['command']),('1.0',command))
        self.assertIn(result['mode'],{'unknown','personal','team_coordinator','team_member'})
        self.assertIsInstance(result['phase'],str)
        self.assertIs(type(result['resumable']),bool)
        progress = result['progress']
        self.assertEqual(set(progress),{'completed_steps','total_steps','completed_ids','pending_ids','percent'})
        for key in ('completed_steps','total_steps','percent'): self.assertIs(type(progress[key]),int)
        for key in ('completed_ids','pending_ids'):
            self.assertIs(type(progress[key]),list)
            self.assertTrue(all(isinstance(value,str) for value in progress[key]))
        self.assertEqual(progress['completed_steps'],len(progress['completed_ids']))
        self.assertEqual(progress['total_steps'],len(progress['completed_ids'])+len(progress['pending_ids']))
        target = result['target']
        self.assertEqual(set(target),{'home','launcher','installed','upgrade_pending','config_present',
                                      'credentials_file_path','credentials_status','launcher_conflict'})
        for key in ('installed','upgrade_pending','config_present','launcher_conflict'): self.assertIs(type(target[key]),bool)
        for key in ('home','launcher','credentials_status'): self.assertIsInstance(target[key],str)
        self.assertIsInstance(target['credentials_file_path'],(str,type(None)))
        for key in ('owner_choices','blockers'): self.assertIs(type(result[key]),list)
        for choice in result['owner_choices']:
            self.assertEqual(set(choice),{'id','prompt','required','resolved','current_value','options','docs_anchor'})
            self.assertIs(type(choice['required']),bool)
            self.assertIs(type(choice['resolved']),bool)
            self.assertIsInstance(choice['current_value'],(str,type(None)))
            self.assertTrue(choice['options'][0]['recommended'])
            self.assertEqual(sum(option['recommended'] for option in choice['options']),1)
            for option in choice['options']:
                self.assertEqual(set(option),{'id','label','recommended','consequence'})
                self.assertIs(type(option['recommended']),bool)
                self.assertTrue(option['consequence'])
                self.assertEqual(option['consequence'].splitlines(),[option['consequence']])
        for blocker in result['blockers']:
            self.assertEqual(set(blocker),{'code','meaning','next_step','docs_anchor'})
            self.assertIn(blocker['code'],ERROR_REGISTRY)
            self.assertEqual(blocker['next_step'],ERROR_REGISTRY[blocker['code']].next_step)
        action_keys = {'title','summary','owner_action','command','required_choices','blocking_reasons','docs_anchor'}
        if result['next_action'] is not None:
            self.assertEqual(set(result['next_action']),action_keys|{'step_id'})
            self.assertIs(type(result['next_action']['owner_action']),bool)
            self.assertIsInstance(result['next_action']['command'],(str,type(None)))
        else: self.assertEqual(result['phase'],'ready')
        for step in result.get('steps',[]):
            self.assertEqual(set(step),action_keys|{'id','status'})
            self.assertIn(step['status'],{'completed','current','pending','blocked','skipped'})

    def install(self):
        return setup.install(self.home,self.project,self.sbx,launcher=self.launcher)

    def test_installed_delegates_accept_explicit_json(self):
        self.install()
        (self.home/'openai-key.env').write_text('OPENAI_API_KEY=fake-unit-test-key\n')
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home,['--organization','org-FAKE1','--project','proj_FAKE1','--exclusive-organization',
                                 '--baseline-a','5','--baseline-b','8'])
        def invoke(*args):
            rc, out, err = controller_cli(*args)
            self.assertEqual((rc,err),(0,''))
            return json.loads(out)

        with (patch.object(controller,'ROOT',self.home), patch.object(controller,'WORKSPACE',self.project)):
            policy = invoke('policy','show','--json')
            draft = self.home/'review-policy.json'
            atomic_json(draft,policy['policy'])
            self.assertIs(invoke('policy','check','--json',str(draft))['valid'],True)
            controls = invoke('start','controls','show','--json')
            draft = self.home/'review-controls.json'
            atomic_json(draft,controls)
            self.assertEqual(invoke('controls','inspect',str(draft),'--json')['controls'],controls)
            self.assertEqual(invoke('tools','status','--json')['provider_requests'],0)
            draft = self.home/'review-tools.json'
            atomic_json(draft,tool_defaults())
            self.assertEqual(invoke('tools','check',str(draft),'--json')['provider_requests'],0)
            (self.project/'review.txt').write_text('example')
            checkpoint = invoke('checkpoint','create','review.txt')['id']
            self.assertEqual(invoke('checkpoint','list','--json'),{'checkpoints':[checkpoint]})
            self.assertEqual(invoke('checkpoint','preview',checkpoint,'--json')['changes'][0]['path'],'review.txt')
            self.assertFalse(invoke('upgrade','list','--json')['activation_pending'])
            self.assertIs(invoke('extensions','verify','--json')['verified'],True)
            folder = self.base/'review-skill'
            folder.mkdir()
            (folder/'SKILL.md').write_text('---\nname: review-skill\ndescription: Review a release.\n---\nReview local changes.\n')
            digest = invoke('extensions','stage',str(folder))['digest']
            self.assertEqual(invoke('extensions','inspect',digest,'--json')['digest'],digest)

    def test_uninstalled_json_goldens_and_human_next_and_plan(self):
        golden = {
            'schema_version':'1.0','mode':'unknown','phase':'install','resumable':False,'blockers':[],
            'progress':{'completed_steps':0,'total_steps':2,'completed_ids':[],'pending_ids':['install','choose_mode'],'percent':0},
            'next_action':{'step_id':'install','title':'Install the private environment','owner_action':True,'command':None,
                           'summary':'After the owner approves the project and runtime, run setup.py install with the absolute workspace, home, and launcher paths.',
                           'required_choices':['project_mount'],'blocking_reasons':[],'docs_anchor':'SETUP.md#2-choose-the-project-and-installation'},
            'target':{'home':'<BASE>/private','launcher':'<BASE>/bin/codex-api','installed':False,'upgrade_pending':False,
                      'config_present':False,'credentials_file_path':'<BASE>/private/openai-key.env',
                      'credentials_status':'missing','launcher_conflict':False}}
        for command in ('inspect','plan','next'):
            with self.subTest(command=command):
                result = self.contract(command)
                projected = {key:result[key] for key in golden}
                self.assertEqual(json.loads(json.dumps(projected).replace(str(self.base),'<BASE>')),golden)
                expected_modes = ['project_mount'] if command=='next' else ['project_mount','setup_mode']
                self.assertEqual([choice['id'] for choice in result['owner_choices']],expected_modes)
                if command!='next': self.assertEqual([(step['id'],step['status']) for step in result['steps']],
                                                     [('install','current'),('choose_mode','pending')])
                if command=='inspect':
                    self.assertEqual(result['install_directory'],str(self.home))
                    self.assertEqual(result['launcher_directory'],str(self.launcher.parent))
                    self.assertEqual(result['sandbox_cli_version'],setup.SBX_VERSION)
                    self.assertEqual((result['provider_requests'],result['secret_contents_read']),(0,False))
        next_text = (
            'Setup install (unknown): 0/2 steps complete.\n'
            'Next: Install the private environment\n'
            '  After the owner approves the project and runtime, run setup.py install with the absolute workspace, home, and launcher paths.\n'
            '  Owner: Which dedicated project may the sandbox mount?\n'
            '    New empty project [recommended]: Start with an empty directory and leave existing projects untouched.\n'
            '    Approved existing project: Mount the original project live; edits and deletions affect the real files.\n'
            '  Docs: SETUP.md#2-choose-the-project-and-installation\n')
        self.assertEqual(self.cli('next'),(0,next_text,''))
        self.assertEqual(self.cli('plan'),(0,next_text+
            '\nPlan:\n[next] Install the private environment\n[ ] Choose setup mode\n'
            '  Owner: Who will use this installation?\n'
            '    Personal [recommended]: Use one API account and one project with a private ledger.\n'
            '    Team coordinator: Host the shared ledger; use a separate client to run Codex.\n'
            '    Team member: Join a reviewed coordinator invitation without a local OpenAI key.\n',''))

    def test_setup_reads_probe_the_explicit_runtime_instead_of_the_default(self):
        with patch.object(setup,'default_sbx',return_value=None):
            for command in ('inspect','plan','next'):
                with self.subTest(command=command):
                    implicit = self.contract(command)
                    self.assertIn('sandbox_runtime',implicit['next_action']['required_choices'])
                    explicit = self.contract(command,'--sbx',str(self.sbx))
                    self.assertNotIn('sandbox_runtime',explicit['next_action']['required_choices'])
            inventory = setup.inspect_context(self.home,self.launcher,sbx=self.sbx)
            self.assertEqual(inventory['sandbox_cli_version'],setup.SBX_VERSION)

    def test_unusable_explicit_sandbox_runtime_offers_private_bootstrap(self):
        missing = self.base/'missing-sbx'
        non_executable = self.base/'non-executable-sbx'
        non_executable.touch(mode=0o600)
        for path in (missing, non_executable, self.base):
            with self.subTest(path=path):
                inventory = self.contract('inspect','--sbx',str(path))
                self.assertFalse(inventory['sandbox_cli_found'])
                self.assertIsNone(inventory['sandbox_cli_version'])
                choice = next(choice for choice in inventory['owner_choices'] if choice['id']=='sandbox_runtime')
                self.assertIn('bootstrap',[option['id'] for option in choice['options']])

    def test_installed_unconfigured_mode_goldens(self):
        self.install()
        cases = (
            ('unknown', 'choose_mode', ['install'], ['choose_mode'], ['setup_mode']),
            ('personal', 'create_policy_draft', ['install','choose_mode'], ['create_policy_draft','configure_account','prepare_sandbox'], []),
            ('team_coordinator', 'create_policy_draft', ['install','choose_mode'], ['create_policy_draft','initialize_coordinator','configure_members'], []),
            ('team_member', 'join_team', ['install','choose_mode'], ['join_team','prepare_sandbox'], ['invitation_review']))
        for mode, phase, completed, pending, choices in cases:
            with self.subTest(mode=mode):
                args = () if mode=='unknown' else ('--mode',mode)
                result = self.contract('plan',*args)
                self.assertEqual((result['mode'],result['phase'],result['resumable']),(mode,phase,True))
                self.assertEqual((result['progress']['completed_ids'],result['progress']['pending_ids']),(completed,pending))
                self.assertEqual(result['next_action']['required_choices'],choices)
                selection = [item['id'] for item in self.contract('next',*args)['owner_choices']]
                self.assertEqual(selection,choices)
                self.assertEqual(result['target']['credentials_status'],
                                 {'team_coordinator':'per_project','team_member':'not_required'}.get(mode,'present_unverified'))
                if mode=='team_member': self.assertNotIn('credentials_placement',[item['id'] for item in result['owner_choices']])
                if mode=='team_coordinator': self.assertEqual(result['steps'][-1]['status'],'skipped')
        (self.home/'policy-draft.json').write_text('{}')
        drafted = self.contract('next','--mode','personal')
        self.assertEqual(drafted['phase'],'configure_account')
        self.assertEqual([item['id'] for item in drafted['owner_choices']],
                         ['policy_review','credentials_placement','billing_policy','organization_callers'])
        self.assertTrue(all(item['current_value'] is None for item in drafted['owner_choices']))

    def test_coordinator_handover_uses_saved_member_billing_without_opening_project_key(self):
        self.install()
        receipt_path = self.home/'verification.json'
        receipt = json.loads(receipt_path.read_text())
        receipt['openai']['policy'] = legacy()
        atomic_json(receipt_path,receipt)
        team_home = self.home/'team'
        team = Team.initialize(team_home,'org-FAKE1',0,0,all_traffic=True)
        try:
            self.assertEqual(self.contract('next')['next_action']['step_id'],'configure_members')
            member = team.add_member('review-member','proj_FAKE1',100,100)
            team.billing('review-member',charges=True)
        finally: team.close()
        self.assertEqual(self.contract('next')['next_action']['step_id'],'configure_members')
        path = Path(member['key_file'])
        sentinel = 'COORDINATOR_KEY_SENTINEL' * 4
        path.write_text('OPENAI_API_KEY='+sentinel+'\n')

        def snapshot():
            return {str(p.relative_to(team_home)):(p.lstat().st_size,p.lstat().st_mtime_ns)
                    for p in [team_home,*team_home.rglob('*')]}

        def refuse_key_opens(open_file):
            def guarded(name,*args,**kwargs):
                if not isinstance(name,int): self.assertNotEqual(Path(name).name,path.name)
                return open_file(name,*args,**kwargs)
            return guarded

        before = snapshot()
        with (patch('os.open',side_effect=refuse_key_opens(os.open)),
              patch('io.open',side_effect=refuse_key_opens(io.open)),
              patch('builtins.open',side_effect=refuse_key_opens(open))):
            plan = self.contract('plan')
            self.assertEqual((plan['mode'],plan['phase'],plan['next_action']),('team_coordinator','ready',None))
            self.assertIn('configure_members',plan['progress']['completed_ids'])
            self.assertEqual(plan['progress']['percent'],100)
            self.assertNotIn(sentinel,json.dumps(plan))
            self.assertNotIn('review-member',json.dumps(plan))
            choices = {choice['id']:choice for choice in plan['owner_choices']}
            self.assertEqual(choices['billing_policy']['current_value'],'metered')
            self.assertIn('Ready for coordinator handover.',self.cli('next')[1])
        self.assertEqual(snapshot(),before)
        team = Team(team_home)
        try: team.revoke('review-member')
        finally: team.close()
        self.assertEqual(self.contract('next')['next_action']['step_id'],'configure_members')

    def test_pending_upgrade_golden(self):
        self.install()
        (self.home/'upgrade-pending.json').write_text('{"private_detail":"not for output"}')
        result = self.contract('next')
        self.assertEqual((result['phase'],result['resumable'],result['target']['upgrade_pending']),('blocked',True,True))
        self.assertEqual([item['code'] for item in result['blockers']],['upgrade_pending'])
        action = result['next_action']
        self.assertEqual(action['step_id'],'recover_upgrade')
        self.assertEqual(action['blocking_reasons'],['upgrade_pending'])
        self.assertEqual(action['command'].replace(str(self.base),'<BASE>'),'python3 setup.py recover --home <BASE>/private')
        self.assertNotIn('not for output',json.dumps(result))

    def test_legacy_installations_require_review_before_recommending_policy_commands(self):
        self.install()
        path = self.home/'installation.json'
        manifest = json.loads(path.read_text())
        for version, layout, form, guidance, docs in (
            ('0.1.0',None,{'commands':'','resolve_app':False},'layout migration',
             'SETUP.md#2-choose-the-project-and-installation'),
            ('0.2.0',2,{'commands':'team|extensions|protect|upgrade|'},'state-preserving upgrade',
             'docs/UPDATES.md#update'),
        ):
            with self.subTest(version=version):
                metadata = dict(manifest,harness_version=version)
                if layout is None: metadata.pop('layout_version')
                atomic_json(path,metadata)
                self.launcher.write_text(setup.launcher_text(self.home,**form))
                plan = self.contract('plan','--mode','personal')
                self.assertFalse(plan['target']['launcher_conflict'])
                self.assertEqual(plan['phase'],'blocked')
                self.assertEqual(plan['next_action']['step_id'],'review_legacy_upgrade')
                self.assertIn(guidance,plan['next_action']['summary'])
                self.assertEqual(plan['next_action']['docs_anchor'],docs)
                if CHECKOUT:
                    name, _, anchor = docs.partition('#')
                    headings = re.findall(r'^#{1,6} +(.+?)\s*$', (ROOT/name).read_text(), flags=re.MULTILINE)
                    self.assertIn(anchor,[re.sub(r'[^\w -]','',title.lower()).replace(' ','-') for title in headings])
                self.assertEqual([item['code'] for item in plan['blockers']],['upgrade_review_required'])
                self.assertTrue(all(step['command'] is None for step in plan['steps']))

    def test_configured_ready_golden_and_conflicting_mode(self):
        self.install()
        key = self.home/'openai-key.env'
        key.write_text('OPENAI_API_KEY=fake-unit-test-key\n')
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home,['--organization','org-FAKE1','--project','proj_FAKE1','--exclusive-organization',
                                 '--baseline-a','5','--baseline-b','8','--allow-api-charges'])
        (self.home/'readiness.json').write_text(json.dumps(dict.fromkeys(READINESS,True)))
        state = self.contract('plan')
        self.assertEqual((state['phase'],state['mode'],state['resumable'],state['next_action']),('ready','personal',True,None))
        self.assertEqual(state['progress'],{'completed_steps':5,'total_steps':5,'completed_ids':
                         ['install','choose_mode','create_policy_draft','configure_account','prepare_sandbox'],'pending_ids':[],'percent':100})
        choices = {choice['id']:choice for choice in state['owner_choices']}
        self.assertEqual(choices['billing_policy']['current_value'],'metered')
        self.assertTrue(choices['policy_review']['resolved'])
        self.assertEqual(self.contract('next')['owner_choices'],[])
        conflict = self.contract('next','--mode','team_member')
        self.assertEqual((conflict['phase'],conflict['mode'],conflict['next_action']['step_id']),('blocked','personal','review_mode'))

    def test_explicit_workspace_cannot_resume_a_different_installation(self):
        self.install()
        other = self.base/'other'
        other.mkdir()
        for command in ('inspect','plan','next'):
            with self.subTest(command=command):
                result = self.contract(command,'--workspace',str(other))
                self.assertEqual((result['phase'],result['resumable']),('blocked',False))
                self.assertEqual(result['next_action']['step_id'],'review_workspace')
                self.assertIsNone(result['next_action']['command'])
        self.assertTrue(self.contract('next','--workspace',str(self.project))['resumable'])

    def test_interrupted_first_account_render_requires_sandbox_approval_not_rebinding(self):
        self.install()
        (self.home/'openai-key.env').write_text('OPENAI_API_KEY=fake-unit-test-key\n')
        args=['--organization','org-FAKE1','--project','proj_FAKE1','--exclusive-organization',
              '--baseline-a','5','--baseline-b','8','--allow-api-charges']
        with patch('extensions._invalidate',side_effect=OSError('synthetic interruption')):
            with self.assertRaisesRegex(OSError,'synthetic interruption'):
                configure(self.home,args)
        journal=self.home/'policy-render-pending.json'
        self.assertTrue(journal.is_file())
        with self.assertRaisesRegex(Denied,'Account configuration already exists'):
            configure(self.home,args)
        result=self.contract('next')
        self.assertEqual(result['next_action']['step_id'],'recover_policy_render')
        self.assertTrue(result['next_action']['owner_action'])
        self.assertEqual(result['next_action']['required_choices'],['sandbox_preparation'])
        self.assertEqual([choice['id'] for choice in result['owner_choices']],['sandbox_preparation'])
        self.assertIn('mount the bound workspace',result['owner_choices'][0]['options'][0]['consequence'])
        self.assertEqual(result['next_action']['command'],shlex.join([str(self.home/'bin/codex-api'),'prepare']))
        from configuration import refresh_guest
        refresh_guest(self.home)
        self.assertFalse(journal.exists())
        self.assertEqual(self.contract('next')['next_action']['step_id'],'prepare_sandbox')

    def test_configured_installation_requires_its_own_launcher(self):
        self.install()
        (self.home/'openai-key.env').write_text('OPENAI_API_KEY=fake-unit-test-key\n')
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home,['--organization','org-FAKE1','--project','proj_FAKE1','--exclusive-organization',
                                 '--baseline-a','5','--baseline-b','8','--allow-api-charges'])
        atomic_json(self.home/'readiness.json',dict.fromkeys(READINESS,True))
        self.assertEqual(self.contract('next')['phase'],'ready')
        other_python = self.base/'Other Python'
        other_python.symlink_to(sys.executable)
        current = setup.launcher_text(self.home)
        other_wrapper = current.replace(shlex.quote(str(Path(sys.executable).resolve())),shlex.quote(str(other_python)),1)
        for wrapper in (other_wrapper,other_wrapper.replace('|billing|policy|team','|billing|team',1)):
            self.launcher.write_text(wrapper)
            self.assertEqual(self.contract('next')['phase'],'ready')
            self.assertTrue(self.install()['resumed'])
        wrong_wrapper = setup.launcher_text(self.home.with_name('wrongxx'))
        self.launcher.write_text(wrong_wrapper)
        conflict = self.contract('next')
        self.assertEqual((conflict['phase'],conflict['next_action']['step_id']),('blocked','review_launcher'))
        self.assertTrue(conflict['target']['launcher_conflict'])
        self.assertEqual(self.launcher.read_text(),wrong_wrapper)
        self.launcher.unlink()
        missing = self.contract('next')
        self.assertEqual((missing['phase'],missing['next_action']['step_id']),('blocked','review_launcher'))
        self.assertFalse(missing['target']['launcher_conflict'])
        self.assertFalse(self.launcher.exists())

    def test_personal_setup_stays_blocked_without_confirmed_organization_exclusivity(self):
        self.install()
        (self.home/'openai-key.env').write_text('OPENAI_API_KEY=fake-unit-test-key\n')
        with contextlib.redirect_stdout(io.StringIO()):
            configure(self.home,['--organization','org-FAKE1','--project','proj_FAKE1',
                                 '--baseline-a','5','--baseline-b','8','--allow-api-charges'])
        atomic_json(self.home/'readiness.json',dict.fromkeys(READINESS,True))
        result = self.contract('next')
        self.assertEqual(result['phase'],'blocked')
        self.assertEqual(result['next_action']['step_id'],'review_organization_traffic')
        self.assertIsNone(result['next_action']['command'])
        self.assertEqual([blocker['code'] for blocker in result['blockers']],['organization_usage_unknown'])
        self.assertIn('configure_account',result['progress']['completed_ids'])

    def test_reads_never_open_key_or_modify_tree_and_ignore_linked_metadata(self):
        self.install()
        sentinel = 'PRIVATE_KEY_FILE_SENTINEL'
        key = self.home/'openai-key.env'
        key.write_text(sentinel)

        def snapshot():
            return {str(path.relative_to(self.base)):(path.lstat().st_mode,path.lstat().st_size,path.lstat().st_mtime_ns)
                    for path in [self.base,*self.base.rglob('*')]}

        def guard_open(open_file):
            def checked(path,*args,**kwargs):
                if not isinstance(path,int): self.assertNotEqual(Path(path).name,key.name)
                return open_file(path,*args,**kwargs)
            return checked

        before = snapshot()
        with (patch('os.open',side_effect=guard_open(os.open)),
              patch('io.open',side_effect=guard_open(io.open)),
              patch('builtins.open',side_effect=guard_open(open))):
            for command in ('inspect','plan','next'):
                for flags in (('--json','--mode','personal'),('--mode','personal')):
                    rc, out, err = self.cli(command,*flags)
                    self.assertEqual((rc,err),(0,''))
                    self.assertNotIn(sentinel,out)
        self.assertEqual(snapshot(),before)
        config = self.home/'verification.json'
        config.unlink()
        config.symlink_to(key)
        linked = self.contract('inspect')
        self.assertFalse(linked['target']['config_present'])
        self.assertEqual(linked['phase'],'blocked')
        self.assertNotIn(sentinel,json.dumps(linked))

    def test_installer_json_has_no_bootstrap_progress_on_stdout(self):
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive,mode='w:gz') as tar:
            binary = tarfile.TarInfo('Sbx.app/Contents/MacOS/sbx')
            source = b'pinned fake binary for setup contract test'
            binary.size = len(source)
            tar.addfile(binary,io.BytesIO(source))
        raw = archive.getvalue()
        with (patch.object(setup,'default_sbx',return_value=None),
              patch.object(setup,'SBX_SHA256',hashlib.sha256(raw).hexdigest()),
              patch.object(setup.urllib.request,'urlopen',return_value=io.BytesIO(raw)),
              patch.object(setup.subprocess,'run') as run):
            rc, out, err = self.cli('install','--json','--bootstrap-sbx','--workspace',str(self.project))
        self.assertEqual(rc,0)
        self.assertTrue(json.loads(out)['installed'])
        self.assertIn('checking SHA-256',err)
        self.assertEqual(run.call_args.args[0][:2],['/usr/bin/codesign','--verify'])

    def test_non_executable_default_runtime_does_not_prevent_private_bootstrap(self):
        self.sbx.chmod(0o600)
        relative = Path('bin/sbx')

        def bootstrap(stage):
            runtime = stage/relative
            runtime.write_bytes(self.sbx.read_bytes())
            runtime.chmod(0o700)
            return relative

        inventory = self.contract('inspect')
        self.assertFalse(inventory['sandbox_cli_found'])
        choice = next(choice for choice in inventory['owner_choices'] if choice['id']=='sandbox_runtime')
        self.assertIn('bootstrap',[option['id'] for option in choice['options']])
        with patch.object(setup,'bootstrap_sbx',side_effect=bootstrap) as run_bootstrap:
            result = setup.install(self.home,self.project,bootstrap=True,launcher=self.launcher)
        run_bootstrap.assert_called_once()
        self.assertTrue(result['installed'])
        self.assertEqual(json.loads((self.home/'settings.json').read_text())['sbx_path'],str(self.home/relative))

    def test_private_bootstrap_install_replays_with_the_same_unusable_runtime(self):
        relative = Path('vendor/Sbx.app/Contents/MacOS/sbx')
        self.sbx.chmod(0o600)
        explicit = self.base/'missing-sbx'

        def bootstrap(stage):
            runtime = stage/relative
            runtime.parent.mkdir(parents=True)
            runtime.write_bytes(self.sbx.read_bytes())
            runtime.chmod(0o700)
            return relative

        for runtime in (explicit,None):
            with self.subTest(runtime=runtime):
                suffix = 'explicit' if runtime else 'default'
                home, launcher = self.base/('private-'+suffix), self.base/('launcher-'+suffix)
                with patch.object(setup,'bootstrap_sbx',side_effect=bootstrap) as run_bootstrap:
                    args = (home,self.project,runtime)
                    options = {'bootstrap':True,'launcher':launcher}
                    self.assertFalse(setup.install(*args,**options)['resumed'])
                    self.assertTrue(setup.install(*args,**options)['resumed'])
                    run_bootstrap.assert_called_once()
                    if runtime:
                        with self.assertRaisesRegex(ValueError,'runtime binding differs'):
                            setup.install(*args,launcher=launcher)
                    (home/relative).write_bytes(b'changed runtime')
                    with self.assertRaisesRegex(ValueError,'integrity failed'):
                        setup.install(*args,**options)

    def test_recover_json_omits_human_hint(self):
        receipt = {'recovered':True,'private_state_preserved':True}
        with patch('releases.recover',return_value=receipt) as recover:
            rc, out, err = self.cli('recover','--json')
        self.assertEqual((rc,err),(0,''))
        self.assertEqual(json.loads(out),receipt)
        recover.assert_called_once_with(self.home,finish=False)

    def test_mutation_json_errors_and_parser_exit_codes(self):
        rc, out, err = self.cli('install','--json')
        self.assertEqual((rc,err),(1,''))
        failure = json.loads(out)
        self.assertEqual(failure['status'],'error')
        self.assertIn('--workspace',failure['message'])
        with patch('releases.recover',side_effect=OSError):
            rc, out, err = self.cli('recover','--json')
        self.assertEqual((rc,err),(1,''))
        self.assertEqual(json.loads(out)['status'],'error')
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            setup.main(['plan','--mode','invalid'])
        self.assertEqual(stopped.exception.code,2)
