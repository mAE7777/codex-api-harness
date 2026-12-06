# Contributing

Use Python 3.11.8+ and the standard library. Run:

```sh
python3 scripts/check.py
python3 scripts/check_public.py
```

Use synthetic keys and loopback providers. Never call a real model or search service or change subscription configuration in a test. If local listeners are blocked, use an authorized test environment and report what ran. Platform changes need fresh [native acceptance](docs/VERIFICATION.md). Linux tests do not prove VM isolation.

`kit/` contains templates. The installer renders workspace/port bindings and generates the managed requirements inside the private installation. Build and accept that rendered kit through `codex-api prepare`; do not mount a personal project into the source templates directly.

Before publishing, stage only source, documentation, and tests. Scan the full Git history for secrets. Never commit an installation, runtime log, database, key, `.env` file, unrelated Git history, account export, account-derived model prompts, or personal acceptance report.

Preserve owner-approved models, endpoints, billing, and existing preferences. Keep full reservations before dispatch and retain uncertain usage. Do not import subscription credentials or control an unowned sandbox.

New tool/provider access needs tests for costs, credentials, input validation, network rules, cancellation and failures. Do not widen package domains or add a silent retry/fallback. Keep setup explanations short and request choices only when they are needed.

Pin and review third-party tool/runtime updates. Do not vendor downloaded binaries or change the ledger identity to resolve migration problems. Update README/SETUP/boundary documentation when behavior changes.
