# μe 0.3.0 — repeat of the five-domain evaluation

**All ten planned attempts were run and reviewed. Native completion improved
from 4/10 to 8/10, but strict workflow-compliant completion improved only from
4/10 to 5/10.** Reliability and output quality are not fully resolved.

The same scenario inputs, task prompts, model deployment, global budgets, and
measurement method were used. Version 0.3 adds its native calculator and pinned
artifact/invariant checks, soft step extensions, and coordination policies.
These configuration differences are recorded in [METHODOLOGY.md](METHODOLOGY.md).

[Measurements](MEASUREMENTS.md) · [Personal reviews](REVIEWS.md) ·
[CSV](summary.csv) · [Comparison JSON](comparison.json) · [Audit](audit.json)

## Per-task results

CPU is the wall-averaged share of the 20-logical-CPU Windows host used by
the harness and its tool processes. RAM is combined resident working set in
MiB, with sampled positive extrema including startup. Remote model-serving
hardware is outside these figures.

| Domain | Requested mode | Actual outcome | Avg CPU % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | Score / 10 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Software engineering | Standalone | Completed | 0.036 | 16.18 | 2.44 | 40.74 | **8.0** |
| Software engineering | Swarm | Deadline; one reviewer failed | 0.022 | 17.25 | 1.99 | 39.71 | **7.0** |
| Data analytics | Standalone | Completed | 0.028 | 15.79 | 1.99 | 35.87 | **6.5** |
| Data analytics | Swarm | Completed with only one agent | 0.043 | 15.73 | 2.00 | 40.95 | **6.0** |
| Financial planning | Standalone | Completed | 0.024 | 15.49 | 1.99 | 34.02 | **7.0** |
| Financial planning | Swarm | Root completed; both reviewers failed | 0.022 | 17.69 | 1.99 | 42.10 | **6.0** |
| Logistics optimization | Standalone | Completed | 0.026 | 15.90 | 2.00 | 36.52 | **9.5** |
| Logistics optimization | Swarm | Root completed; one reviewer failed | 0.026 | 17.93 | 2.00 | 34.64 | **7.0** |
| Research synthesis | Standalone | Deadline; report over length | 0.024 | 16.99 | 1.99 | 35.48 | **6.5** |
| Research synthesis | Swarm | Root and both reviewers completed | 0.020 | 17.19 | 1.99 | 26.59 | **8.0** |

The analytics “swarm” entry did **not** execute a swarm: the model ignored the
mandatory delegation instruction. Its resource figures describe a solo run.
Finance and logistics had completed root outputs despite incomplete specialist
reviews. Only **research satisfied the full two-completed-reviewer swarm rule**.
No unsuccessful attempt was replaced, manually repaired, or resumed for scoring.

## Comparison with 0.2.0

| Metric | 0.2.0 | 0.3.0 |
| --- | ---: | ---: |
| Native completed status | 4/10 | **8/10** |
| Completed + required mode/delegation protocol | 4/10 | **5/10** |
| Standalone completions | 3/5 | **4/5** |
| Complete, protocol-compliant swarms | 1/5 | **1/5** |
| All original offline artifact checks passed | 6/10 | **8/10** |
| Mean personal score, standalone | 7.6 | **7.5** |
| Mean personal score, requested swarm group | 7.2 | **6.8** |
| Model requests | 410 | **267** |
| Sum of task wall time | 21.8 min | **39.6 min** |
| Total local CPU time | 19.703 s | **12.031 s** |
| Largest sampled process-family RSS | 57.90 MiB | **42.10 MiB** |
| Provider-reported cached-input share | 71.3% | **8.1%** |

Mode-group resource averages, weighted by each task's wall time:

| Requested mode | Avg CPU, host % | Avg RAM MiB | Mean score / 10 |
| --- | ---: | ---: | ---: |
| Standalone | 0.027 | 16.33 | 7.5 |
| Swarm, including noncompliant attempts | 0.024 | 17.32 | 6.8 |

There are no fully completed, protocol-compliant two-mode pairs in this batch.
These aggregates describe observed attempts; they do not establish a clean
swarm speed, memory, or quality advantage.

## What improved

- The software standalone run delivered its notes and final answer using
  **17 requests instead of 34**.
- Quoted `python -c` and quoted `findstr` commands now work in recorded live
  executions; the previous Windows quoting defect is not reproduced.
- Native arithmetic successfully verifies large integer/decimal calculations.
  Source hashes and declared accounting identities are recorded by `task_check`.
- Retry events show recovery from seven interrupted or idle-timeout model
  requests. Both deadline-stopped runs retain checkpoints and partial artifacts.
- Local memory remained low. All ten observations passed the resource audit:
  **21,645 raw samples reconciled**, with no observer-forced kill or orphan
  tool process at root exit.

## What still failed or regressed

### 1. Swarm coordination remains unreliable

One requested swarm used no children. Four specialists across the other
noncompliant swarms reached the **12-request child allowance**. Root completion
does not establish that the mandatory reviews happened. The default allowance
and the mandatory-delegation test behavior need further work.

### 2. Calculator interface friction

There were **59 rejected calls out of 118 `calculate` calls**. The errors
largely concern argument/expression formatting. Adding an exact engine did not
make this model use its interface reliably; its schema and feedback need to be
more model-friendly. Overall tool errors were 66: calculator 59, shell 4, patch 3.

### 3. Cache-hostile budget guidance

Inspection of saved request records shows **one fixed root instruction hash per
baseline task**, versus a different root instruction hash for every normal
0.3 request record. The newly injected remaining-budget guidance changes the
instruction prefix each turn.

That is hostile to prefix caching. Reported cached input fell from **71.3% to
8.1%**, and reported uncached input rose from **952,594 to 2,086,353 tokens**,
despite fewer requests and fewer total reported input tokens. The records
support this as a harness-side cache regression. The timing comparison also
includes provider interruptions and deadline effects, so it does not isolate
cache changes as the sole cause of increased wall time.

### 4. Numerical acceptance still misses prose errors

Both analytics pipelines compute correct JSON, but their briefs still misstate
channel rankings and individual-event facts. The standalone brief contains
multiple dollar/cent conversion errors. Both finance engines produce exact
forecasts, but board recommendations and arithmetic explanations contain
errors. Research gets the primary verdicts right while misdescribing some
confidence intervals and study designs.

The native acceptance receipts verify their declared checks. They do not
certify every sentence written around those results.

### 5. Additional functional defects found by direct review

Two post-measurement probes were applied to **both** versions' preserved
artifacts:

- **Software standalone:** 0.3's generated calculator accepts tuples, violating
  the explicit list-only contract. The JSON-driven test transport did not cover
  Python tuples. The baseline implementation rejects them correctly.
- **Logistics swarm:** 0.3's generated planner resolves ties by node-array index,
  not customer label. Reversing node order in an otherwise tied two-customer
  instance produces the wrong sequence. The baseline planner passes this probe.

The probes are preserved in [review-probes.json](review-probes.json); they do
not overwrite the original primary-check results or scored output files.

## Personal conclusion

**The changes improved delivery and local CPU consumption, but the rerun does
not support calling the overall reliability problem solved.** Standalone
logistics was the strongest result at **9.5/10**. Research was the only complete,
compliant swarm at **8/10**. The principal remaining issues are cache stability,
calculator usability, reviewer completion, and factual consistency of prose.

Scores follow the same rubric as before: correctness 4, completeness 2,
evidence/verification 2, clarity/judgment 2. See [REVIEWS.md](REVIEWS.md) for
the reasons and artifact links for every task.

## Reproducibility

- Harness source: `92a96c9`, μe 0.3.0.
- Executable SHA-256:
  `a2552329cab4ec336021a025836668423493a6fdf312df3d883c586c876de67f`.
- Model: `deepseek-v4.1-flash-1017`, same configured deployment/default
  reasoning and temperature settings.
- Same task prompts and input hashes are checked in [comparison.json](comparison.json).
- Windows native execution, one attempt per cell. This is a functional
  before/after observation, not a repeated statistical experiment.
- Per-task traces, artifacts, native verification receipts, agent outcomes,
  CPU/RAM timelines, and memory plots are under `tasks/`.
