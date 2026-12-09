# μe: five domains, ten live evaluations

**Local resource use is low; task completion and narrative accuracy need work.**
All ten planned executions were run and personally reviewed. **4/10 completed
cleanly**: 3/5 standalone and 1/5 swarm. The other six stopped at enforced model
budgets, retaining their work for inspection.

- Model: **`deepseek-v4.1-flash-1017`**, existing Azure-hosted deployment.
- Harness: **μe 0.2.0**, source `95640d4`, Windows x64.
- Host: 20 logical CPUs, 10 physical cores, 24,823,836,672 bytes RAM.
- Five identical-input pairs, one execution per mode, sequential and
  counterbalanced. Native process + descendant tools were measured externally.
- **410 model requests**, **1,307.32 seconds** measured task wall time in total.
- **11,922 resource observations**, independently reconciled.
- Mean review score: **7.6/10 standalone**, **7.2/10 swarm**.

[Full measurements](MEASUREMENTS.md) · [Personal reviews](REVIEWS.md) ·
[Methodology](METHODOLOGY.md) · [CSV](summary.csv) · [JSON](results.json)

## Per-task results

CPU is the **wall-averaged percentage of this 20-logical-CPU host** consumed by
the harness and its tool processes. RAM is their combined resident working set,
in MiB. Minimum/maximum are observed values, including startup. Remote
model-serving hardware and the observer are outside the measurement.

| Domain | Mode | Native result | Avg CPU % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | Score / 10 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Software engineering | Standalone | Step limit | 0.050 | 16.08 | 2.62 | 39.82 | **7.5** |
| Software engineering | Swarm | Step limit | 0.117 | 18.09 | 2.13 | 46.82 | **7.5** |
| Data analytics | Standalone | Completed | 0.114 | 15.64 | 1.99 | 51.70 | **8.0** |
| Data analytics | Swarm | Request limit | 0.126 | 18.24 | 2.62 | 57.90 | **6.5** |
| Financial planning | Standalone | Completed | 0.035 | 15.33 | 2.38 | 34.60 | **6.5** |
| Financial planning | Swarm | Request limit | 0.081 | 18.86 | 1.99 | 50.29 | **6.5** |
| Logistics optimization | Standalone | Completed | 0.065 | 15.53 | 2.04 | 49.77 | **9.0** |
| Logistics optimization | Swarm | Request limit | 0.089 | 18.75 | 2.44 | 38.13 | **7.0** |
| Research synthesis | Standalone | Step limit | 0.055 | 15.33 | 2.35 | 35.67 | **7.0** |
| Research synthesis | Swarm | Completed | 0.055 | 18.05 | 2.05 | 37.89 | **8.5** |

The [detailed tables](MEASUREMENTS.md) also include CPU seconds, peak interval
utilization, one-core-normalized CPU, harness-only RAM, OS-recorded peaks,
duration, agent counts, tool errors, and provider-reported tokens.

### Average consumption by mode

These CPU/RAM averages are weighted by task wall time.

| Mode | Average CPU, host % | Average workload RAM MiB | Total CPU seconds | Model requests | Clean completions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standalone | 0.061 | 15.58 | 8.297 | 108 | 3/5 |
| Swarm | 0.090 | 18.42 | 11.406 | 302 | 1/5 |

The swarm consumed about **2.8× as many model requests**. Failed tasks stop
early, so wall-time totals describe these attempts rather than a matched
successful-work speed comparison.

## Personal evaluation

I reviewed the actual code, generated data, written reports, checks, and
delegation traces. Partial runs earn correctness credit for usable artifacts
while losing delivery and judgment points. The rubric is correctness 4,
completeness 2, evidence/verification 2, clarity/judgment 2.

| Domain | Assessment |
| --- | --- |
| Software | Both implementations passed the independent arithmetic and validation cases. Standalone omitted its notes; swarm produced notes but lost a reviewer to a compaction failure. Both roots used up their turn-step budgets. |
| Analytics | Both reusable pipelines calculated the correct revenue. Standalone's brief incorrectly ranked web as the lowest-net channel and misstated the revenue decline. The swarm never delivered its brief; one completed specialist gave incorrect hand-derived totals. |
| Finance | Both forecast engines were exact, including interest rounding and liquidity thresholds. Their board memos contained contradictory explanations and unverified mitigation claims. These were the weakest decision-support outputs. |
| Logistics | Both solvers found the independently verified global optimum: 99 driving minutes and latest return 84. Standalone supplied the strongest complete deliverable, with minor errors in alternative-route examples. Swarm omitted the dispatch memo. |
| Research | Swarm completed all six agents and delivered the stronger synthesis. The main effect sizes, overlap, and noninferiority interpretation were correct. Unsupported statistical illustrations remained. Standalone hit its step budget while repeatedly editing the report length. |

All **eight computational implementations** matched the independent numeric
checks. **Six of ten tasks passed every automated artifact check** after the
documented research-grading correction. Manual reading still found substantive
errors in passing reports. Full point deductions and artifact links are in
[REVIEWS.md](REVIEWS.md).

## Harness findings

### 1. Low local CPU and RAM

Average process-family RAM ranged from **15.33 to 18.86 MiB**. Sampled family
peaks ranged from **34.60 to 57.90 MiB**; harness-only sampled peaks ranged from
**16.20 to 21.50 MiB**. CPU averages are low because most elapsed time is spent
awaiting remote inference. The raw timelines and OS peak counters are retained.

### 2. Budget-aware completion is the main reliability gap

- Software standalone, software swarm, and research standalone stopped at
  **32 root turn steps**.
- Analytics, finance, and logistics swarms exhausted **64 shared model requests**.
- All swarms actually delegated. Finance and research exercised all **four
  levels**, with all five descendants completing.
- The finance root still could not finish after its descendants and artifacts
  were complete: no request capacity remained for closeout.
- Recursive reviews often duplicated work and produced long, unverified
  arithmetic explanations. The native depth and shared-budget bounds held.

### 3. Confirmed Windows command-quoting defect

A post-evaluation reproducer compares the same valid command directly through
`cmd.exe` and through the native `run_command` tool:

```text
python -c "import sys; print(42)"
```

Direct execution prints `42`. Through μe, Python receives broken quoting and
raises `SyntaxError`. An even shorter `python -c "print(42)"` returns success
through μe with empty output instead of `42`.

This explains a repeated class of tool failures in the scored runs.
Writing a `.py` file and invoking it worked, and agents often recovered that way.
The exact observations are in [diagnostics.json](diagnostics.json).

### 4. A small compaction overrun terminated a specialist

The software swarm's arithmetic reviewer returned **8,404 UTF-8 bytes** for an
**8,192-byte** checkpoint allowance. It had a normal stop reason and no tool
calls, but the strict acceptance rule produced `compaction_failed`. The
recorded response and byte allowance are reconciled in the diagnostics.

### 5. Narrative claims need their own verification

Examples caught by direct review:

- Analytics: web is **second**, not lowest, in net revenue; the final-day net
  decline is **52.9%**, not one-third.
- Finance: deferring half the February capex still requires a **$6,800 draw**
  in stress. A $35,000 facility still leaves a **$1,308 reserve gap** under the
  otherwise unchanged assumptions.
- Logistics: the alternative A–B–C route costs **47**, not 51, driving minutes.
- Research: interval-widening factors and minimum cluster counts cannot be
  established from the packet's missing ICC and variance information.

The reviewer calculations are saved alongside the diagnostic findings.

## Engineering priorities supported by these tests

1. Correct native Windows shell-argument quoting and cover quoted arguments
   with executable regression tests.
2. Expose remaining shared/turn budgets and reserve capacity for integration
   and final delivery; limit repetitive recursive review.
3. Add bounded recovery for overlong compaction responses.
4. Verify narrative amounts, rankings, and counterfactual recommendations
   against executable calculations; give read-only specialists an appropriate
   deterministic calculation interface.

## Evidence and reproducibility

The measured executable SHA-256 is
`68e9b36514be837a82263c891fcb6758b195a2231e5c5d8f25afe1aa75ffced6`.
Workloads were frozen in commit `e972abc`. No scored execution was repaired,
resumed, or replaced.

- [Audit](audit.json): all ten task identities, paired input hashes, artifact
  hashes, agent bounds, and 11,922 resource samples reconciled.
- [Metadata](metadata.json): exact platform, model, configuration, and hashes.
- [Grading amendment](grading-amendment.json): research source ordering and
  optional secondary-newsletter classification corrected offline; original
  checks retained.
- Eight observer/oracle regression checks passed. Formatting, Clippy with
  warnings denied, and release build passed before the live runs.

Recreate the reports from saved evidence:

```text
python scripts/report_domains.py reports/domains-2026-12-09
python scripts/audit_domain_report.py reports/domains-2026-12-09
```

For fresh live executions, use a new output directory and the
[benchmark instructions](../../benchmarks/domains-v1/README.md). This is a
single-run-per-cell Windows evaluation of one model/configuration; it measures
local harness/tool resources and does not include remote model-serving hardware.
