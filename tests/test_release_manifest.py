import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

from releases import _metadata

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(sys.flags.isolated and not (ROOT/'scripts/check_public.py').exists(),
                 'Reviewed upgrade snapshots contain only the runtime and portable regression sources')
class ReleaseManifestTests(unittest.TestCase):
    @unittest.skipUnless((ROOT/'README.md').exists(), 'Source exports need not include README')
    def test_readme_pins_match_release_sources(self):
        project = tomllib.loads((ROOT/'pyproject.toml').read_text())
        for tool, version in {'Docker Sandboxes': _metadata(ROOT)['SBX_VERSION'],
                              'Python': project['project']['requires-python'].removeprefix('>=')}.items():
            documented = re.findall(rf'\b{tool} (\d+\.\d+\.\d+)\b', (ROOT/'README.md').read_text())
            self.assertEqual(set(documented), {version}, tool)

    def test_version_metadata_and_changelog(self):
        project = tomllib.loads((ROOT/'pyproject.toml').read_text())
        self.assertIn('version', project['project']['dynamic'])
        version_source = project['tool']['hatch']['version']
        source = (ROOT/version_source['path']).read_text()
        package_version = re.search(version_source['pattern'], source, re.MULTILINE)['version']
        runtime_version = _metadata(ROOT)['VERSION']
        self.assertEqual(package_version, runtime_version)
        documented_version = re.search(r'^## (\d+\.\d+\.\d+)\s*$', (ROOT/'CHANGELOG.md').read_text(), re.MULTILINE)[1]
        self.assertEqual(documented_version, runtime_version, 'Add the latest release to CHANGELOG.md')

    def test_cli_reproduces_manifest_in_export_and_detects_kit_changes(self):
        def run(root, *args):
            return subprocess.run([sys.executable, '-I', str(root/'scripts/release_manifest.py'), *map(str, args)],
                                  cwd=root, capture_output=True, check=False)

        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp)/'export'
            export.mkdir()
            for directory in ('app', 'scripts', 'kit', 'tests', 'evals', 'bench', 'demo'):
                shutil.copytree(ROOT/directory, export/directory, ignore=shutil.ignore_patterns('__pycache__'))
            for filename in ('setup.py', 'pyproject.toml'):
                shutil.copyfile(ROOT/filename, export/filename)
            output = Path(tmp)/'manifest.json'
            written = run(ROOT, '--output', output)
            self.assertEqual(written.returncode, 0, written.stderr.decode())
            original = output.read_bytes()
            exported = run(export)
            self.assertEqual(exported.returncode, 0, exported.stderr.decode())
            self.assertEqual(exported.stdout, original)
            checked = run(export, '--check', output)
            self.assertEqual(checked.returncode, 0, checked.stderr.decode())
            before = json.loads(original)
            self.assertEqual(before['version'], _metadata(ROOT)['VERSION'])
            self.assertEqual(before['evidence']['tests']['status'], 'not_run')
            self.assertGreater(before['evidence']['tests']['discovered'], 0)
            for name, path in [('evals', 'evals/cases.json'),
                               ('benchmarks', 'bench/baseline-ubuntu-x86_64-xeon.json'),
                               ('benchmarks', 'bench/baseline-integration-ubuntu-x86_64.json'),
                               ('demo', 'demo/demo.svg')]:
                self.assertEqual(before['evidence'][name]['status'], 'not_run')
                self.assertIn(path, before['evidence'][name]['sources'])

            relative = 'kit/entrypoint.sh'
            guest = export/relative
            guest_original = guest.read_bytes()
            changed = guest_original+b'\n'
            guest.write_bytes(changed)
            updated = run(export)
            self.assertEqual(updated.returncode, 0, updated.stderr.decode())
            after = json.loads(updated.stdout)
            self.assertEqual(after['kit'][relative], hashlib.sha256(changed).hexdigest())
            self.assertNotEqual(after['kit'][relative], before['kit'][relative])
            self.assertEqual(after['code']['sha256'], before['code']['sha256'])
            stale = run(export, '--check', output)
            self.assertEqual(stale.returncode, 1)
            self.assertIn(b'Release manifest differs', stale.stderr)

            guest.write_bytes(guest_original)
            cases = export/'evals/cases.json'
            original_cases = cases.read_bytes()
            case_data = json.loads(original_cases)
            case_data[0]['id'] += '-changed'
            cases.write_text(json.dumps(case_data))
            stale = run(export, '--check', output)
            self.assertEqual(stale.returncode, 1)
            self.assertIn(b'Release manifest differs', stale.stderr)
            cases.write_bytes(original_cases)

            metadata = export/'pyproject.toml'
            metadata.write_bytes(metadata.read_bytes()+b'\n')
            stale = run(export, '--check', output)
            self.assertEqual(stale.returncode, 1)
            self.assertIn(b'Release manifest differs', stale.stderr)
