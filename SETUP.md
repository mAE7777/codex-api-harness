# Agent-guided local setup

Use the setup contract for the sequence, owner questions, and consequences. Use this page for decisions it cannot make for the owner.

## 1. Inspect before asking

From this checkout on the target machine:

```sh
python3 setup.py inspect --json
python3 setup.py plan --json
python3 setup.py next --json
```

Use `inspect` for local context, `plan` for the overview when needed, and `next` after each decision or state change. Keep the same target arguments across reads; pass the owner's chosen `--mode` until setup saves the binding. Follow `next_action` and its `required_choices`, present the recommended option first with its consequence from `owner_choices`, and use `docs_anchor` for context. A command in the response is not authorization; don't prompt again for an already authorized choice. Explain blockers and stop the affected path. `next_action: null` is not proof of free eligibility.

Keep inspection bounded to command lookup, versions, and the selected paths. Do not dump the environment, inspect authentication files, or scan unrelated repositories or the home directory. On an unsupported machine, direct the owner to the supported Mac; don't substitute host Codex or plain Docker. Ask before installing missing prerequisites. Prefer an existing package manager over an unreviewed bootstrap script. Preserve existing installations, private state, and subscription configuration; use [reviewed upgrades](docs/UPDATES.md) instead of replacing them.

## 2. Choose the project and installation

Let the owner approve the exact project path. A live mount exposes the project and its Git history; edits and deletions affect the original. Never mount a broad parent or credential directory, or import repositories on the owner's behalf without permission. For sensitive files, report paths only; let the owner move them.

Use absolute, safely quoted paths. Keep private state on local storage outside the project and sync folders. Never bypass quarantine or signature checks. Keep existing launchers and services intact: use an unused launcher or port, and a separate installation for a different account or project. If the launcher isn't on PATH, give its exact path. Ask before a narrow shell startup edit; do not replace or source the file.

When the install action has no command, run `python3 setup.py install --workspace ABSOLUTE_PROJECT_PATH` with the approved target arguments; see `python3 setup.py --help`. Use `--bootstrap-sbx` only for a missing runtime with the owner's approval.

## 3. Choose mode and the account-specific policy

Review [configuration](docs/CONFIGURATION.md) against the actual account. A template or legacy preset is a proposal, never entitlement. Verify each model's API and local-tool capabilities, reasoning, caps and tier from official sources and confirm project permissions. A CLI menu or `/models` list proves neither compatibility nor free eligibility; don't query the API to avoid asking the owner. Recommend Standard unless the owner reviews a supported alternative's cost and availability.

Confirm which models share pools and verify the actual allowance and today's prior use. Do not present a non-daily allowance as a daily free pool. Edit only the private proposal, explain usable ceilings after margin and the UTC reset, and apply the exact reviewed digest. The digest binds the reviewed choices; it does not require a second consent for the hash itself.

### Shared mode branch

Use [shared setup](docs/SHARED.md). Keep the coordinator and each client separate. Don't convert an existing personal installation or ask a member for an upstream key or personal billing setup. Include earlier organization use in the coordinator baselines and confirm all callers sharing the pool are accounted for there.

Verify invitations through a trusted channel. The member shares only the public SSH key, saves the invitation owner-only, and inspects its sanitized policy before joining with the reviewed digest. Never print or commit an invitation, token, private key, or upstream key. If the approved private address is unreachable, ask for a reachable private LAN/VPN address; never accept an unreviewed host key, expose public HTTP, add router forwarding, or fall back to another account. A different coordinator or member identity needs a separate installation.

### Personal mode credentials, only now

Use the exact private key path reported by setup. Have the owner fill the restricted project key locally; don't ask for it in chat or command arguments, read it, print it, or put it in the project. Check readiness without reading secret contents. Never inherit an existing credential or subscription session. The organization and project IDs bind the account; prefer local entry and never copy them from another installation. Search keys are not prerequisites.

Subscription access and API billing are separate. If complimentary use requires data sharing, the owner must review that choice in their account. Do not alter provider billing or enable data sharing for them.

## 4. Choose billing and accounting assumptions

Use the contract's billing choice. Explicit owner permission is required to add `--allow-api-charges`; token protection is not a dollar cap. Free-only stays blocked when complimentary counting or inference is unverified. Never mark eligibility verified to make setup pass.

Separate projects do not imply separate allowances. Use `--exclusive-organization` only after confirming other callers are stopped. Use the coordinator for participating callers rather than independent ledgers. Record actual prior input plus output per pool; zero requires affirmative evidence. If prior use is unknown, wait until the next UTC day with other callers stopped. Never guess, rebind, or reset to regain quota.

The contract can offer policy validation rather than the binding command. For an approved personal setup, substitute the actual values:

```sh
codex-api configure --organization ORG_ID --project PROJECT_ID \
  --policy ABSOLUTE_PRIVATE_DRAFT_PATH --reviewed-policy-digest SHA256 \
  --exclusive-organization --baseline POOL=TOKENS
```

Repeat `--baseline POOL=TOKENS` for every approved pool. Use `codex-api billing` for later authorized billing changes, not a new installation or ledger reset.

## 5. Prepare and verify the sandbox

Use local-only acceptance, never a real model, count, or search request to prove setup works. If Docker login is required, the owner uses `codex-api login` locally; no PAT in chat or project-local token file. Initial image downloads have broader network access than the running sandbox; review that distinction before building.

Separate approval is required for machine-wide Docker changes. Explain the impact of disabling browser/SSH forwarding and clipboard images, locking down networking, and clearing the MCP catalog. Use `codex-api prepare --configure-sandbox-host` only on a fresh host with no existing sandboxes or custom policy and with informed consent. Otherwise stop for host policy review; never reset, prune, log out, or stop the daemon as a workaround. Don't downgrade a rejected model/tier, edit readiness, or reuse another person's PASS record.

## 6. Hand over a working entry point

Use local `codex-api doctor` and `codex-api usage`; check usage inside the CLI and exit idle without sending a prompt. Verify cleanup. Explain warnings and distinguish “CLI opens” from “requests enabled.” Hand over the exact project and launcher commands, usage and exit, whether charges are allowed, unresolved blockers, and the reminder to keep secrets outside the project. See [operations](docs/OPERATIONS.md) for recovery.

## Optional capabilities, only when requested

- [Request controls](docs/REQUEST_CONTROLS.md): do not invent run or dollar limits, prior spend, or prices. Apply only reviewed controls; members use coordinator controls. Do not create checkpoints, copy the project, or add scanner credentials, telemetry, or cloud services for setup. A restore needs stopped, reviewed action.
- [Tools](docs/TOOLS.md) and [media](docs/MEDIA.md): review exact fetch hosts. Enable search only after current free-allowance and payment review and approval of the exact draft; keep keys private. Never infer eligibility from a key or carry old search flags forward as approval. Media remains disabled.
- [Extensions](docs/EXTENSIONS.md): inspect only the requested folder and review every staged file, including code and network references, before authorizing the digest. Don't import personal skills, run remote installers, widen destinations, or enable native plugins. Review cannot prove instructions safe.
- [Updates](docs/UPDATES.md): review exact candidate bytes before executing checks. Preserve private state and the ledger; resolve interruptions instead of overriding fences.
- [Protected paths](docs/BOUNDARIES.md#files-and-processes): conceal only the approved exact paths. The project stays live and masks are per-process snapshots, not continuous data-loss prevention.
