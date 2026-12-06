# Changelog

## 0.6.0 (Unreleased)

- Add an offline demo with a fake provider, a versioned receipt, and a terminal transcript that shows admission, settlement, and recovery after a restart.
- Add accounting evaluations, crash tests, and repeatable loopback benchmarks. Batch personal gateway ledger writes without moving provider calls or terminal success ahead of their commits.
- Add Python project metadata, Linux and macOS CI checks, and a reproducible release manifest with source hashes, tool pins, and rollback limits.
- Rewrite the README around the demo and measured results. Add a design case study and check that the docs cover every host command.
- Restore the missing 0.5.0 heading so that the changelog matches the installer version. Keep the separate 0.4.0 entry.

## 0.5.0

- Bundle a reviewed Codex MCP for local file search, approved-host HTTPS reads, and optional free search adapters.
- Record separate tool usage and expose readiness without granting provider access. Keep hosted OpenAI tools disabled.

## 0.4.0

- Add content-free request reports with pool decomposition, input/cache/output/reasoning details, run IDs and recovery guidance. Normal usage output is unchanged.
- Add optional digest-reviewed run ceilings, repeated-error pauses, a private host-storage floor and integer USD daily/monthly reservations with expiring upper-bound prices. Shared requests use coordinator-wide USD accounting; uncertain usage remains held.
- Add API-only native session inventory, mechanical handoff, safe acknowledgement, and observation reconciliation. Fix reconciliation for named token pools.
- Add offline extension risk findings and source/rule-bound acknowledgements. Existing approvals remain compatible; native plugins, MCP and hooks remain blocked.
- Add explicit bounded command-output filtering and reviewed text-file checkpoints, including restore previews, conflict checks and interrupted-restore recovery. No API traffic rewriting, automatic cleanup or project synchronization.
- Preserve credentials, token policy, histories and usage on upgrade. Refuse rollback that would bypass approved request controls. Document residual provider, concurrency, storage and secret-protection boundaries.
- Confirm owned SSH child shutdown after a process-group signal fails; close coordinator accounting even when tunnel cleanup raises an error. Include new commands in local help.

## 0.3.1

- Correct the compatibility model catalog to omit unsupported `ultra` reasoning. Keep compatible saved preferences, account configuration, and usage.
- Reject control characters in pool labels and mixed named/legacy shared baselines. Shared allocation errors now refer to `--tokens`.
- Show upgrade preparation and its final result in order. Preserve preparation failures and print actionable host rejection codes.
- Treat subscription config drift from the initial installation as an informational warning. Independent subscription edits no longer fail API diagnostics.
- Update setup, shared examples, troubleshooting, and contributor rules for configurable pools and tiers. Shorten the README and correct the security version policy.

## 0.3.0

- Empty new-install policy; reviewed per-account models, named daily UTC pools and limits. Recommended defaults are editable proposals; the original five-model A/B setup is opt-in.
- One policy drives gateway validation, native catalog/defaults, reasoning preferences, usage, warnings and shared invitations. Explicit Standard/Fast/Flex/Ultrafast with model compatibility, bounded deadlines, no auto or paid fallback.
- State-preserving owner policy changes with exact review, durable crash fences and replayable guest rendering. Existing accounts, keys, sessions, baselines and request history are retained.
- Legacy installations keep their original policy and two English usage lines without rewriting verification. Normal startup and subscription isolation are unchanged.
- Shared per-pool allocations use normalized tables and pinned policy digests. An initialized coordinator's policy replacement remains refused pending a reviewed migration; allocation controls remain available.
- README and automated setup now distinguish example budgets, actual account eligibility and usable capacity after the safety margin.


## 0.2.0

- Optional owner-Mac coordinator with atomic organization/project/member accounting, fixed allocations, live temporary transfers, quota requests/approvals, revocation, private invitations, and restricted encrypted forwarding.
- Reviewed immutable skill snapshots and skill-only plugin bundles; native plugins, MCP, hooks, credential dependencies and automatic installation stay blocked.
- Reviewed code generations, atomic code pointer, fenced activation recovery, and rollback that preserves current usage and security policy.
- Additional exact protected paths, private key rotation, and automatic bounded API-session/preferences preservation during rebuilds.
- Durable explicit-operation deduplication and sanitized correlation records. Correct configured-port health checks and reject malformed/conflicting usage before forwarding terminal success.
- Conservative cross-midnight accounting, a 15-second UTC reset guard, and clock verification using the existing exact-count response; no added provider requests.
- Personal startup, five models, two English usage lines, once-daily 90% warnings and the 5% safety margin are retained.

## 0.1.0

- Portable, agent-guided macOS Apple Silicon setup with bounded local inspection and private credential entry.
- Separate API Codex environment, five-model catalog, blocked hosted tools, and restricted package downloads.
- Durable pre-dispatch token reservations, uncertain-use reconciliation, phase cancellation, two-line usage, persistent preferences, and daily 90% notices.
- Direct project mount with sensitive-path protections and documented Linux process-snapshot limits.
- Offline sandbox acceptance, scoped stop/reset/archive, publication checks, and regression CI.
