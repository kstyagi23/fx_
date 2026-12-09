# Per-task measurements

CPU is local user + kernel time. Host-normalized percentages use 20 logical CPUs.
RAM is resident working set in MiB. Lower/upper values are sampled extrema including startup.
See [methodology](METHODOLOGY.md) for accounting, sampling, and review definitions.

## Harness plus tool processes

| Domain | Mode | Wall s | CPU s | Avg CPU, host % | Avg CPU, one core % | Peak interval CPU, host % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | Score / 10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 153.80 | 1.531 | 0.050 | 1.00 | 5.68 | 16.08 | 2.62 | 39.82 | 7.5 |
| Software engineering | swarm | 113.23 | 2.656 | 0.117 | 2.35 | 6.45 | 18.09 | 2.13 | 46.82 | 7.5 |
| Data analytics | standalone | 113.13 | 2.578 | 0.114 | 2.28 | 5.05 | 15.64 | 1.99 | 51.70 | 8 |
| Data analytics | swarm | 100.10 | 2.531 | 0.126 | 2.53 | 5.03 | 18.24 | 2.62 | 57.90 | 6.5 |
| Financial planning | standalone | 133.98 | 0.938 | 0.035 | 0.70 | 5.75 | 15.33 | 2.38 | 34.60 | 6.5 |
| Financial planning | swarm | 151.81 | 2.453 | 0.081 | 1.62 | 6.41 | 18.86 | 1.99 | 50.29 | 6.5 |
| Logistics optimization | standalone | 110.89 | 1.438 | 0.065 | 1.30 | 5.60 | 15.53 | 2.04 | 49.77 | 9 |
| Logistics optimization | swarm | 122.28 | 2.188 | 0.089 | 1.79 | 4.99 | 18.75 | 2.44 | 38.13 | 7 |
| Research synthesis | standalone | 164.20 | 1.812 | 0.055 | 1.10 | 5.68 | 15.33 | 2.35 | 35.67 | 7 |
| Research synthesis | swarm | 143.91 | 1.578 | 0.055 | 1.10 | 4.33 | 18.05 | 2.05 | 37.89 | 8.5 |

## Harness process only

| Domain | Mode | CPU s | Avg CPU, host % | Avg CPU, one core % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | OS peak RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 1.125 | 0.037 | 0.73 | 16.04 | 2.62 | 18.23 | 19.39 |
| Software engineering | swarm | 1.453 | 0.064 | 1.28 | 17.92 | 2.13 | 19.86 | 21.07 |
| Data analytics | standalone | 0.797 | 0.035 | 0.70 | 15.13 | 1.99 | 16.26 | 17.16 |
| Data analytics | swarm | 1.328 | 0.066 | 1.33 | 17.85 | 2.62 | 21.10 | 22.20 |
| Financial planning | standalone | 0.609 | 0.023 | 0.45 | 15.30 | 2.38 | 16.20 | 16.75 |
| Financial planning | swarm | 1.750 | 0.058 | 1.15 | 18.74 | 1.99 | 21.50 | 21.75 |
| Logistics optimization | standalone | 0.562 | 0.025 | 0.51 | 15.35 | 2.04 | 16.78 | 17.04 |
| Logistics optimization | swarm | 1.922 | 0.079 | 1.57 | 18.70 | 2.44 | 20.88 | 21.46 |
| Research synthesis | standalone | 1.234 | 0.038 | 0.75 | 15.28 | 2.35 | 17.52 | 18.52 |
| Research synthesis | swarm | 1.344 | 0.047 | 0.93 | 18.02 | 2.05 | 19.77 | 20.83 |

## Execution and usage

Provider-reported token totals include repeated context across requests. Cached input is a subset of input.
Charged admission tokens are recorded separately in JSON/CSV and are not a monetary bill.

| Domain | Mode | Agents | Completed children | Requests | Input tokens | Output tokens | Cache-read tokens | Tool calls / errors | Independent checks |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 1 | 0 | 34 | 310227 | 15121 | 225280 | 33 / 4 | 212 / 213 |
| Software engineering | swarm | 3 | 1 | 51 | 471161 | 25947 | 350464 | 52 / 10 | 213 / 213 |
| Data analytics | standalone | 1 | 0 | 15 | 159065 | 10031 | 134656 | 16 / 3 | 8 / 8 |
| Data analytics | swarm | 6 | 1 | 64 | 470540 | 24087 | 302592 | 90 / 16 | 7 / 8 |
| Financial planning | standalone | 1 | 0 | 13 | 118707 | 12306 | 74496 | 12 / 1 | 8 / 8 |
| Financial planning | swarm | 6 | 5 | 64 | 513726 | 35027 | 352000 | 71 / 13 | 8 / 8 |
| Logistics optimization | standalone | 1 | 0 | 13 | 121799 | 10071 | 99072 | 13 / 1 | 8 / 8 |
| Logistics optimization | swarm | 6 | 1 | 64 | 463747 | 44918 | 319232 | 74 / 12 | 7 / 8 |
| Research synthesis | standalone | 1 | 0 | 33 | 302287 | 12098 | 251392 | 36 / 4 | 14 / 15 |
| Research synthesis | swarm | 6 | 5 | 59 | 393431 | 25647 | 262912 | 86 / 12 | 15 / 15 |

## Sampling coverage

Job CPU includes processes that end between memory samples. Family peak commit is private memory, not RSS.

| Task | Samples | Median interval ms | Max interval ms | Processes accounted / sampled | Peak family private commit MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| software-standalone | 1403 | 109.61 | 112.95 | 17 / 11 | 22.48 |
| software-swarm | 1033 | 109.63 | 112.74 | 27 / 19 | 26.56 |
| analytics-standalone | 1032 | 109.69 | 112.57 | 43 / 27 | 29.13 |
| analytics-swarm | 913 | 109.72 | 113.29 | 25 / 19 | 34.30 |
| finance-standalone | 1221 | 109.75 | 124.90 | 12 / 8 | 19.37 |
| finance-swarm | 1384 | 109.67 | 112.85 | 26 / 20 | 29.21 |
| logistics-standalone | 1011 | 109.77 | 112.79 | 23 / 14 | 26.52 |
| logistics-swarm | 1115 | 109.71 | 115.21 | 8 / 7 | 22.49 |
| research-standalone | 1497 | 109.71 | 113.26 | 23 / 14 | 18.43 |
| research-swarm | 1313 | 109.61 | 114.41 | 10 / 8 | 20.66 |

## Mode totals and averages

CPU and RAM here are weighted by each task's wall time. Quality is the arithmetic mean of task scores.
These are aggregates of the observed runs, not estimates of repeated-run performance.

| Mode | Tasks | Total wall s | Total CPU s | Avg CPU, host % | Avg workload RAM MiB | Requests | Mean score / 10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| standalone | 5 | 675.99 | 8.297 | 0.061 | 15.58 | 108 | 7.60 |
| swarm | 5 | 631.33 | 11.406 | 0.090 | 18.42 | 302 | 7.20 |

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
