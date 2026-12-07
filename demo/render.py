"""Render the demo receipt in the terminal and as a portable SVG transcript."""
from __future__ import annotations
import re
from textwrap import wrap
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

if TYPE_CHECKING:
    from .scenario import DemoReceipt, StepResult

WIDTH = 88
INDENT = '       '
PALETTE = {90:'#a8b3c2', 92:'#7ee787', 93:'#f2cc60', 96:'#79c0ff', 97:'#f0f6fc'}
BADGE_COLORS = {'PASS':92, 'DENIED':93, 'HELD':93, 'FAIL':93}
SGR = re.compile(r'\x1b\[([0-9;]+)m')


def _story(step: StepResult) -> tuple[str, str, list[str]]:
    detail = step.details
    match step.id:
        case 'policy_review':
            return 'PASS', 'Policy reviewed', [
                f"Exact digest approved for {detail['model']}; wrong digest rejected",
                f"[{detail['wrong_digest_code']}]."]
        case 'admit_and_settle':
            return 'PASS', 'Request settled', [
                f"HTTP {detail['status']} | {detail['reserved_tokens']} reserved, "
                f"{detail['actual_tokens']} actual, {detail['released_tokens']} released."]
        case 'policy_denials':
            lines = [f"HTTP {d['status']} {d['code']} | {d['summary']}" for d in detail['denials']]
            return 'DENIED', 'Policy enforced', lines + [
                f"{detail['counted']} counts / {detail['generation_dispatches']} generation dispatches."]
        case 'concurrent_overspend':
            return 'PASS', 'Concurrent spend blocked', [
                f"{detail['counted']} counted / {detail['generation_dispatches']} dispatched / "
                f"{detail['denied']} HTTP 429 [{detail['denial_code']}].",
                f"Winner held {detail['in_flight']['reserved']} tokens until the refusal. "
                f"Overspend: {detail['overspend']}."]
        case 'mid_stream_loss_and_restart':
            return 'HELD', 'Stream loss and restart', [
                f"SSE delta then disconnect; response.failed [{detail['error_code']}].",
                f"{step.ledger.reserved} tokens survived restart. Retry: "
                f"HTTP {detail['retry_status']} [{detail['retry_code']}]."]
        case 'operator_reconcile':
            missing = 'rejected' if detail['missing_evidence_rejected'] else 'accepted'
            applied = 'applied' if detail['applied'] else 'not applied'
            replay = 'applied again' if detail['replay_applied'] else 'no change (idempotent)'
            return 'PASS', 'Operator reconciled', [
                f"No evidence: {missing}. With verified evidence: {applied}.",
                f"{detail['charged_tokens']} charged / {detail['released_tokens']} released. Replay: {replay}."]
        case 'final_receipt':
            return 'PASS', 'Ledger receipt', [
                f"{step.ledger.limit} tokens accounted for across settled, held, and remaining.",
                f"{step.ledger.unresolved} unresolved requests."]
    raise ValueError(f'Unknown demo step: {step.id}')


def render_terminal(receipt: DemoReceipt, *, color: bool = True) -> str:
    def style(value, *codes):
        return '\x1b['+';'.join(map(str,codes))+'m'+value+'\x1b[0m' if color else value

    review = receipt.steps[0]
    lines = [
        style('CODEX API HARNESS',1,97)+'  '+style('OFFLINE DEMO',1,96),
        style('Loopback only | no Docker | no credentials | no external network',90),
        style(f"Policy {review.details['digest'][:12]}  |  {review.details['pool']} pool  |  "
              f"{review.ledger.limit} tokens/day",96),
    ]
    for index, step in enumerate(receipt.steps, 1):
        badge, heading, body = _story(step)
        balance = step.ledger
        ledger = f'{balance.settled:>3} settled / {balance.reserved:>2} held / {balance.remaining:>3} remaining'
        lines.extend(['', f'[{index}/{len(receipt.steps)}]  '+style(badge.ljust(6),1,BADGE_COLORS[badge])
                      +'  '+style(heading.ljust(28),1,97)+style(ledger,90)])
        for line in body:
            lines.extend(style(part,90) for part in wrap(line, width=WIDTH, initial_indent=INDENT,
                                                        subsequent_indent=INDENT+'  '))
    passed = sum(receipt.invariants.values())
    total = len(receipt.invariants)
    status = 'PASS' if passed == total else 'FAIL'
    lines.extend(['', style(f'INVARIANTS  {status}  {passed}/{total}',1,BADGE_COLORS[status])])
    return '\n'.join(lines)+'\n'


def _spans(line):
    pieces = SGR.split(line)
    foreground, bold = None, False
    spans = []
    for index, value in enumerate(pieces):
        if index % 2:
            for code in map(int, value.split(';')):
                if code == 0: foreground, bold = None, False
                elif code == 1: bold = True
                elif code in PALETTE: foreground = PALETTE[code]
        elif value:
            fill = f' fill="{foreground}"' if foreground else ''
            weight = ' font-weight="700"' if bold else ''
            spans.append(f'<tspan{fill}{weight}>{escape(value)}</tspan>')
    return ''.join(spans), sum(len(piece) for piece in pieces[::2])


def render_svg(receipt: DemoReceipt, *, title: str = 'python3 demo/run.py') -> str:
    lines = [_spans(line) for line in render_terminal(receipt, color=True).splitlines()]
    cell, horizontal, vertical, top, leading = 9, 24, 20, 44, 20
    width = max(max(columns for _,columns in lines)*cell+2*horizontal, len(title)*cell+176)
    height = top+2*vertical+len(lines)*leading
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'height="{height}" role="img" aria-labelledby="terminal-title terminal-desc">',
        f'<title id="terminal-title">{escape(title)}</title>',
        '<desc id="terminal-desc">Terminal transcript of the offline Codex API Harness demo.</desc>',
        '<style>.terminal-text { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; '
        'font-size: 14px; white-space: pre; }</style>',
        f'<rect x="0.5" y="0.5" width="{width-1}" height="{height-1}" rx="12" fill="#0d1117" stroke="#30363d"/>',
        f'<path d="M 1 {top} H {width-1}" stroke="#30363d"/>',
        '<circle cx="22" cy="22" r="5" fill="#ff7b72"/>',
        '<circle cx="39" cy="22" r="5" fill="#e3b341"/>',
        '<circle cx="56" cy="22" r="5" fill="#7ee787"/>',
        '<g fill="#e6edf3">',
        f'<text class="terminal-text" xml:space="preserve" x="{width/2:g}" y="27" '
        f'text-anchor="middle" fill="#a8b3c2">{escape(title)}</text>',
    ]
    for row, (spans, columns) in enumerate(lines):
        if columns:
            baseline = top+vertical+14+row*leading
            svg.append(f'<text class="terminal-text" xml:space="preserve" '
                       f'x="{horizontal}" y="{baseline}" textLength="{columns*cell}" '
                       f'lengthAdjust="spacingAndGlyphs">{spans}</text>')
    return '\n'.join([*svg, '</g>', '</svg>', ''])
