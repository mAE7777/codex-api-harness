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

## Ubuntu VM result

[Baseline JSON](baseline-ubuntu-x86_64-xeon.json): Ubuntu 22.04, x86_64 Intel Xeon, eight logical CPUs, ext4. The five trials used 100 timed cycles per ledger worker and 60 timed requests per HTTP side. All work checks passed with zero errors.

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
