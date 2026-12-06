# Codex API Harness

Run the native Codex CLI in one isolated project and reserve its API token budget before generation.

## Try it without credentials

From this checkout, run the 30-second demo with Python 3.11.8 or later. It uses a fake provider on loopback and needs no API key, Codex login, or Docker Sandboxes.

```sh
python3 demo/run.py
```

![Offline terminal demo showing settlement, a denied request, concurrent admission, an uncertain hold, and operator reconciliation](demo/demo.svg)

## Why reserve before generation?

One coding task can make several model requests. If two requests read the same remaining balance, a usage report cannot stop them from spending it twice. If the connection drops after dispatch, the missing response does not prove the provider did no work.

The gateway counts input and reserves that count plus the permitted maximum output before it sends a guarded generation request. It settles the reservation against verified terminal usage. If usage is uncertain, the hold survives restarts and UTC rollover until the operator reconciles it.

[LiteLLM already documents budget reservation](https://docs.litellm.ai/docs/proxy/budget_reservation). This project combines it with the native Codex CLI, a reviewed model and quota policy, a separate sandbox, and explicit recovery of uncertain usage. The [design case study](docs/DESIGN.md) traces the state machine and explains its tradeoffs.

## How it works

```mermaid
flowchart LR
	Project["Selected project (live mount)"]
	subgraph Guest["Docker Sandboxes VM"]
		Codex["Native Codex CLI"]
	end
	subgraph Host["Owner's Mac"]
		Gateway["Authenticated gateway"]
		Policy["Reviewed policy"]
		Ledger["SQLite ledger and witness"]
		Key["OpenAI API key"]
	end
	OpenAI["OpenAI Responses API"]
	Project --- Codex
	Codex -->|"Scoped credential"| Gateway
	Policy --> Gateway
	Key --> Gateway
	Gateway <-->|"Reserve, settle, or hold"| Ledger
	Gateway -->|"Count, then generate if admitted"| OpenAI
```

Optional [shared mode](docs/SHARED.md) uses one owner-run coordinator to enforce organization, project, and member allocations.

## What you can verify

| Evidence | Observed result and scope |
| --- | --- |
| [Offline demo](demo/demo.svg) | 7 steps, 6/6 invariants. Two competing requests count, but only one reaches generation. A later hold survives a restart and is reconciled. |
| [Accounting scorecard](evals/README.md) | 10/10 cases and 82/82 effect checks with a fake provider. Run `python3 -m evals` to reproduce. |
| [Crash recovery](docs/OPERATIONS.md#uncertain-usage) | Fault injection found three gaps: a committed dispatch with an unpublished witness, an orphaned shared count, and unresolved legacy metered usage. Evidence-gated operator commands now cover all three without automatically releasing uncertain usage. |
| [Current performance baseline](bench/baseline-integration-ubuntu-x86_64.json) | 9.67 ms p50 and 18.55 ms p99 gateway-added latency on an 8-vCPU Ubuntu VM. Five trials used 60 timed requests per path. The extra count round trip, request handling, and four durable commits are still on the measured path. See the [benchmark method](bench/README.md). |
| [Admission batching](bench/README.md#admission-commit-budget) | 15 to 4 witnessed commits per gateway request. Median gateway-added p50 fell from 22.2 to 11.3 ms and p99 from 35.3 to 21.5 ms across three alternating runs per version on a 2-vCPU Ubuntu VM. |
| [Release manifest](scripts/release_manifest.py) | Run `python3 scripts/release_manifest.py` to emit source hashes, runtime pins, policy schema, and rollback limits for this checkout. The manifest records test inventory, not pass results. |

The demo, evaluations, and benchmarks use fake providers. The latency figures exclude inference, wide-area network traffic, and Docker Sandboxes. The [native verification record](docs/VERIFICATION.md) covers release 0.5.0 on the supported Mac, not this integration.

## What it does not guarantee

- A token budget does not make OpenAI free or cap your provider bill. New installations block requests until you review eligibility or explicitly allow metered access. The count call can incur charges with metered access. There is no automatic paid fallback.
- The gateway controls only requests that pass through it. A separate API key or Playground request can bypass its accounting.
- The project and its Git history are readable inside the sandbox. Edits and deletions affect the original. Keep secrets outside the mount. File masks are not continuous secret filtering, and the sandbox does not protect against a compromised host or hostile guest root.

See [billing, files, and network boundaries](docs/BOUNDARIES.md) before enabling provider access.

## Install on a supported Mac

The native setup requires macOS on Apple Silicon, Docker Sandboxes 0.49.1, and Python 3.11.8 or later. [SETUP.md](SETUP.md) guides you or a local agent through inspecting the machine, choosing a project, and reviewing models and budgets. Fill the private key file on the Mac, not in chat. Setup verifies the sandbox with a fake provider and leaves subscription Codex separate.

## Use and recover

From the project you selected during setup, run `codex-api`. Use `codex-api resume --last` to resume an API session. No subscription login is required.

| To | Run on the host |
| --- | --- |
| Check the gateway and budget | `codex-api status` |
| Read the remaining tokens by pool | `codex-api usage` |
| See confirmed and held usage | `codex-api report` |
| Inspect an uncertain request before retrying | `codex-api reconcile` |
| Diagnose local readiness | `codex-api doctor` |

The daily balance resets at 00:00 UTC. Uncertain holds and usage near midnight can reduce the next day's balance. See [operations](docs/OPERATIONS.md) for reconciliation and key rotation, [configuration](docs/CONFIGURATION.md) for models and budgets, and [updates](docs/UPDATES.md) for state-preserving upgrades and rollback.

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE). Not affiliated with OpenAI or Docker.
