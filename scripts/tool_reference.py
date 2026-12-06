#!/usr/bin/env python3
"""Print the bundled MCP reference without starting the server."""
import importlib.util
from pathlib import Path


def markdown():
    path = Path(__file__).resolve().parents[1] / 'kit/tool-client.py'
    spec = importlib.util.spec_from_file_location('bundled_tool_reference', path)
    guest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guest)
    rows = ['| Tool | Required fields | Providers | Description |',
            '| --- | --- | --- | --- |']
    for name, schema in sorted(guest.SCHEMAS.items()):
        required = ', '.join(f'`{field}`' for field in schema.get('required', ())) or 'None'
        choices = schema['properties'].get('provider', {}).get('enum', ())
        providers = ', '.join(f'`{choice}`' for choice in choices) or 'None'
        rows.append(f'| `{name}` | {required} | {providers} | {guest.DESCRIPTIONS[name]} |')
    return '\n'.join(rows)


if __name__ == '__main__':
    print(markdown())
