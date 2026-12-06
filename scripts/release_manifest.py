#!/usr/bin/env python3
"""Describe release source and verification coverage without running tests or accessing providers."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_DIRS = {'evals': 'evals', 'benchmarks': 'bench', 'demo': 'demo'}
SOURCE_DIRS = ('app', 'scripts', 'kit', *EVIDENCE_DIRS.values())
CODE_ROOT_FILES = (Path('setup.py'), Path('pyproject.toml'))
sys.path[:0] = [str(ROOT/'app'), str(ROOT/'tests'), str(ROOT)]

import policy
import releases


def canonical(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'))+'\n').encode('ascii')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_paths():
    if (ROOT/'.git').exists():
        raw = subprocess.check_output(['git', 'ls-files', '-z', '--', *SOURCE_DIRS, *CODE_ROOT_FILES], cwd=ROOT)
        return sorted({Path(name) for name in raw.decode().split('\0') if name})
    return sorted(set(CODE_ROOT_FILES) | {
        path.relative_to(ROOT)
        for directory in SOURCE_DIRS
        for path in (ROOT/directory).rglob('*')
        if not path.is_dir() and '__pycache__' not in path.parts and path.name != '.DS_Store'
    })


def installer_pins():
    names = {'VERSION', 'SBX_VERSION', 'SBX_SHA256', 'SBX_URL', 'CODEX_VERSION', 'PLAYWRIGHT_VERSION'}
    tree = ast.parse((ROOT/'setup.py').read_bytes())
    return {target.id: ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
            for target in node.targets if isinstance(target, ast.Name) and target.id in names}


def tool_pins(pins):
    dockerfile = (ROOT/'kit/codex-api.dockerfile').read_text()
    images = dict(re.findall(r'^FROM ([^@\s]+)@(sha256:[0-9a-f]{64})(?:\s|$)', dockerfile, re.MULTILINE))
    codex_release = re.search(r'\brelease=(https://[^\s;]+/rust-v([0-9.]+));', dockerfile)
    codex_asset = re.search(r'\basset=([^\s;]+);', dockerfile)
    codex_checksums = re.search(r'curl -fsSLO "\$release/([^"/]+)"', dockerfile)
    playwright = re.search(r'@playwright/cli@([0-9.]+)\b', dockerfile)
    if (not images or not codex_release or not codex_asset or not codex_checksums or not playwright
            or codex_release[2] != pins['CODEX_VERSION'] or playwright[1] != pins['PLAYWRIGHT_VERSION']):
        raise ValueError('Could not match the guest Dockerfile pins with the installer')
    return {
        'docker_sandboxes': {'version': pins['SBX_VERSION'], 'url': pins['SBX_URL'], 'sha256': pins['SBX_SHA256']},
        'codex_cli': {'version': pins['CODEX_VERSION'], 'asset': codex_asset[1],
                      'checksum_source': codex_release[1]+'/'+codex_checksums[1]},
        'playwright_cli': {'version': pins['PLAYWRIGHT_VERSION'], 'sha256': None},
        'container_images': images,
    }


def manifest():
    paths = source_paths()
    pins = installer_pins()
    code = {path.as_posix(): digest((ROOT/path).read_bytes()) for path in paths
            if path in CODE_ROOT_FILES or path.parts[0] in {'app', 'scripts'}}
    kit = {path.as_posix(): digest((ROOT/path).read_bytes()) for path in paths if path.parts[0] == 'kit'}
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT/'tests'))
    if loader.errors:
        raise ValueError('Could not discover portable tests:\n'+'\n'.join(loader.errors))
    evidence = {'tests': {'command': 'python3 scripts/check.py', 'discovered': suite.countTestCases(), 'status': 'not_run'}}
    for name, directory in EVIDENCE_DIRS.items():
        sources = [path.as_posix() for path in paths if path.parts[0] == directory]
        evidence[name] = {'status': 'not_run', 'sources': sources,
                          'sha256': {path: digest((ROOT/path).read_bytes()) for path in sources}
                          } if sources else {'status': 'none'}
    return {
        'manifest_schema_version': 1,
        'version': pins['VERSION'],
        'code': {'sha256': digest(canonical(code)), 'files': code},
        'kit': kit,
        'tools': tool_pins(pins),
        'policy_schema_version': policy.empty()['version'],
        'evidence': evidence,
        'rollback': {
            'layout_version': releases.LAYOUT_VERSION,
            'updater_abi': releases.UPDATER_ABI,
            'requires': 'Retained reviewed source, unchanged runtime pins, and compatibility with current controls and state.',
            'preserves': ['credentials', 'current guest kit', 'policy', 'usage ledger'],
            'limits': 'Host code only; not a ledger downgrade or a way to bypass reviewed policy, request, or tool controls.',
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--output', type=Path, help='write to a file instead of stdout')
    mode.add_argument('--check', type=Path, help='fail if a manifest differs from current source')
    args = parser.parse_args()
    try:
        data = canonical(manifest())
        if args.check is not None:
            if args.check.read_bytes() != data:
                parser.exit(1, f'Release manifest differs: {args.check}\n')
            print('Release manifest reproducible.')
        elif args.output is not None:
            args.output.write_bytes(data)
        else:
            sys.stdout.buffer.write(data)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Could not generate release manifest: {error}\n')


if __name__ == '__main__':
    main()
