# Design of Codex API Harness

## Why put a gateway beside Codex?

An agent can make several model requests to finish one task. A usage report tells you what those requests cost after they finish. It cannot tell two concurrent requests whether they can both spend the last of the same budget.

[OpenAI's per-run spending controller](https://developers.openai.com/cookbook/articles/per_run_spending_controller_responses_api) describes counting input and reserving the maximum cost before generation. [LiteLLM already reserves budget before provider calls](https://docs.litellm.ai/docs/proxy/budget_reservation). The distinction here is the local Codex workflow. You keep the native CLI, give it one workspace in Docker Sandboxes, and review the policy that governs its requests. The upstream key stays on the host. When a stream ends without confirmed usage, the host records the hold and gives you a way to reconcile it.

## Reserve before dispatch

For guarded inference, the gateway does not send a generation request until the ledger holds the exact input count plus the permitted maximum output. The hold must fit the remaining daily pool after the safety margin, prior use, confirmed usage, and existing holds. In [shared mode](SHARED.md), one coordinator checks organization, project, and member capacity in the same reservation transaction.

```mermaid
stateDiagram-v2
	[*] --> Admission
	Admission --> Denied: Policy, count, or budget check fails
	Admission --> Reserved: Exact count and output cap fit
	Reserved --> NotSent: Stop before dispatch is recorded
	Reserved --> Unknown: Record dispatch before sending inference
	Unknown --> Settled: Valid terminal usage
	Unknown --> Unknown: Timeout or missing terminal usage
	Unknown --> Rejected: Provider returns HTTP 4xx and the debit remains
	Reserved --> Reconciled: Reviewed evidence after interruption
	Unknown --> Reconciled: Reviewed evidence
	Rejected --> Reconciled: Reviewed evidence
```

`unknown` starts before the network send. A crash between recording dispatch and sending the request therefore leaves a hold, even if the provider never received the request. Unknown usage carries across UTC days. The gateway forwards terminal streaming events only after it reads consistent usage and reaches a clean end of stream. Conflicting or excess usage stops further admissions.

An operator can reconcile a completed request with confirmed usage, proof of no use, or a decision to keep the full debit. Timeout alone cannot release the hold. See [uncertain usage](OPERATIONS.md#uncertain-usage) for the procedure. [The broker](../app/gateway.py) controls the provider calls. [The ledger](../app/guard.py) owns the hold and settlement.

## Threat model

The host owns the policy, ledger, and upstream key. The guest gets a credential scoped to the gateway and a live mount of the selected project. The gateway checks the model, service tier, and tool declarations against the reviewed policy. Docker Sandboxes restricts direct egress. In shared mode, the owner keeps the upstream keys and the coordinator checks a member's authority again before dispatch.

The project and its Git history are readable inside the guest. Edits and deletions change the original. Filesystem masks apply when each native tool process starts, so they cannot hide every sensitive file created later. Keep real secrets outside the mount. The design does not protect against a compromised host or hostile guest root. See [files, processes, and network boundaries](BOUNDARIES.md).

## Costs of the design

- Exact counting adds a provider call and latency. Free-only mode requires evidence that counting is free. With paid API access, counting can incur cost even if the gateway denies generation.
- A full hold can block new work after a timeout. The gateway does not automatically retry, switch tiers, or refund an uncertain request.
- One authoritative ledger simplifies admission and recovery. If the coordinator goes offline, shared clients cannot fall back to independent ledgers.
- The token guard covers traffic through its authority. It does not control outside organization callers, prove complimentary eligibility, or cap the provider's bill. Legacy metered inference without the daily guard is outside the reservation invariant.

## Evidence

| Artifact | Result and scope |
| --- | --- |
| [Offline demo](../demo/) | Run `python3 demo/run.py`. The [recorded run](../demo/demo.svg) checks 6/6 invariants. The 40-token hold survives a restart and blocks a retry before reconciliation. |
| [Accounting evaluations](../evals/) | `python3 -m evals` checks 10/10 cases and 82/82 effects with a fake provider. The scorecard covers cancellation, missing usage, contention, UTC rollover, and policy mismatch. |
| [Crash recovery tests](../tests/test_crash_recovery.py) | Process-exit fault injection found three gaps: SQL committed before witness publication, shared counting with no generation reservation, and interrupted legacy metered dispatch. [Evidence-gated recovery](OPERATIONS.md#uncertain-usage) preserves the dispatch hold during repair, retains possible count charges, and requires verified no-use evidence for metered dispatch. |
| [Current performance baseline](../bench/baseline-integration-ubuntu-x86_64.json) | 9.67 ms p50 and 18.55 ms p99 gateway-added latency in five loopback trials on an 8-vCPU Ubuntu VM. The path includes the extra count round trip, request handling, and four durable commits. See the [benchmark method](../bench/README.md). |
| [Admission batching](../bench/README.md#admission-commit-budget) | 15 to 4 witnessed commits per request. Median gateway-added p50 fell from 22.2 to 11.3 ms and p99 from 35.3 to 21.5 ms across three alternating runs per version on a 2-vCPU Ubuntu VM. |
| [Release manifest](../scripts/release_manifest.py) | `python3 scripts/release_manifest.py` emits source hashes, runtime pins, policy schema, and rollback limits. It counts tests without running them. |

The benchmarks do not measure real provider or sandbox latency. The [native verification record](VERIFICATION.md) applies to release 0.5.0.
