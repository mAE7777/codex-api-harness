# Accounting evaluations

Run `python3 -m evals --output <report-dir>` from the repository root with Python 3.11+. Open `scorecard.md` for scenario and effect counts; `scorecard.json` records expected and observed values, including execution errors. A failed case exits nonzero. Without an output directory the summary is printed, with JSON details on failure.

Each entry in [cases.json](cases.json) describes a fresh synthetic installation, a sequence of trusted fixture events, required and forbidden effects, the observation source, and an exact-match grader. Effects address a one-based event checkpoint. Required values must match; forbidden values must not. The validator requires a positive check for every event. Execution errors count against both planned denominators.

The runner calls the real gateway broker, not the outer gateway HTTP listener. Only the fake provider listens on loopback; the injected transport cannot contact a real endpoint. The provider records whether counting and generation reached it, the broker callbacks record what was relayed, and the ledger supplies accounting state. The crash case reads a request and closes the connection without returning a response, then reopens the real ledger. Cancellation is injected immediately after the reservation commits. The overspend case races the ledger directly because the normal HTTP listener admits one in-flight request. The policy mismatch case changes a valid policy after runtime controls were approved against its old digest.

Run `python3 scripts/check.py` for these scenarios and the seeded ledger contention/crash tests. This is deterministic accounting coverage, not a score for model quality, provider eligibility, Docker Sandboxes, or live security.
