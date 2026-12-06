from pathlib import Path
import re
import subprocess
import sys
import unittest

from guard import HARNESS_TOOLS
from policy import legacy
from runtime_controls import defaults

ROOT = Path(__file__).resolve().parents[1]
COMMAND_MENTION = re.compile(r'(?:`|^[ \t]*(?:\$ +)?)!?codex-api(?:-client)?[ \t]+([a-z][a-z0-9-]*)\b', re.MULTILINE)
# The host launcher forwards this native Codex command through "start".
FORWARDED = {'resume'}
MISSING_EXAMPLES = set()


@unittest.skipIf(sys.flags.isolated and not (ROOT/'scripts/check_public.py').exists(),
                 'Reviewed upgrade snapshots do not contain documentation')
class DocsDriftTests(unittest.TestCase):
    def test_setup_contract_links_to_existing_sections(self):
        links = set()
        for path in ('app/onboarding.py', 'docs/SHARED.md'):
            links.update(re.findall(r'SETUP\.md#([a-z0-9-]+)', (ROOT/path).read_text()))
        headings = re.findall(r'^#{1,6} (.+)$', (ROOT/'SETUP.md').read_text(), re.MULTILINE)
        anchors = {re.sub(r'[^a-z0-9 -]', '', heading.lower()).replace(' ', '-') for heading in headings}
        self.assertTrue(links, 'No setup section links found')
        self.assertEqual(links - anchors, set(), 'Setup contract or shared guide links to a missing section')

    def test_generated_tool_reference_lists_gateway_allowlist(self):
        table = subprocess.check_output(
            [sys.executable, '-I', str(ROOT/'scripts/tool_reference.py')], text=True)
        names = re.findall(r'^\| `([a-z_]+)` \|', table, re.MULTILINE)
        self.assertCountEqual(names, HARNESS_TOOLS)
        self.assertIn('| `extract` | `provider`, `url` | `tavily` |', table)

    def test_controls_field_table_matches_the_executable_schema(self):
        source = (ROOT/'docs/REQUEST_CONTROLS.md').read_text()
        table = source.split('## Review controls once\n',1)[1].split('\n## ',1)[0]
        self.assertCountEqual(re.findall(r'^\| `([a-z_]+)` \|', table, re.MULTILINE),
                              defaults(legacy()))

    def test_host_parser_commands_match_documentation(self):
        entry = 'import sys;sys.path.insert(0,sys.argv.pop(1));from controller import main;sys.exit(main())'
        help_text = subprocess.check_output([sys.executable, '-I', '-c', entry, str(ROOT/'app'), '--help'], text=True)
        choices = re.search(r'\{([a-z0-9-]+(?:,[a-z0-9-]+)+)\}', help_text)
        self.assertIsNotNone(choices, 'Could not find host command choices in argparse help')
        commands = set(choices[1].split(','))
        docs = [ROOT/'README.md', ROOT/'SETUP.md', *sorted((ROOT/'docs').glob('*.md'))]
        mentions = {}
        for path in docs:
            for command in COMMAND_MENTION.findall(path.read_text()):
                mentions.setdefault(command, []).append(path.relative_to(ROOT).as_posix())
        unknown = {command: sorted(set(mentions[command])) for command in sorted(mentions.keys()-commands-FORWARDED)}
        self.assertEqual(unknown, {}, 'Documented commands missing from the host parser (with source files)')
        self.assertEqual(commands-mentions.keys()-MISSING_EXAMPLES, set(), 'Host parser commands missing from docs')
