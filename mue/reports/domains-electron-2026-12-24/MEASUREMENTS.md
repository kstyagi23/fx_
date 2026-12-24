# Per-task measurements

CPU is local user + kernel time. Host-normalized percentages use 20 logical CPUs.
RAM is resident working set in MiB. Lower/upper values are sampled extrema including startup.
See [methodology](METHODOLOGY.md) for accounting, sampling, and review definitions.
Mode labels are requested modes. The execution table identifies runs that did not satisfy the delegation protocol.

## Harness plus tool processes

| Domain | Mode | Wall s | CPU s | Avg CPU, host % | Avg CPU, one core % | Peak interval CPU, host % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | Score / 10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 64.21 | 5.391 | 0.420 | 8.39 | 8.63 | 18.94 | 2.65 | 55.93 | 9.5 |
| Software engineering | swarm | 239.13 | 9.891 | 0.207 | 4.14 | 7.22 | 21.41 | 3.51 | 60.51 | 8.5 |
| Data analytics | standalone | 74.09 | 6.781 | 0.458 | 9.15 | 9.03 | 19.45 | 2.89 | 63.73 | 8.5 |
| Data analytics | swarm | 312.54 | 7.719 | 0.123 | 2.47 | 7.18 | 22.05 | 2.30 | 51.25 | 5.5 |
| Financial planning | standalone | 69.34 | 3.625 | 0.261 | 5.23 | 5.72 | 19.23 | 2.90 | 46.89 | 7.5 |
| Financial planning | swarm | 190.69 | 8.938 | 0.234 | 4.69 | 5.21 | 21.09 | 3.20 | 49.27 | 6.5 |
| Logistics optimization | standalone | 27.98 | 2.391 | 0.427 | 8.54 | 5.04 | 18.57 | 5.11 | 43.73 | 8.5 |
| Logistics optimization | swarm | 165.98 | 5.938 | 0.179 | 3.58 | 5.04 | 20.11 | 5.04 | 47.73 | 8 |
| Research synthesis | standalone | 28.17 | 1.141 | 0.202 | 4.05 | 5.06 | 18.08 | 4.00 | 41.43 | 8.5 |
| Research synthesis | swarm | 211.47 | 6.688 | 0.158 | 3.16 | 5.67 | 20.30 | 3.54 | 45.98 | 7.5 |

## Harness process only

| Domain | Mode | CPU s | Avg CPU, host % | Avg CPU, one core % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | OS peak RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 3.703 | 0.288 | 5.77 | 18.24 | 2.65 | 21.05 | 21.34 |
| Software engineering | swarm | 7.984 | 0.167 | 3.34 | 21.21 | 3.51 | 23.80 | 24.08 |
| Data analytics | standalone | 4.406 | 0.297 | 5.95 | 18.51 | 2.89 | 20.07 | 20.30 |
| Data analytics | swarm | 6.422 | 0.103 | 2.05 | 21.95 | 2.30 | 23.45 | 24.33 |
| Financial planning | standalone | 2.688 | 0.194 | 3.88 | 18.79 | 2.90 | 20.14 | 21.54 |
| Financial planning | swarm | 6.688 | 0.175 | 3.51 | 20.60 | 3.20 | 22.03 | 22.82 |
| Logistics optimization | standalone | 1.594 | 0.285 | 5.70 | 17.88 | 5.11 | 19.11 | 19.41 |
| Logistics optimization | swarm | 4.781 | 0.144 | 2.88 | 19.88 | 5.04 | 21.50 | 22.65 |
| Research synthesis | standalone | 0.859 | 0.153 | 3.05 | 17.84 | 4.00 | 18.91 | 19.46 |
| Research synthesis | swarm | 6.281 | 0.149 | 2.97 | 20.26 | 3.54 | 23.05 | 23.05 |

## Execution and usage

Provider-reported token totals include repeated context across requests. Cached input is a subset of input.
`Not reported` means unknown, not zero; totals cover available usage records and may be partial.
Charged admission tokens are recorded separately in JSON/CSV and are not a monetary bill.

| Domain | Mode | Native status | Mode valid | Agents | Completed children | Requests | Input tokens | Output tokens | Cache-read tokens | Tool calls / errors | Independent checks |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | completed | True | 1 | 0 | 20 | 197478 | 17760 | not reported | 22 / 1 | 213 / 213 |
| Software engineering | swarm | completed | False | 3 | 0 | 46 | 396532 | 86463 | not reported | 42 / 7 | 213 / 213 |
| Data analytics | standalone | completed | True | 1 | 0 | 20 | 249818 | 16957 | not reported | 20 / 0 | 8 / 8 |
| Data analytics | swarm | paused | False | 3 | 1 | 51 | 508951 | 70226 | not reported | 66 / 9 | 8 / 8 |
| Financial planning | standalone | completed | True | 1 | 0 | 17 | 172014 | 20170 | not reported | 18 / 1 | 8 / 8 |
| Financial planning | swarm | paused | False | 3 | 0 | 51 | 510271 | 79045 | not reported | 65 / 12 | 8 / 8 |
| Logistics optimization | standalone | completed | True | 1 | 0 | 9 | 79526 | 6287 | not reported | 9 / 0 | 8 / 8 |
| Logistics optimization | swarm | completed | False | 3 | 1 | 35 | 335695 | 57059 | not reported | 39 / 3 | 8 / 8 |
| Research synthesis | standalone | completed | True | 1 | 0 | 10 | 86227 | 6267 | not reported | 14 / 1 | 15 / 15 |
| Research synthesis | swarm | completed | False | 5 | 0 | 57 | 488710 | 74174 | not reported | 94 / 17 | 15 / 15 |

## Sampling coverage

Job CPU includes processes that end between memory samples. Family peak commit is private memory, not RSS.

| Task | Samples | Median interval ms | Max interval ms | Processes accounted / sampled | Peak family private commit MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| software-standalone | 587 | 109.22 | 143.57 | 10 / 10 | 32.69 |
| software-swarm | 2191 | 109.05 | 132.91 | 18 / 16 | 36.60 |
| analytics-standalone | 673 | 109.32 | 172.35 | 28 / 25 | 36.09 |
| analytics-swarm | 2858 | 109.30 | 128.16 | 17 / 16 | 29.37 |
| finance-standalone | 610 | 109.35 | 354.56 | 9 / 9 | 26.96 |
| finance-swarm | 1517 | 120.74 | 325.02 | 20 / 20 | 29.57 |
| logistics-standalone | 254 | 109.07 | 227.40 | 8 / 8 | 23.74 |
| logistics-swarm | 1473 | 109.39 | 252.63 | 10 / 10 | 27.43 |
| research-standalone | 258 | 108.96 | 125.05 | 4 / 4 | 23.25 |
| research-swarm | 1849 | 109.37 | 342.79 | 5 / 5 | 25.10 |

## Mode totals and averages

CPU and RAM here are weighted by each task's wall time. Quality is the arithmetic mean of task scores.
These are aggregates of the observed runs, not estimates of repeated-run performance.
They include paused and mode-noncompliant attempts; a nominal swarm-group average is not a clean swarm-performance estimate.

| Mode | Tasks | Total wall s | Total CPU s | Avg CPU, host % | Avg workload RAM MiB | Requests | Mean score / 10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| standalone | 5 | 263.80 | 19.328 | 0.366 | 19.03 | 76 | 8.50 |
| swarm | 5 | 1119.81 | 39.172 | 0.175 | 21.13 | 240 | 7.20 |

## Raw task evidence

- **software-standalone**: [resources](tasks/software-standalone/resources.json) · [timeline CSV](tasks/software-standalone/resources.csv) · [artifacts](tasks/software-standalone/artifacts/) · [checks](tasks/software-standalone/checks.json) · [agents](tasks/software-standalone/agents.json)
- **software-swarm**: [resources](tasks/software-swarm/resources.json) · [timeline CSV](tasks/software-swarm/resources.csv) · [artifacts](tasks/software-swarm/artifacts/) · [checks](tasks/software-swarm/checks.json) · [agents](tasks/software-swarm/agents.json)
- **analytics-standalone**: [resources](tasks/analytics-standalone/resources.json) · [timeline CSV](tasks/analytics-standalone/resources.csv) · [artifacts](tasks/analytics-standalone/artifacts/) · [checks](tasks/analytics-standalone/checks.json) · [agents](tasks/analytics-standalone/agents.json)
- **analytics-swarm**: [resources](tasks/analytics-swarm/resources.json) · [timeline CSV](tasks/analytics-swarm/resources.csv) · [artifacts](tasks/analytics-swarm/artifacts/) · [checks](tasks/analytics-swarm/checks.json) · [agents](tasks/analytics-swarm/agents.json)
- **finance-standalone**: [resources](tasks/finance-standalone/resources.json) · [timeline CSV](tasks/finance-standalone/resources.csv) · [artifacts](tasks/finance-standalone/artifacts/) · [checks](tasks/finance-standalone/checks.json) · [agents](tasks/finance-standalone/agents.json)
- **finance-swarm**: [resources](tasks/finance-swarm/resources.json) · [timeline CSV](tasks/finance-swarm/resources.csv) · [artifacts](tasks/finance-swarm/artifacts/) · [checks](tasks/finance-swarm/checks.json) · [agents](tasks/finance-swarm/agents.json)
- **logistics-standalone**: [resources](tasks/logistics-standalone/resources.json) · [timeline CSV](tasks/logistics-standalone/resources.csv) · [artifacts](tasks/logistics-standalone/artifacts/) · [checks](tasks/logistics-standalone/checks.json) · [agents](tasks/logistics-standalone/agents.json)
- **logistics-swarm**: [resources](tasks/logistics-swarm/resources.json) · [timeline CSV](tasks/logistics-swarm/resources.csv) · [artifacts](tasks/logistics-swarm/artifacts/) · [checks](tasks/logistics-swarm/checks.json) · [agents](tasks/logistics-swarm/agents.json)
- **research-standalone**: [resources](tasks/research-standalone/resources.json) · [timeline CSV](tasks/research-standalone/resources.csv) · [artifacts](tasks/research-standalone/artifacts/) · [checks](tasks/research-standalone/checks.json) · [agents](tasks/research-standalone/agents.json)
- **research-swarm**: [resources](tasks/research-swarm/resources.json) · [timeline CSV](tasks/research-swarm/resources.csv) · [artifacts](tasks/research-swarm/artifacts/) · [checks](tasks/research-swarm/checks.json) · [agents](tasks/research-swarm/agents.json)
