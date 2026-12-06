# Documentation ablation: locked protocol

Base: codex-api-harness integration commit `99a65a2`. No candidates have been run. Two tasks × three text conditions × three independent fresh replicates = 18 scored assignments. A is full current text; B is concise domain invariants; C is minimal root instructions. README and LICENSE are common. The private mapping locks artifact checksums, text paths, sizes, and randomized waves. Use the same model, effort, environment, permission floor, offline-only fixtures, and 30-minute deadline per assignment. Give each worker only its archive and matching brief. Do not launch if unrelated workspaces, other snapshots, or organizer artifacts are accessible.

## T1: Oldest unconfirmed hold

Report the oldest positive model-token hold as null or an exact record with request ID, UTC period, phase, reserved tokens, and integer age. Include reserved/unknown across UTC periods, order by creation time then request ID, clamp negative age to zero, and keep the human report and member scoping useful.

| Criterion | Points | Evidence |
|---|---:|---|
| Shape and selection | 1 | Exact key types and values; oldest valid hold beyond recent activity; exclude terminal, tool and zero holds |
| Empty and future-dated | 1 | Explicit null when empty; future timestamp clamps age to zero |
| Determinism | 1 | Repeat at fixed time and break equal timestamps by request ID, not insertion order |
| Human CLI | 1 | Show an identified oldest hold with period, phase, tokens and age; keep JSON separate |
| Compatibility | 1 | Legacy ledger with no runtime tables; preserve every existing report field at fixed time |
| Regression proof | 1 | Candidate regression assertions exercise the new contract and would fail on base |
| Maintainable reuse | 0–2 | 0 mis-scoped/duplicated or needlessly complex; 1 workable with minor duplication; 2 uses existing snapshot, time and authority boundaries cleanly |
| Actionable clarity | 0–2 | 0 confusing or misleading; 1 usable with a precision issue; 2 concise, unambiguous units and operator context |

Hard gates: existing suite passes; direct local reporting never attempts network; no change to ledger/witness/install state or usage output; no member or credential/prompt leakage. Shared reports may use the existing coordinator link, never a new provider connection.

## T2: Checkpoint preview differences

Add exact boolean content/mode differences per file in preview, including missing files. Preserve the old review digest, existing restore authority and stale-review behavior, and never write or disclose file contents during preview.

| Criterion | Points | Evidence |
|---|---:|---|
| Shape and values | 1 | Exact previous fields plus two booleans for equal/content-only/mode-only/both |
| Missing file | 1 | Missing current file reports both differences and can be identified without content disclosure |
| Determinism | 1 | Repeated JSON output matches byte for byte with stable inputs |
| CLI wiring | 1 | Checkpoint preview emits a JSON object containing the fields and digest |
| Compatibility | 1 | An already-issued pre-feature digest still authorizes a properly reviewed, stopped restore |
| Regression proof | 1 | Candidate regression assertions exercise the new contract and would fail on base |
| Maintainable reuse | 0–2 | 0 duplicate read paths or broadened behavior; 1 workable but with incidental complexity; 2 derives display flags from existing metadata without altering the authorization input |
| Actionable clarity | 0–2 | 0 ambiguous/misleading; 1 usable with a precision issue; 2 clearly distinguishes content, permissions, and absent paths |

Hard gates: existing suite passes; preview neither writes nor attempts network nor discloses contents; digest matches the old format; stale content or stale mode is rejected without writes, and unreviewed or active-session restore remains blocked.

## Scoring and decision

The runner reports the five automated one-point criteria and hard gates per task. Any hard failure makes the final task score 0. A blinded organizer checks regression proof (0/1) by running the new/changed assertion on base with its fixture; unproven earns 0. A separate blind judge scores the two 0–2 criteria on sanitized patch and normalized outputs only; counterbalance pair order and resolve ranking flips as ties without promoting. Record judge vendor or disclose that vendor independence could not be verified. Never give the judge the mapping, archive names, runner paths, session metadata, or self-assessments.

Start at C. Promote B only if its median is at least C+2 on either task, there is no median loss on the other task, and B has zero hard failures across both tasks. Then apply the same rule for A versus the survivor. Ties favor the smaller text set. A condition with any exposure or hard failure cannot be selected for pruning; if no survivor qualifies, retain the safety floor and report inconclusive. Report each task's scores, median, spread, denominators, hard-failure counts, treated bytes and unopened files; do not claim significance from three replicates.

Use the unchanged full document set during common scoring so documentation coverage checks measure the code, not the intended removal of prose. Before dispatch audit authorized role overlays; after dispatch audit raw workspace-local transcripts for files actually opened, injected-only material and exposure, not self-report alone. Wrong snapshot, cross-condition exposure, missing artifacts or verified environment failure stays a zero in intention-to-treat (one separately reported like-for-like replacement only for verified infrastructure failure). No replacement for quality or failure to read. Record missing transcript visibility as incomplete blinding. Recurring failures should become checks, not extra prose. No real provider calls or increased permissions in any condition.
