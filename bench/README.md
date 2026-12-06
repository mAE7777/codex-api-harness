# Local performance baseline

From the repository root, run:

```sh
python3 -m bench --output /path/to/benchmark.json
```

The default run uses five trials and ten warmup cycles for each ledger trial. Each HTTP path gets ten warmup requests. The benchmark starts a fresh ledger for each trial and alternates the order of each comparison. The JSON records completed work, errors, and verification flags. Failed trials produce no aggregate metrics and cause a nonzero exit.

## What the benchmark measures

- **Ledger latency.** One thread reserves 15 tokens, marks dispatch, and settles 9 tokens in the daily pool. The timer includes SQLite transactions and durable witness writes.
- **Ledger throughput.** Four threads share one ledger and run the same cycle. The timer starts at the release barrier and ends when the last worker finishes. The ledger serializes writes. Separate processes cannot open the same ledger for concurrent writes.
- **Gateway added latency.** The client reads a complete non-streaming response over a fresh loopback connection. The direct side sends one generation request to the fake provider. The gateway side uses the real HTTP listener, calls the provider to count input, reserves and settles tokens, and relays the same response. The difference includes the count round trip, request-control scheduling, validation, and durable accounting.

The benchmark checks HTTP status and response bodies. It also checks provider call counts and final ledger rows. Each latency percentile uses nearest rank within a trial. The summary gives the median, range, and sample standard deviation across trials. Gateway added latency is the difference between paired trial percentiles, not a percentile of per-request deltas.

## Current integration baseline

The [integration baseline](baseline-integration-ubuntu-x86_64.json) measured commit `3c638eb` on 2026-12-06 using the defaults on an 8-vCPU Ubuntu 22.04 VM with Python 3.12.16. Five trials used 60 timed requests per HTTP path and 100 timed cycles per ledger worker. The run recorded zero errors and zero invalid trials.

| Gateway-added latency | Median | Trial range |
| --- | ---: | ---: |
| p50 | 9.67 ms | 9.02 to 11.23 ms |
| p95 | 18.25 ms | 14.20 to 23.22 ms |
| p99 | 18.55 ms | 11.89 to 26.48 ms |

The gateway path still includes a separate loopback count request, HTTP and worker scheduling, policy checks, and four witnessed SQLite commits per timed request. The benchmark does not time those components separately. The paired 2-vCPU comparison below measures the effect of batching. Do not subtract the independent 8-vCPU baselines to estimate that effect.

## Historical pre-batching baseline

[Historical baseline JSON](baseline-ubuntu-x86_64-xeon.json): Ubuntu 22.04, x86_64 Intel Xeon, eight logical CPUs, ext4. The five trials used 100 timed cycles per ledger worker and 60 timed requests per HTTP side. All work checks passed with zero errors.

| Metric | Median | Trial range |
| --- | ---: | ---: |
| Reserve, dispatch, and settle p50 | 4.37 ms | 3.01 to 6.08 ms |
| Reserve, dispatch, and settle p95 | 14.35 ms | 9.51 to 30.36 ms |
| Reserve, dispatch, and settle p99 | 22.73 ms | 13.51 to 38.88 ms |
| One-thread ledger throughput | 156.00 cycles/s | 103.79 to 252.33 cycles/s |
| Four-thread ledger throughput | 176.67 cycles/s | 135.11 to 192.86 cycles/s |
| Direct fake provider p50 | 0.53 ms | 0.48 to 0.57 ms |
| Gateway p50 | 28.88 ms | 25.43 to 31.24 ms |
| Gateway added p50 | 28.30 ms | 24.90 to 30.73 ms |
| Gateway added p95 | 51.56 ms | 38.87 to 85.23 ms |
| Gateway added p99 | 99.23 ms | 55.62 to 113.98 ms |

A separate Linux `strace -f -w -c` run observed 6,303 `fsync` calls for 520 ledger cycles including warmup. A separate trace of the HTTP trial observed 1,157 `fsync` calls for 25 gateway requests and 25 direct requests. Thread waits also dominated the selected syscall totals. Those totals include parallel waits, so they do not divide wall time into I/O and scheduling. The one-thread and four-thread throughput ranges overlap. The run does not establish a throughput gain from adding threads.

The baseline measures a fresh, small ledger and synthetic loopback traffic. Disk latency, ledger size, and scheduler noise can change the result. The run does not include TLS, WAN transport, inference, streaming, or Docker Sandboxes. Do not treat the VM numbers as a macOS capacity estimate or a latency target.

## Admission commit budget

Each witnessed ledger commit costs one WAL `fdatasync` and two witness `fsync` calls, for the replacement file and its directory. The report counts commits for the timed work: `ledger_commits_per_cycle` for the serial ledger trial and `gateway_commits_per_request` for gateway requests.

The gateway now commits once before each provider call and once at settlement, instead of once for every ledger step. A step that fails rolls back alone, and earlier steps still commit. The daily-pool check writes only when it creates that day's budget. The [admission crash tests](../tests/test_admission_crash.py) stop the process at each commit point and reopen the ledger.

Three alternating default runs per side on a 2-vCPU Ubuntu VM (ext4, Python 3.12). Each value is the median across five trials. The table lists the three run medians. All runs had zero errors and verified work.

Across the three runs per version, median gateway-added p50 fell from 22.2 to 11.3 ms and p99 from 35.3 to 21.5 ms. Witnessed commits per gateway request fell from 15 to 4.

| Metric | Before | After |
| --- | ---: | ---: |
| Commits per gateway request | 15 | 4 |
| Commits per ledger cycle | 4 | 3 |
| Gateway added p50 (ms) | 22.20, 22.60, 22.18 | 11.37, 11.18, 11.31 |
| Gateway added p99 (ms) | 35.33, 33.55, 39.69 | 21.46, 20.33, 23.01 |
| Reserve, dispatch, settle p50 (ms) | 2.52, 2.59, 2.66 | 2.17, 2.03, 1.69 |

`strace -f -c` for 26 gateway requests counted 1,202 `fsync`/`fdatasync` calls before and 344 after. For 101 ledger cycles it counted 1,239 before and 939 after. The remaining gateway overhead is mostly loopback HTTP handling, the count round trip, and four commits. Reserve, dispatch, settle p50 moved by less than its trial range, so treat that row as within noise.
