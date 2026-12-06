"""Local onboarding commands. No credential values appear in arguments or output."""
import argparse
from contextlib import closing
from dataclasses import asdict, dataclass, replace
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import stat
import sys

from diagnostics import explain_code
from guard import Denied, Ledger, atomic_json
from policy import legacy, limits, digest, validate, from_receipt, PolicyError
from configuration import candidate, baselines, refresh_guest

SETUP_CONTRACT_VERSION = '1.0'
SETUP_MODES = ('personal','team_coordinator','team_member')
PROJECT = 'SETUP.md#2-choose-the-project-and-installation'
MODE = 'SETUP.md#3-choose-mode-and-the-account-specific-policy'
BILLING = 'SETUP.md#4-choose-billing-and-accounting-assumptions'
PREPARE = 'SETUP.md#5-prepare-and-verify-the-sandbox'
TEAM = 'docs/SHARED.md'
POLICY = 'docs/CONFIGURATION.md#first-setup'
KEY = 'SETUP.md#personal-mode-credentials-only-now'
READINESS = ('docker_authenticated','image_built','filesystem_tested','network_tested','host_integrations_absent','codex_protocol_tested')
MAX_SETUP_MEMBERS = 256
BLANK_PROJECT_KEY_SIZE = len(b'# Fill locally. Never share the OpenAI key with a member.\nOPENAI_API_KEY=\n')


@dataclass(frozen=True)
class ChoiceOption:
    id: str
    label: str
    recommended: bool
    consequence: str


@dataclass(frozen=True)
class OwnerChoice:
    id: str
    prompt: str
    required: bool
    resolved: bool
    current_value: str | None
    options: tuple[ChoiceOption, ...]
    docs_anchor: str


@dataclass(frozen=True)
class SetupStep:
    id: str
    title: str
    status: str
    owner_action: bool
    summary: str
    command: str | None
    required_choices: tuple[str, ...]
    blocking_reasons: tuple[str, ...]
    docs_anchor: str


def _kind(path):
    try: info = path.lstat()
    except FileNotFoundError: return 'missing'
    except OSError: return 'unsafe'
    if stat.S_ISDIR(info.st_mode): return 'directory'
    if stat.S_ISREG(info.st_mode) and info.st_nlink==1: return 'file'
    return 'unsafe'


def _setup_metadata(home_fd, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=home_fd)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>1_048_576: return None
            raw = source.read(1_048_577)
        data = json.loads(raw) if len(raw)<=1_048_576 else None
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, RecursionError): return None


def _setup_json(record):
    if isinstance(record, (tuple,list)): return [_setup_json(item) for item in record]
    if isinstance(record, dict): return {key:_setup_json(value) for key,value in record.items()}
    return record


def launcher_text(root, *, interpreter=None, commands='policy|team|extensions|protect|upgrade|', resolve_app=True):
    app = repr(str(root/'app'))
    code = ('import sys;from pathlib import Path;sys.path.insert(0,str(Path('+app+').resolve(strict=True)));'
            if resolve_app else 'import sys;sys.path.insert(0,'+app+');')
    code += 'from controller import main;sys.exit(main())'
    prefix='exec '+shlex.quote(interpreter or str(Path(sys.executable).resolve()))+' -I -c '+shlex.quote(code)
    return ('#!/bin/sh\n# codex-api-harness launcher; subscription Codex is never invoked.\n'
            'case "${1-}" in\n'
            "  '') set -- start ;;\n"
            '  start|status|usage|doctor|explain|reconcile|stop|pause|login|prepare|reset|retire|configure|credentials|billing|'+commands+'help) ;;\n'
            '  -h|--help) set -- help ;;\n'
            '  *) set -- start "$@" ;;\n'
            'esac\n'+prefix+' "$@"\n')


def launcher_matches(home, launcher):
    if launcher.name in {'openai-key.env','openai-key.next.env','search-keys.env','gateway.token'}: return False
    try:
        limit = 16 * 1024
        def candidate(info):
            return (stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_mode&0o100
                    and 0<info.st_size<=limit)
        if not candidate(launcher.lstat()): return False
        fd = os.open(launcher,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as source:
            if not candidate(os.fstat(fd)): return False
            wrapper = source.read(limit+1)
        if len(wrapper)>limit: return False
        _, boundary, invocation = wrapper.decode().partition('\nesac\n')
        if not boundary: return False
        invocation = shlex.split(invocation)
        if len(invocation)!=6 or invocation[0]!='exec': return False
        interpreter = invocation[1]
        if not Path(interpreter).is_absolute() or not Path(interpreter).is_file() or not os.access(interpreter,os.X_OK):
            return False
        root = home.resolve()
        return any(wrapper==launcher_text(root,interpreter=interpreter,**form).encode() for form in (
            {}, {'commands':'team|extensions|protect|upgrade|'}, {'commands':'','resolve_app':False}))
    except (OSError,RuntimeError,ValueError): return False


def _private_setup_directory(path):
    info = path.lstat()
    return stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and not info.st_mode&0o077


def _coordinator_member_rows(team):
    state = team/'state'
    if not _private_setup_directory(team) or not _private_setup_directory(state): return []
    fd = os.open(state/'process.lock',os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd,fcntl.LOCK_SH | fcntl.LOCK_NB)
        db_path = state/'usage.sqlite3'
        if _kind(db_path)!='file' or any(_kind(state/('usage.sqlite3'+ext))!='missing' for ext in ('-wal','-journal')):
            return []
        with closing(sqlite3.connect(db_path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            return db.execute('SELECT team_members.id, team_projects.id FROM team_members '
                              'LEFT JOIN team_projects ON team_projects.id=team_members.project '
                              'WHERE active=1 AND EXISTS (SELECT 1 FROM team_config) '
                              'LIMIT ?', (MAX_SETUP_MEMBERS+1,)).fetchall()
    finally: os.close(fd)


def _coordinator_setup(team):
    billing_policies = set()
    credentials_placed = True
    try:
        members = _coordinator_member_rows(team)
        if not 0<len(members)<=MAX_SETUP_MEMBERS: return False,None
        if not all(_private_setup_directory(team/name) for name in ('members','projects')): return False,None
        for member,project in members:
            if not isinstance(member,str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}',member): return False,None
            if not isinstance(project,str) or not re.fullmatch(r'proj_[A-Za-z0-9_-]{4,100}',project): return False,None
            member_dir = team/'members'/member
            project_dir = team/'projects'/project
            if not _private_setup_directory(member_dir) or not _private_setup_directory(project_dir): return False,None
            fd = os.open(member_dir,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try: receipt = _setup_metadata(fd,'verification.json')
            finally: os.close(fd)
            profile = receipt.get('openai') if receipt else None
            if not isinstance(profile,dict) or profile.get('enabled') is not True or profile.get('quota_guard') is not True or profile.get('project_id')!=project:
                return False,None
            billing = profile.get('billing_policy')
            if billing not in ('free_only','metered'): return False,None
            billing_policies.add(billing)
            try: info = (project_dir/'openai-key.env').lstat()
            except FileNotFoundError: credentials_placed = False
            else:
                credentials_placed &= (stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid()
                                       and not info.st_mode&0o077 and info.st_size not in (0,BLANK_PROJECT_KEY_SIZE)
                                       and info.st_size>len(b'OPENAI_API_KEY=\n'))
    except (OSError,sqlite3.Error): return False,None
    return credentials_placed,next(iter(billing_policies)) if len(billing_policies)==1 else 'per_member'


def evaluate_setup_contract(home, launcher, *, command, mode=None, host_context=None, workspace=None):
    home, launcher = (Path(path).expanduser().absolute() for path in (home,launcher))
    host = host_context or {}
    home_kind = _kind(home)
    manifest = config = readiness = settings = None
    if home_kind=='directory':
        try: fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError: home_kind = 'unsafe'
        else:
            try:
                manifest = _setup_metadata(fd,'installation.json')
                if manifest:
                    config = _setup_metadata(fd,'verification.json')
                    readiness = _setup_metadata(fd,'readiness.json')
                    if workspace is not None:
                        settings = _setup_metadata(fd,'settings.json')
            finally: os.close(fd)
    installed = bool(manifest and manifest.get('version')==1 and isinstance(manifest.get('files'),dict))
    workspace_mismatch = False
    if installed and workspace is not None:
        try:
            workspace_mismatch = (settings or {}).get('workspace') != str(Path(workspace).expanduser().resolve())
        except (OSError, RuntimeError, ValueError):
            workspace_mismatch = True
    version = manifest.get('harness_version') if installed else None
    legacy_setup = isinstance(version,str) and re.fullmatch(r'0\.[12]\.\d+',version) is not None
    pending = _kind(home/'upgrade-pending.json') if home_kind=='directory' else 'missing'
    launcher_kind = _kind(launcher)
    collision = launcher_kind!='missing' and (not installed or launcher_kind!='file' or not launcher_matches(home,launcher))
    key_path = home/'openai-key.env'
    key_kind = _kind(key_path) if home_kind=='directory' else 'missing'
    profile = config.get('openai') if config else None
    profile = profile if isinstance(profile,dict) else {}
    personal = profile.get('account_configured') is True
    joined = _kind(home/'team-client.json') if installed else 'missing'
    team = _kind(home/'team') if installed else 'missing'
    profiles = [name for name, flag in zip(SETUP_MODES,(personal,team=='directory',joined=='file')) if flag]
    selected = profiles[0] if len(profiles)==1 else mode or 'unknown'
    billing = profile.get('billing_policy') if personal else None
    if billing not in ('free_only','metered'): billing = None
    policy_present = False
    if 'policy' in profile or personal:
        try:
            if 'policy' in profile: validate(profile['policy'])
            else: from_receipt(profile)
            policy_present = True
        except PolicyError: pass
    policy_pending = installed and _kind(home/'policy-pending.json')!='missing'
    render_pending = _kind(home/'policy-render-pending.json') if installed else 'missing'
    prepared = bool(readiness and all(readiness.get(flag) is True for flag in READINESS))
    target = {'home':str(home), 'launcher':str(launcher), 'installed':installed,
              'upgrade_pending':pending!='missing', 'config_present':config is not None,
              'credentials_file_path':str(key_path) if selected not in {'team_member','team_coordinator'} else None,
              'credentials_status':('not_required' if selected=='team_member' else 'per_project' if selected=='team_coordinator' else
                                    'present_unverified' if key_kind=='file' else 'missing' if key_kind=='missing' else 'unsafe'),
              'launcher_conflict':collision}
    steps, choices = [], {}
    cli = str(home/'bin/codex-api')

    def choice(identity, prompt, docs, options, current=None):
        choices[identity] = OwnerChoice(identity,prompt,True,current is not None,current,
            tuple(ChoiceOption(key,label,i==0,consequence) for i,(key,label,consequence) in enumerate(options)),docs)
        return identity

    def step(identity, title, summary, docs, *, done=False, args=None, required=(), reason=None, skipped=False):
        status = 'completed' if done else 'skipped' if skipped else 'blocked' if reason else 'pending'
        steps.append(SetupStep(identity,title,status,any(not choices[key].resolved for key in required),summary,
            shlex.join(args) if args else None,required,(reason,) if reason else (),docs))

    def sandbox_choice(current=None):
        return choice('sandbox_preparation',
            'May setup build and verify the dedicated sandbox with the current host policy?',PREPARE,(
                ('prepare','Prepare with existing host policy','Build pinned tools, mount the bound workspace and run local checks; no provider request or shared host policy change.'),
                ('defer','Pause for host policy review','Require separate owner consent before changing shared Docker settings.')),
            current)

    if workspace_mismatch:
        step('review_workspace','Review the workspace binding',
             'The requested workspace does not match a readable saved binding. Use the original project or review a separate installation; nothing was changed.',
             PROJECT,reason='local_policy_rejected')
    elif pending!='missing':
        step('recover_upgrade','Recover interrupted upgrade',
             'Use the reviewed recovery path; do not reinstall, delete the journal, or reset usage.',
             'docs/UPDATES.md#interrupted-activation',reason='upgrade_pending',
             args=('python3','setup.py','recover','--home',str(home)) if pending=='file' and installed else None)
    elif home_kind!='missing' and not installed:
        step('review_installation','Review installation directory','This path has no readable owned installation manifest. Choose an unused private path; preserve existing files.',PROJECT,reason='gateway_state_unavailable')
    elif installed and (profile.get('quota_guard') is not True or len(profiles)>1 or team not in {'missing','directory'} or joined not in {'missing','file'}):
        step('review_installation','Review private setup state','The installed configuration is unavailable or conflicts with the team state. Preserve it and inspect locally.',MODE,reason='gateway_state_unavailable')
    elif legacy_setup:
        if version.startswith('0.1.') or manifest.get('layout_version')!=2:
            summary = ('Review a state-preserving layout migration before setup. Do not run the upgrade command on this layout. '
                       'Preserve the existing installation and usage ledger.')
            docs = PROJECT
        else:
            summary = 'Review and apply a state-preserving upgrade before setup. Do not overwrite this installation or reset usage.'
            docs = 'docs/UPDATES.md#update'
        step('review_legacy_upgrade','Review an upgrade for the legacy installation',summary,
             docs,reason='upgrade_review_required')
    elif policy_pending:
        step('recover_policy','Recover interrupted policy change','Preserve the draft and journal. Complete the original reviewed policy operation before continuing.',POLICY,reason='policy_change_pending')
    elif render_pending!='missing':
        if render_pending=='file':
            step('recover_policy_render','Finish rendering the saved policy',
                 'With the environment stopped, run prepare only after the owner approves sandbox preparation. Preserve the journal and account binding; do not configure again.',
                 PREPARE,required=(sandbox_choice(),),args=(cli,'prepare'))
        else:
            step('recover_policy_render','Review the interrupted policy rendering',
                 'The rendering journal is unsafe. Preserve it and inspect locally; do not configure again.',
                 PREPARE,reason='gateway_state_unavailable')
    elif personal and (not policy_present or billing is None):
        step('review_account','Review the saved account and policy','The existing account binding lacks valid policy or billing metadata. Preserve it; do not configure again or reset usage.',BILLING,reason='gateway_state_unavailable')
    elif profiles and mode and selected!=mode:
        step('review_mode','Review existing setup mode','The requested mode conflicts with this installation. Use its existing mode or choose a separate installation.',MODE,reason='local_policy_rejected')
    elif host.get('supported') is False:
        step('check_host','Use a supported host','Run setup on macOS Apple Silicon with Python 3.11.8 or newer. Nothing was installed.', 'SETUP.md#1-inspect-before-asking',reason='local_policy_rejected')
    elif installed and (collision or launcher_kind=='missing'):
        step('review_launcher','Review the installation launcher',
             'The selected launcher is missing or does not match this installation. Select the original launcher or review recovery locally; do not overwrite an existing command.',
             PROJECT,reason='integrity_failed')
    elif collision:
        step('choose_launcher','Choose a different launcher','The selected launcher is occupied or unsafe. Leave it unchanged and select an unused path with --launcher.',PROJECT,reason='local_policy_rejected')

    if not installed:
        mount = choice('project_mount','Which dedicated project may the sandbox mount?',PROJECT,(
            ('new_project','New empty project','Start with an empty directory and leave existing projects untouched.'),
            ('existing_project','Approved existing project','Mount the original project live; edits and deletions affect the real files.')))
        required = (mount,)
        if host and host.get('sandbox_cli_version')!=host.get('sandbox_requirement'):
            found = host.get('sandbox_cli_found')
            options = [('compatible','Select the pinned Docker Sandboxes CLI','Use the required version without replacing another runtime.')]
            if not found: options.append(('bootstrap','Approve private bootstrap','Download the pinned official archive and verify its checksum and signature.'))
            required += (choice('sandbox_runtime','How should setup obtain the required Docker Sandboxes version?',PROJECT,options),)
    else: required = ()
    step('install','Install the private environment',
         'After the owner approves the project and runtime, run setup.py install with the absolute workspace, home, and launcher paths.',
         PROJECT,done=installed,required=required)
    mode_choice = choice('setup_mode','Who will use this installation?',MODE,(
        ('personal','Personal','Use one API account and one project with a private ledger.'),
        ('team_coordinator','Team coordinator','Host the shared ledger; use a separate client to run Codex.'),
        ('team_member','Team member','Join a reviewed coordinator invitation without a local OpenAI key.')),
        selected if selected!='unknown' else None)
    step('choose_mode','Choose setup mode','Use --mode on subsequent setup reads until the binding is recorded by setup.',MODE,
         done=selected!='unknown',required=(mode_choice,))

    if not legacy_setup and selected in {'personal','team_coordinator'}:
        reviewed = policy_present
        review = choice('policy_review','Has the owner reviewed model capabilities, actual daily allowances, prior usage and the selected tier?',POLICY,(
            ('review_actual_policy','Review the actual account','Verify model capabilities and confirm each pool and baseline before applying the exact digest.'),
            ('defer','Leave requests blocked','Keep the proposal unapplied until the owner can verify the account facts.')),
            'review_actual_policy' if reviewed else None)
        draft = home/'policy-draft.json'
        draft_kind = _kind(draft) if installed else 'missing'
        has_draft = draft_kind=='file'
        step('create_policy_draft','Create a private policy proposal',
             'Start with a private proposal. It is not proof of allowance, compatibility, or free eligibility.',
             POLICY,done=reviewed or has_draft,args=(cli,'policy','template') if draft_kind=='missing' else None,
             reason='policy_invalid' if not reviewed and draft_kind not in {'missing','file'} else None)
        check_policy = (cli,'policy','check',str(draft)) if has_draft and not reviewed else None

    def billing_choice(current=None, *, coordinator=False):
        extra = (('per_member','Choose separately by member','Keep each project on its own reviewed billing setting.'),) if coordinator else ()
        return choice('billing_policy','May API requests incur charges?',BILLING,(
            ('free_only','Free-only','Leave requests blocked while complimentary counting or inference is unverified.'),
            ('metered','Explicitly allow API charges','Keep token protection; this is not a dollar spending cap.'))+extra,current)

    def credentials_choice(docs, current=None):
        return choice('credentials_placement','Can the owner fill the private project key file locally?',docs,(
            ('fill_locally','Fill the private file','Keep the restricted project key out of chat, mounted files and command arguments.'),
            ('defer','Leave credentials unconfigured','Do not enable requests until the owner saves the key locally.')),current)

    if not legacy_setup and selected=='personal':
        credentials_saved = personal and key_kind=='file'
        credential = credentials_choice(KEY,'fill_locally' if credentials_saved else None)
        billing_id = billing_choice(billing)
        callers = choice('organization_callers','Are all other callers for this organization stopped?',BILLING,(
            ('exclusive','Confirm exclusive traffic','Account for all prior organization usage before enabling daily quota assumptions.'),
            ('defer','Leave requests blocked','Do not claim exclusivity if other callers are running or unknown.')),
            ('exclusive' if profile.get('org_exclusive') is True else 'defer') if personal else None)
        step('configure_account','Review policy and bind the account',
             'Check the reviewed policy digest, have the owner fill the private key file locally, and configure with the actual account IDs and a confirmed baseline per pool.',
             BILLING,done=personal and billing is not None and reviewed,required=(review,credential,billing_id,callers),args=check_policy)
        if personal and not credentials_saved:
            step('place_credentials','Restore the private API key',
                 'Have the owner restore the restricted key for the same project locally. Do not rebind the account or reset usage.',
                 KEY,required=(credential,),args=(cli,'credentials'))
        if personal and profile.get('org_exclusive') is not True:
            step('review_organization_traffic','Review organization traffic',
                 'Requests remain blocked because other organization calls are not accounted for. Review the actual traffic and shared quota with the owner; do not reconfigure the account or reset usage.',
                 BILLING,required=(callers,),reason='organization_usage_unknown')
    elif not legacy_setup and selected=='team_member':
        invitation = choice('invitation_review','Has the member reviewed the private invitation and its policy?',TEAM,(
            ('review_invitation','Review the coordinator invitation','Inspect the policy and use its reviewed digest; no local OpenAI key or personal billing choice is needed.'),
            ('defer','Wait for a verified invitation','Do not join or create a separate personal ledger.')),
            'review_invitation' if joined=='file' else None)
        step('join_team','Join the reviewed coordinator','Inspect the private invitation with team join --inspect, then join with the exact reviewed policy digest.',
             TEAM,done=joined=='file',required=(invitation,))
    elif not legacy_setup and selected=='team_coordinator':
        credentials_placed, member_billing = _coordinator_setup(home/'team') if team=='directory' else (False,None)
        traffic = choice('coordinator_traffic','Will every caller sharing these allowance pools use this coordinator?',TEAM,(
            ('coordinate_all','Coordinate all callers','Use one ledger and include all earlier organization usage in each baseline.'),
            ('defer','Leave the coordinator uninitialized','Do not assume separate projects have separate quotas.')),
            'coordinate_all' if team=='directory' else None)
        step('initialize_coordinator','Initialize the coordinator',
             'Check and apply the reviewed policy, then use team init with actual organization baselines and confirmed coordination.',
             TEAM,done=team=='directory',required=(review,traffic),args=check_policy)
        credential = choice('credentials_placement','Can each project owner fill the private key file locally on the coordinator?',TEAM,(
            ('fill_locally','Fill the per-project private file','Use the path returned by team member add; never send the key to members or chat.'),
            ('defer','Leave the project unconfigured','Do not enable the project until its owner supplies a restricted key locally.')),
            'fill_locally' if credentials_placed else None)
        step('configure_members','Review coordinator members',
             'Review saved member allocations and billing while the coordinator is stopped. Each owner fills the project key path returned by team member add, locally on the coordinator.',
             TEAM,done=credentials_placed and member_billing is not None,
             required=(credential,billing_choice(member_billing,coordinator=True)),args=(cli,'team','status'))

    if not legacy_setup and selected in SETUP_MODES:
        sandbox = () if selected=='team_coordinator' else (
            'sandbox_preparation' if 'sandbox_preparation' in choices else sandbox_choice('prepare' if prepared else None),)
        step('prepare_sandbox','Prepare and verify the sandbox',
             'Run local isolation and protocol acceptance. If Docker host settings conflict, review them before any shared change.',
             PREPARE,done=prepared and bool(sandbox),required=sandbox,skipped=not sandbox,args=(cli,'prepare') if sandbox else None)

    if workspace_mismatch:
        steps, choices = steps[:1], {}
    index = next((i for i,item in enumerate(steps) if item.status in {'blocked','pending'}),None)
    action = None
    if index is not None:
        item = steps[index]
        if item.status=='pending': steps[index] = replace(item,status='current')
        action = {'step_id':item.id, **{key:value for key,value in asdict(item).items() if key not in {'id','status'}}}
    completed = [item.id for item in steps if item.status=='completed']
    pending_ids = [item.id for item in steps if item.status not in {'completed','skipped'}]
    total = len(completed)+len(pending_ids)
    blockers = []
    for code in dict.fromkeys(code for item in steps for code in item.blocking_reasons):
        guide = explain_code(code)
        blockers.append({key:guide[key] for key in ('code','meaning','next_step','docs_anchor')})
    payload = {'schema_version':SETUP_CONTRACT_VERSION, 'command':command, 'mode':selected,
               'phase':'blocked' if blockers else action['step_id'] if action else 'ready',
               'resumable':installed and not workspace_mismatch, 'progress':{'completed_steps':len(completed),'total_steps':total,
                   'completed_ids':completed,'pending_ids':pending_ids,'percent':len(completed)*100//total},
               'next_action':action, 'owner_choices':[asdict(value) for key,value in choices.items()
                   if command!='next' or action and key in action['required_choices'] and not value.resolved],
               'target':target, 'blockers':blockers}
    if command!='next': payload['steps'] = [asdict(item) for item in steps]
    return _setup_json(payload)


def _choice_lines(choices, required):
    for choice in choices:
        if choice['id'] not in required or choice['resolved']: continue
        yield '  Owner: '+choice['prompt']
        for option in choice['options']:
            yield '    '+option['label']+(' [recommended]' if option['recommended'] else '')+': '+option['consequence']


def format_setup_next(payload):
    progress = payload['progress']
    lines = [f"Setup {payload['phase']} ({payload['mode']}): {progress['completed_steps']}/{progress['total_steps']} steps complete."]
    action = payload['next_action']
    if action is None and payload['mode']=='team_coordinator':
        lines.append('Ready for coordinator handover. Review team status and use a separate joined client; key validity and free eligibility were not verified.')
    elif action is None:
        lines.append('Ready for local handover. Run codex-api doctor and usage; no provider access or free eligibility was verified.')
    else:
        lines.extend(('Next: '+action['title'], '  '+action['summary']))
        lines.extend(_choice_lines(payload['owner_choices'],action['required_choices']))
        if action['command']: lines.append('  Command: '+action['command'])
        lines.append('  Docs: '+action['docs_anchor'])
    return '\n'.join(lines)


def format_setup_plan(payload):
    markers = {'completed':'[done]', 'current':'[next]', 'pending':'[ ]', 'blocked':'[blocked]', 'skipped':'[skip]'}
    lines = [format_setup_next(payload), '', 'Plan:']
    action = payload['next_action']
    for item in payload['steps']:
        lines.append(markers[item['status']]+' '+item['title'])
        if not action or item['id']!=action['step_id']:
            lines.extend(_choice_lines(payload['owner_choices'],item['required_choices']))
    return '\n'.join(lines)


def configure(root, args):
    parser = argparse.ArgumentParser(prog='codex-api configure')
    parser.add_argument('--organization', required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--exclusive-organization', action='store_true')
    parser.add_argument('--baseline-a', type=int)
    parser.add_argument('--baseline-b', type=int)
    parser.add_argument('--policy',type=Path)
    parser.add_argument('--reviewed-policy-digest')
    parser.add_argument('--baseline',action='append',default=[])
    parser.add_argument('--allow-api-charges', action='store_true')
    parsed = parser.parse_args(args)
    if not re.fullmatch(r'org-[A-Za-z0-9_-]{4,100}', parsed.organization) or not re.fullmatch(r'proj_[A-Za-z0-9_-]{4,100}', parsed.project):
        raise Denied('Use the organization and project IDs from your API account settings.')
    if parsed.policy:
        if parsed.baseline_a is not None or parsed.baseline_b is not None:raise Denied('Use named --baseline POOL=TOKENS with a custom policy.')
        p=candidate(parsed.policy,parsed.reviewed_policy_digest)
        prior=baselines(parsed.baseline,p)
    else:
        # Legacy flags explicitly opt in to the previous five-model preset.
        if parsed.baseline_a is None or parsed.baseline_b is None or parsed.baseline:raise Denied('Choose an account-specific --policy and a baseline for each pool. The --baseline-a/--baseline-b pair explicitly selects the legacy-five preset.')
        p=legacy();prior={'A':parsed.baseline_a,'B':parsed.baseline_b}
        if any(type(v) is not int or not 0<=v<=limits(p)[g] for g,v in prior.items()):raise Denied('Prior usage must fit the configured daily limits.')
    ceilings=limits(p)
    from gateway import credentials
    if not credentials(root/'openai-key.env').get('OPENAI_API_KEY'):
        raise Denied('Fill the private OpenAI key file first. Never paste the key into chat.')
    with (root/'session.lock').open('a+b') as lease:
        try: fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise Denied('Exit the API session before configuring billing and account binding.')
        if (root/'gateway-process.json').exists(): raise Denied('Stop the API gateway before configuring the account.')
        verification = json.loads((root/'verification.json').read_text())
        old = verification.get('openai', {})
        ledger = Ledger(root/'state')
        try:
            if ledger.db.execute('SELECT COUNT(*) FROM requests').fetchone()[0]:
                # A new account must never inherit another account's ledger or erase usage.
                raise Denied('This installation already has request history. Account changes require a separate installation; no usage was reset.')
            if old.get('account_configured'):
                raise Denied('Account configuration already exists. No baseline or usage was reset.')
            day = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
            # Resume an interrupted first configuration only when its saved
            # baselines are identical. Existing budgets are never replaced.
            with ledger.transaction():
                for group, baseline in prior.items():
                    row=ledger.db.execute('SELECT ceiling,baseline FROM budgets WHERE scope=? AND period=?',('openai:'+group,day)).fetchone()
                    if row is None:
                        ledger.db.execute('INSERT INTO budgets VALUES (?,?,?,?)',('openai:'+group,day,ceilings[group],baseline))
                    elif row!=(ceilings[group],baseline):
                        raise Denied('An existing initial budget differs. No baseline was overwritten.')
            policy = 'metered' if parsed.allow_api_charges else 'free_only'
            old.update(account_configured=True, enabled=True, verified=False,
                       billing_policy=policy, project_id=parsed.project,
                       organization_id=parsed.organization, quota_guard=True,
                       org_exclusive=parsed.exclusive_organization,
                       policy=p,
                       count_endpoint_free_confirmed=False,
                       local_tool_inference_free_confirmed=False)
            verification['openai'] = old
            atomic_json(root/'verification.json', verification)
        finally: ledger.close()
    refresh_guest(root)
    print('Account configured. Daily reservations and the selected safety margin are enabled.')
    if not parsed.exclusive_organization:
        print('Model requests remain blocked: other organization callers are not accounted for.')
    elif not parsed.allow_api_charges:
        print('Free-only mode: model requests remain blocked because free eligibility is unverified.')
    else:
        print('API charges are allowed. Local token limits are not a dollar cap or a free-eligibility guarantee.')


def credentials_location(root, *, as_json=False):
    path = root/'openai-key.env'
    exists = not path.is_symlink() and path.is_file()
    instructions = 'Fill OPENAI_API_KEY locally. Do not paste it into chat or put it in the workspace.'
    next_step = 'Run codex-api doctor after saving the key locally.' if exists else 'Follow SETUP.md to locate or restore the private key file.'
    if as_json:
        print(json.dumps({'path':str(path),'exists':exists,'instructions':instructions,'next_step':next_step},indent=2))
    else:
        print('OpenAI key file: '+str(path))
        print(instructions)
        print('Only OpenAI is needed for the initial setup. Search providers stay disabled.')
        print('Next: '+next_step)


def billing(root,args):
    parser=argparse.ArgumentParser(prog='codex-api billing')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--allow-api-charges',action='store_true')
    mode.add_argument('--free-only',action='store_true')
    parsed=parser.parse_args(args)
    with (root/'session.lock').open('a+b') as lease:
        try:fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise Denied('Exit the API session before changing billing policy.')
        if (root/'gateway-process.json').exists():raise Denied('Stop the API gateway before changing billing policy.')
        data=json.loads((root/'verification.json').read_text());entry=data['openai']
        if not entry.get('account_configured'):raise Denied('Configure your own account before changing billing policy.')
        entry.update(billing_policy='metered' if parsed.allow_api_charges else 'free_only',verified=False)
        atomic_json(root/'verification.json',data)
    print('Billing policy updated. Account binding, limits, and the usage ledger were preserved.')
    print('API charges are allowed.' if parsed.allow_api_charges else 'Free-only mode: requests remain blocked until free eligibility is verified.')


def command(root, args):
    if not args or args == ['--help']:
        print('codex-api credentials\ncodex-api policy template; codex-api policy check FILE\ncodex-api configure --organization ORG_ID --project PROJECT_ID --policy FILE --reviewed-policy-digest SHA256 --exclusive-organization --baseline POOL=TOKENS [--allow-api-charges]')
        return
    configure(root, args)
