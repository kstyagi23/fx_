# μe 0.2.0 native measurements

Measured on this Windows x64 device using local scripted providers, three
repetitions per workload, and 20 ms process sampling.

- Executable: 11,096,576 bytes (about 10.58 MiB).
- SHA-256: `68e9b36514be837a82263c891fcb6758b195a2231e5c5d8f25afe1aa75ffced6`.
- Median process startup/version response: 17.98 ms over seven starts.
- Successful workload trials: **9/9**.

| Workload | Model requests | Median wall time | Median sampled peak RSS |
| --- | ---: | ---: | ---: |
| Supervised solo, memory-only | 1 | 37.46 ms | 9.23 MiB |
| Four-level swarm, memory-only | 11 | 63.62 ms | 10.22 MiB |
| Durable run with 64 dormant native timers | 1 | 2,212.52 ms | 11.91 MiB |

The dormant workload deliberately waits two seconds. Its measured idle window
consumed no additional model requests, and CPU change was below the OS counter
resolution in all three trials.

These are synthetic local-provider measurements, not live-model latency or
quality evaluations. Sampled peaks can miss short-lived allocations, especially
in the sub-100 ms workloads. CPU counters quantize short work; zero does not
prove that no instructions ran. SQLite and native coordination are included
where the workload uses them.

Raw samples, versions, trial validation, and startup timings are in
[results.json](results.json). Reproduce with a fresh output path:

```sh
python scripts/measure.py --output reports/new-measurement/results.json
```
