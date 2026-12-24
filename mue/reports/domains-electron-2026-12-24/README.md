# μe 0.3.0 — `electron` five-domain evaluation

**All ten attempts were run. Eight roots completed, but none of the five
requested swarms completed the required specialist reviews.** All five
standalone tasks completed; analytics and finance swarms paused at the token
admission limit. Every attempt's preserved artifacts passed its original
automated checks, including the two paused attempts; that is not proof of
finished delivery or correct prose.

`electron` is the provider's configured alias, not a verified underlying model
identity. This uses the same μe executable, prompts, input fixtures, tools,
contracts and effective context cap as the preceding 0.3.0 evaluation. The
provider endpoint and host software changed. There is one attempt per cell.

[Measurements](MEASUREMENTS.md) · [Personal reviews](REVIEWS.md) ·
[Methodology](METHODOLOGY.md) · [CSV](summary.csv) ·
[Comparison](comparison.json) · [Probes](review-probes.json) · [Audit](audit.json)

## Results

CPU is the average share of the 20-logical-CPU host used by the harness and tool
processes. RAM is sampled combined resident working set in MiB; the lower and
upper values include startup. Remote inference is not included.

| Domain | Mode | Outcome | Avg CPU % | Avg RAM MiB | Min RAM MiB | Max RAM MiB | Score / 10 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Software | Standalone | Completed | 0.420 | 18.94 | 2.65 | 55.93 | **9.5** |
| Software | Swarm | Root completed; 0/2 reviewers | 0.207 | 21.41 | 3.51 | 60.51 | **8.5** |
| Analytics | Standalone | Completed | 0.458 | 19.45 | 2.89 | 63.73 | **8.5** |
| Analytics | Swarm | Paused; 1/2 reviewers | 0.123 | 22.05 | 2.30 | 51.25 | **5.5** |
| Finance | Standalone | Completed | 0.261 | 19.23 | 2.90 | 46.89 | **7.5** |
| Finance | Swarm | Paused; 0/2 reviewers | 0.234 | 21.09 | 3.20 | 49.27 | **6.5** |
| Logistics | Standalone | Completed | 0.427 | 18.57 | 5.11 | 43.73 | **8.5** |
| Logistics | Swarm | Root completed; 1/2 reviewers | 0.179 | 20.11 | 5.04 | 47.73 | **8.0** |
| Research | Standalone | Completed | 0.202 | 18.08 | 4.00 | 41.43 | **8.5** |
| Research | Swarm | Root completed; 0/4 reviewers | 0.158 | 20.30 | 3.54 | 45.98 | **7.5** |

All swarm rows are **mode-invalid**. Eight children exhausted their 12-request
allowances; two additional research reviewers were stopped by the finalization
reserve. The paused analytics and finance roots did not issue final responses
and have native verification pending. No attempt was replaced or resumed.

## Comparison with the previous 0.3.0 run

| Metric | Previous | `electron` |
| --- | ---: | ---: |
| Native root completions | 8/10 | 8/10 |
| Completed in required mode | 5/10 | 5/10 |
| Standalone completions | 4/5 | 5/5 |
| Completed, compliant swarms | 1/5 | 0/5 |
| Attempts passing all original offline checks | 8/10 | 10/10 |
| Mean personal score, standalone | 7.5 | 8.5 |
| Mean personal score, requested swarm group | 6.8 | 7.2 |
| Model requests | 267 | 316 |
| Sum of task wall time | 39.6 min | 23.1 min |
| Total local CPU time | 12.03 s | 58.50 s |
| Wall-weighted local RAM | 16.89 MiB | 20.73 MiB |
| Largest sampled family RSS | 42.10 MiB | 63.73 MiB |
| Provider-reported cached-input share | 8.1% of reported input | Not reported |

The earlier scores were assigned by a different reviewer, and the newer review
uses additional probes; the previous scores were not revised. Wall time,
resources and token counts also depend on provider behavior, host software,
task outcomes and output length. These single observations do not establish a
model-only effect or a valid swarm-versus-standalone speed or quality advantage.
Provider cache-read data for `electron` is missing, **not zero**.

## What the checks missed

- The previous standalone invoice tuple defect and swarm routing tie-break
  defect did not recur in the corresponding new outputs.
- The new finance standalone CLI rejects an otherwise valid 11,064-bps sales
  multiplier; the analytics swarm CLI changes its fixed reporting window when
  an extra FX date is supplied.
- Reordering the same vehicles makes the new logistics standalone emit V2
  before V1; the previous standalone has the same defect. Moving DEPOT and
  its matrix row/column together breaks the new logistics swarm planner.
- Both analytics briefs and both finance board notes contain factual or
  interpretive errors despite correct checked tables. The research deliverables
  also contain unsupported inferential claims.
- `calculate` rejected 42 of 85 recorded calls. These tool errors and the
  incomplete reviewers are execution observations, not isolated causes of
  the outcomes.

The independent review documents the specific deductions and evidence for each
score. The resource audit reconciled **12,270** raw samples, with no
observer-forced timeout or tool process left active at root exit.

## Validation

All eight reporting tests pass. The current checkout also passes Rust
formatting, Clippy, workspace tests and a release build; it is not the
historical executable used for the measured attempts. Its executable/C suite
passed 83 of 85 tests on the first run. Two Git-publication tests failed, then
both passed in an isolated rerun; the cause is unconfirmed. The optional TLA+
check did not run because the downloaded TLC jar did not match the project's
pinned checksum; no unverified jar was executed.
