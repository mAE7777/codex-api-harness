# Reviewed updates and rollback

Updating requires a stopped session. The updater does not download or execute an unapproved candidate.

After approving request controls, do not remove their file or use old code to bypass them. Rollback to code older than 0.4 is refused. Replay the exact reviewed command after an interrupted controls apply.

The retained MCP kit requires a guard at least 0.5. Existing search flags do not authorize external tools. Review access before enabling it. Deleting the tool policy cannot clear its approval or reset tool budgets.

Updates and rollbacks do not restore old credentials, account binding, witness, usage, or extension approvals. Rollback changes host code, not the current guest protections.

## Update

1. Exit API Codex and stop any team coordinator using this installation. Keep the source checkout outside the agent workspace.
2. Run `codex-api upgrade stage /absolute/path/to/source`. This copies a bounded source inventory, validates metadata, compiles Python without executing it, and prints a full source digest and review directory.
3. Review those exact files and their changes. An optional `--source-pin COMMIT_SHA` is a recorded label; the actual staged tree digest binds the bytes. Neither a digest nor passing tests establishes publisher identity or proves code safe.
4. Run `codex-api upgrade activate --reviewed-digest FULL_DIGEST`. This authorizes candidate code to run on the host. The renderer receives bounded path-only input, not credentials, account settings, or ledger contents.
5. The command prepares and verifies only the owned sandbox, then reports `API sandbox ready`. Project files, credentials, and accounting remain in place. If preparation fails, requests stay blocked. Run `codex-api prepare` to retry; a successful update needs no extra preparation command.

Candidate verification is reviewed **host code**; environment cleanup does not make arbitrary host code safe. Review the complete candidate, including its tests. The harness does not claim that static scanning can certify an update. Check output is stored privately under `upgrades/checks/`; it is not uploaded.

The updater requires the existing layout and updater ABI, and preserves the declared Docker Sandboxes, Codex and Playwright runtime pins. A runtime or layout migration requires a separate review. Direct version downgrades are refused. Existing 0.1 installations are not silently converted, copied, reinitialized or reset; the updater refuses them until a separate migration is reviewed.

## Roll back code

Use `codex-api upgrade list` to find a retained generation, then run `codex-api upgrade rollback RELEASE_ID`.

Rollback verifies the retained source, runs its checks, and builds a new host code generation. It retains the complete current manifest-verified guest kit, including native policy, feature pins, guest wrappers, and approved skills. Older templates cannot replace those protections. Rollback does not restore private state. The command prepares the sandbox automatically. Keep retained generations private because their generated policy may contain local project paths and approved private skills.

ABI compatibility does not bypass policy checks. An older generation that cannot validate the current workspace and retained path masks refuses to start. Unfamiliar policy formats block changes.

## Interrupted activation

Code selection is atomic. Switching the code pointer and replacing the installation manifest are two separate filesystem operations, fenced by a durable `upgrade-pending.json` journal. An interruption blocks new sessions and policy changes.

- `codex-api upgrade recover` selects the verified previous generation.
- `codex-api upgrade recover --finish` finishes selecting the already reviewed candidate.

Recovery validates the selected code and permanent policy, preserves the current ledger, and requires native preparation again. A damaged candidate can be discarded while recovering verified old code. Changed policy, unexpected manifest contents or damaged selected code stop recovery for investigation; no usage is guessed, refunded or restored.

If a candidate prevents the normal command from opening, run `python3 setup.py recover --home "/absolute/private/installation"` from a trusted source checkout. Add `--finish` only to finish the reviewed candidate. This uses the same stopped-session checks and leaves the current ledger in place.

The host owner can deliberately modify both code and local records. Local hashes and journals detect mistakes and incomplete updates; they are not protection against a malicious host owner or simultaneous restoration of every authority file.

## Policy compatibility

Version 0.3 uses a generalized model/quota/tier contract and normalized shared allocation tables. Code older than 0.3 cannot enforce those states; rollback to it is refused when a modern policy or coordinator is present. A personal pre-0.3 installation kept on its untouched legacy policy can still select a compatible retained old generation. No rollback restores an old usage database or credential file. Finish a pending policy change before staging activation.
