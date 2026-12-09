# Per-task measurements

CPU is local user + kernel time. Host-normalized percentages use 20 logical CPUs.
RAM is resident working set in MiB. Lower/upper values are sampled extrema including startup.
See [methodology](METHODOLOGY.md) for accounting, sampling, and review definitions.
Mode labels are requested modes. The execution table identifies runs that did not satisfy the delegation protocol.

## Harness plus tool processes

| Domain | Mode | Wall s | CPU s | Avg CPU, host % | Avg CPU, one core % | Peak interval CPU, host % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | Score / 10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 148.86 | 1.062 | 0.036 | 0.71 | 5.01 | 16.18 | 2.44 | 40.74 | 8 |
| Software engineering | swarm | 420.08 | 1.859 | 0.022 | 0.44 | 4.98 | 17.25 | 1.99 | 39.71 | 7 |
| Data analytics | standalone | 169.82 | 0.953 | 0.028 | 0.56 | 5.72 | 15.79 | 1.99 | 35.87 | 6.5 |
| Data analytics | swarm | 115.66 | 1.000 | 0.043 | 0.86 | 5.74 | 15.73 | 2.00 | 40.95 | 6 |
| Financial planning | standalone | 86.39 | 0.422 | 0.024 | 0.49 | 3.62 | 15.49 | 1.99 | 34.02 | 7 |
| Financial planning | swarm | 308.32 | 1.359 | 0.022 | 0.44 | 5.73 | 17.69 | 1.99 | 42.10 | 6 |
| Logistics optimization | standalone | 206.44 | 1.078 | 0.026 | 0.52 | 5.03 | 15.90 | 2.00 | 36.52 | 9.5 |
| Logistics optimization | swarm | 220.11 | 1.156 | 0.026 | 0.53 | 4.24 | 17.93 | 2.00 | 34.64 | 7 |
| Research synthesis | standalone | 420.10 | 2.031 | 0.024 | 0.48 | 5.10 | 16.99 | 1.99 | 35.48 | 6.5 |
| Research synthesis | swarm | 277.24 | 1.109 | 0.020 | 0.40 | 2.85 | 17.19 | 1.99 | 26.59 | 8 |

## Harness process only

| Domain | Mode | CPU s | Avg CPU, host % | Avg CPU, one core % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | OS peak RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | 0.688 | 0.023 | 0.46 | 16.14 | 2.44 | 17.11 | 17.84 |
| Software engineering | swarm | 1.391 | 0.017 | 0.33 | 17.23 | 1.99 | 18.57 | 19.48 |
| Data analytics | standalone | 0.625 | 0.018 | 0.37 | 15.76 | 1.99 | 16.69 | 17.11 |
| Data analytics | swarm | 0.531 | 0.023 | 0.46 | 15.65 | 2.00 | 16.16 | 16.86 |
| Financial planning | standalone | 0.297 | 0.017 | 0.34 | 15.46 | 1.99 | 16.07 | 16.71 |
| Financial planning | swarm | 0.969 | 0.016 | 0.31 | 17.68 | 1.99 | 19.00 | 20.07 |
| Logistics optimization | standalone | 0.750 | 0.018 | 0.36 | 15.87 | 2.00 | 17.21 | 18.15 |
| Logistics optimization | swarm | 0.797 | 0.018 | 0.36 | 17.91 | 2.00 | 18.77 | 19.68 |
| Research synthesis | standalone | 1.375 | 0.016 | 0.33 | 16.96 | 1.99 | 18.63 | 19.44 |
| Research synthesis | swarm | 1.047 | 0.019 | 0.38 | 17.19 | 1.99 | 19.66 | 20.30 |

## Execution and usage

Provider-reported token totals include repeated context across requests. Cached input is a subset of input.
Charged admission tokens are recorded separately in JSON/CSV and are not a monetary bill.

| Domain | Mode | Native status | Mode valid | Agents | Completed children | Requests | Input tokens | Output tokens | Cache-read tokens | Tool calls / errors | Independent checks |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Software engineering | standalone | completed | True | 1 | 0 | 17 | 161405 | 10209 | 9984 | 18 / 2 | 213 / 213 |
| Software engineering | swarm | paused | False | 3 | 1 | 35 | 246764 | 14006 | 21760 | 39 / 10 | 212 / 213 |
| Data analytics | standalone | completed | True | 1 | 0 | 18 | 181710 | 6948 | 10752 | 18 / 3 | 8 / 8 |
| Data analytics | swarm | completed | False | 1 | 0 | 10 | 95813 | 5548 | 7168 | 10 / 0 | 8 / 8 |
| Financial planning | standalone | completed | True | 1 | 0 | 8 | 79980 | 4554 | 5376 | 8 / 0 | 8 / 8 |
| Financial planning | swarm | completed | False | 3 | 0 | 42 | 331321 | 14016 | 30720 | 45 / 12 | 8 / 8 |
| Logistics optimization | standalone | completed | True | 1 | 0 | 21 | 198687 | 6300 | 13056 | 21 / 4 | 8 / 8 |
| Logistics optimization | swarm | completed | False | 3 | 1 | 35 | 258476 | 12944 | 28928 | 47 / 14 | 8 / 8 |
| Research synthesis | standalone | paused | True | 1 | 0 | 35 | 364465 | 20048 | 21504 | 41 / 2 | 14 / 15 |
| Research synthesis | swarm | completed | True | 3 | 2 | 46 | 351540 | 14015 | 34560 | 62 / 19 | 15 / 15 |

## Sampling coverage

Job CPU includes processes that end between memory samples. Family peak commit is private memory, not RSS.

| Task | Samples | Median interval ms | Max interval ms | Processes accounted / sampled | Peak family private commit MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| software-standalone | 1358 | 109.67 | 113.38 | 12 / 9 | 25.26 |
| software-swarm | 3829 | 109.72 | 113.50 | 15 / 11 | 30.84 |
| analytics-standalone | 1550 | 109.58 | 112.82 | 9 / 6 | 18.80 |
| analytics-swarm | 1054 | 109.80 | 112.93 | 18 / 12 | 19.11 |
| finance-standalone | 788 | 109.77 | 112.85 | 6 / 4 | 17.09 |
| finance-swarm | 2811 | 109.69 | 123.96 | 14 / 9 | 21.79 |
| logistics-standalone | 1884 | 109.60 | 112.71 | 10 / 7 | 18.09 |
| logistics-swarm | 2007 | 109.70 | 113.37 | 14 / 10 | 20.69 |
| research-standalone | 3836 | 109.49 | 112.69 | 25 / 20 | 18.78 |
| research-swarm | 2528 | 109.67 | 115.90 | 4 / 3 | 19.34 |

## Mode totals and averages

CPU and RAM here are weighted by each task's wall time. Quality is the arithmetic mean of task scores.
These are aggregates of the observed runs, not estimates of repeated-run performance.
They include paused and mode-noncompliant attempts; a nominal swarm-group average is not a clean swarm-performance estimate.

| Mode | Tasks | Total wall s | Total CPU s | Avg CPU, host % | Avg workload RAM MiB | Requests | Mean score / 10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| standalone | 5 | 1031.60 | 5.547 | 0.027 | 16.33 | 99 | 7.50 |
| swarm | 5 | 1341.41 | 6.484 | 0.024 | 17.32 | 168 | 6.80 |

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
