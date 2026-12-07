#!/usr/bin/env python3
"""Run the Codex API Harness offline demo."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path: sys.path.insert(0, ROOT)

from demo.render import render_svg, render_terminal
from demo.scenario import run_demo


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='Print the versioned JSON receipt.')
    parser.add_argument('--no-color', action='store_true', help='Disable terminal color.')
    parser.add_argument('--color', action='store_true', help='Force terminal color unless --no-color is set.')
    parser.add_argument('--write-svg', type=Path, metavar='PATH', help='Save a terminal transcript as SVG.')
    args = parser.parse_args(argv)
    try:
        receipt = run_demo()
        if args.write_svg:
            args.write_svg.write_text(render_svg(receipt), encoding='utf-8')
    except (RuntimeError, OSError) as error:
        print(f'Demo failed: {error}', file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(receipt.to_dict(), indent=2, sort_keys=True))
    else:
        color = not args.no_color and (args.color or (not os.environ.get('NO_COLOR') and sys.stdout.isatty()))
        print(render_terminal(receipt,color=color),end='')
        if args.write_svg: print(f'SVG written to {args.write_svg}')
    return 0 if all(receipt.invariants.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
