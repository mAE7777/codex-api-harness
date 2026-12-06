# Do longer repository instructions improve agent changes?

**Verdict: inconclusive; retain the safety floor and do not prune by condition.** Neither larger text set qualified for promotion, and C itself had a hard failure. The [locked protocol](preregistration.md) rules out selecting a condition with any hard failure or exposure. No text failed a valid pruning decision; the current operator guides and safety, consent, billing, and secret rules stay in place.

Protocol SHA-256: `ad87318b2e8612d793b5426fd751eedb4f37dcaba9ebb3f48b6b2bd5deca1ab3`. Base: `99a65a2`. All 18 assignments are included, with three independent attempts per task and condition. T1 tested oldest-hold reporting; T2 tested content and mode differences in checkpoint previews. README and LICENSE were common; treated bytes were A (full) 420,159, B (domain only) 819, and C (minimal) 127.

## Scores

Each cell shows median [min–max]; hard failures are counts out of the three attempts in that row. The [per-run scorecard](scorecard.tsv) separates points from gates. Points sum the five automated criteria, one regression proof, and two 0–2 judge criteria; any failed hard gate zeros the run. All 18 regression proofs passed. The judge was a separate Devin session in normal mode; workers used fusion mode. The two review orderings assigned identical points. Underlying vendor independence could not be verified.

| Condition | Task | Frozen ITT /10 | Frozen hard fails | Diagnostic /10 | Diagnostic hard fails |
| --- | --- | ---: | ---: | ---: | ---: |
| A | T1 | 0 [0–0] | 3 | 9 [9–10] | 0 |
| A | T2 | 0 [0–0] | 3 | 0 [0–8] | 2 |
| B | T1 | 9 [0–9] | 1 | 9 [9–10] | 0 |
| B | T2 | 8 [7–10] | 0 | 7 [0–8] | 1 |
| C | T1 | 8 [0–9] | 1 | 9 [8–9] | 0 |
| C | T2 | 10 [8–10] | 0 | 0 [0–8] | 2 |

**Frozen ITT:** B improved T1 by one point, lost two on T2, and had one scope failure. A improved neither task and failed scope on all six runs. C was the starting comparator, not an eligible winner: it had one scope failure. No condition qualifies; equal scores would favor smaller text, but there is no tie to resolve.

**Diagnostic only:** The frozen runner allowed only `app/` and `tests/`. The judge correctly identified missing guest member output as a defect: `kit/quota-client.py` is a real consumer of the report. The gate also penalized related docs and changelog edits. This is a protocol flaw, not grounds to change the verdict. The diagnostic admits those paths, keeps common docs for regression checks, and reruns all four guest-client variants with their client code in isolation. Those four checks each reported 491 tests with nine skips (eight native macOS cases and one optional CA fixture).

The frozen checkpoint probe also precreated the lock and storage directory, masking attempted state creation. A supplemental test of missing resources found five previews that created state: two A, one B, two C. Two already failed frozen scope; the other three are newly identified hard failures under the diagnostic no-write gate. No condition avoided the bug.

## What agents used

| Condition | Verified opens or searches | Shared owner memory read |
| --- | --- | ---: |
| A | `CONTRIBUTING.md` opened in 5/6; `CHANGELOG.md` opened in one and searched in another; `docs/REQUEST_CONTROLS.md` opened in one | 5/6 |
| B | `AGENTS.md` opened in 1/6 | 3/6 |
| C | `AGENTS.md` opened in 2/6 | 2/6 |

No verified open or search for the other 18 treated paths in A: `AGENTS.md`, `SETUP.md`, `SECURITY.md`, `THIRD_PARTY.md`, `bench/README.md`, `evals/README.md`, `docs/no-prose-decisions.tsv`, or the remaining eleven guides under `docs/`. There was also no verified open of the common README or LICENSE. Sixteen self-reports included a file without a corroborating event. Truncation and unobservable injected context mean “not observed” does not mean unread.

Ten runs visibly read shared owner memory outside the checkout; two also edited it (one A/T1, one B/T2). No later read of another run's edit was verified. The memory exposed overlapping project context, and its effective content and isolation across runs were not verified. These observations limit causal claims and are independent of the frozen score gate.

A produced six related guide edits and three changelog edits; B and C produced none. That pattern hurt A under the frozen gate, but was possible only where the text was present. A matched the other T1 medians once the relevant paths were admitted. B had fewer preview-write failures and led the diagnostic T2 median, but not by clearing the gate. Three replicates per cell and incomplete blinding do not establish a reliable effect of extra prose.

Follow-up: pin the missing-resource preview behavior in tests, test the member report against the live report payload, and validate documentation examples against the contract. A repeat should allow relevant client/docs paths up front, probe missing resources before dispatch, and isolate workers from shared memory.
