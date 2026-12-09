# Four-Day Week: Evidence Audit

**Recommendation: pilot, with staged continuation gates.** Rollout is not supported and
rejection is premature.

## 1. S1 burnout effect

S1 cluster-randomized 24 office teams, 240 workers per arm, all supplying the
month-six endpoint. High burnout: 24 intervention vs 48 control [S1].

| Quantity | Intervention | Control | Contrast |
|---|---|---|---|
| Workers high-burnout / arm | 24/240 | 48/240 | — |
| Proportion | 10% | 20% | — |
| Absolute risk reduction | — | — | **10.0 pp** |
| Risk ratio | — | — | **0.50** |
| Relative reduction | — | — | **50%** |

These are unadjusted descriptive proportions. Because allocation was by team, a naive
individual-level test is not S1's valid inference; within-cluster correlation would
widen any honest interval. S1 reports a cluster-adjusted improvement but publishes
neither its estimate nor its interval [S1]. Say "directionally favourable, magnitude
unpublished," not "burnout halves." S6, the month-12 follow-up of the same 480
workers, reports 12% high burnout among 430 respondents after the controls crossed
over [S6]; with no concurrent untreated group that figure has no counterfactual.

## 2. Per-paid-hour output is not weekly output

S1's 9% is output **per paid hour**, not total output [S1]. Cutting 40 to 32 hours
requires roughly 25% more per-hour intensity just to hold the week flat, so a 9%
per-hour gain with a weekly change of **−3%, 95% CI [−8%, +2%]** is internally
consistent [S1]. That interval does not exclude material loss, and S1 had no
prespecified output margin. S3, a matched contact-center comparison, found **answered
calls per FTE −6%, adjusted 95% CI [−9%, −3%]** [S3] — excluding zero — while sick
days fell 3.2 to 2.6 and satisfaction moved +0.1 without an interval. S3's adoption
was manager-selected, and queue wait and outsourced overflow were unmeasured [S3].

## 3. The newsletter's claims fail

"Two independent trials" is false: S5 cites S1 and S6, but S6 follows the **same 480
workers and 24 teams** and is not a replication [S5][S6]. That double-counts one
cohort; only one randomized office trial is cited. "No productivity loss" is
contradicted by S1's own total-output interval and S3's negative call volume; treating
the 9% per-hour figure as proof of maintained weekly output repeats §2's error, and
attributing S2's 5% nominal revenue rise to the schedule is unjustified [S5][S2].

## 4. Overlap, confounding, attrition, endpoints

- **Duplication.** S6 duplicates S1's cohort. S1–S4 cover disjoint workforces, so four
  independent primary studies exist, but their productivity endpoints cannot be
  pooled: office output per hour and weekly output [S1], answered calls per FTE [S3],
  warehouse throughput [S4], and no output measure in S2. Different units, horizons
  (6/6/3/2 months) and populations [S1][S2][S3][S4].
- **Confounding.** S2 has no control group and no randomization; only 320 of 500
  baseline respondents returned (64%), with no paired analysis of nonresponders, so
  the 4.1-to-3.4 stress fall is attrition-prone in the flattering direction. Turnover
  (4% vs 6%) and revenue (+5%) are unadjusted company-reported before/after figures
  ignoring seasonality, inflation and concurrent initiatives [S2]. S3 adoption was
  voluntary [S3].
- **Attrition.** S2 lost 36% of respondents; S6 surveyed 430 of 480 without attrition
  analysis [S2][S6].
- **Generalization.** S1's workers were volunteers in three office firms [S1]. Office
  work has slack; contact centres couple to live queues, warehouses to throughput and
  safety. Both operational studies lean negative [S3][S4]; nothing here licenses
  assuming all job families respond alike.

## 5. S4 does not establish noninferiority

S4 prespecified a −5% margin on total weekly throughput and estimated **−4%, 95% CI
[−11%, +3%]** [S4]. Noninferiority requires the whole interval above −5%; the lower
bound reaches −11%, so noninferiority is **not established**. This is inconclusive, not
equivalence — and the point estimate itself lies inside the margin band. Throughput
was also measured where **overtime rose 18%** and **labour cost per unit rose 12%**
including temporary cover [S4], so unchanged throughput would not have meant unchanged
hours or cost. One injury event per arm over two months cannot establish similar
injury risk [S4]; safety stays an open question.

## 6. Pilot design and decision rules

**Scope:** office teams first, where randomized evidence exists [S1]; contact centre
and warehouse stay on current hours until the pilot reports.

**Design:** randomize whole teams, stratified by function and site, with a concurrent
control, a clustering-aware prespecified analysis, and prespecified margins on *total
weekly output*. Enrol enough teams to exclude a margin; S4's 8 could not.

**Decision metrics:** cluster-adjusted burnout prevalence; total weekly output and
output per paid hour separately; error and quality rates with intervals; overtime,
temporary cover and labour cost per unit; absence; survey response and attrition;
injury counts with exposure hours.

**Continue at six months only if all hold:** total weekly output noninferior with the
full interval inside the margin; cost per unit including cover within budget; burnout
and absence not worse; no adverse quality or safety signal; response rate high enough
that attrition cannot explain the result.

**Stop and revert on any of:** cost per unit over budget after cover; output interval
breaching the margin; overtime absorbing the reduced hours; an adverse quality or
safety signal; response rate below the agreed floor.

**Bottom line:** per-hour gains exist but are not weekly output; contact-centre volume
evidence is negative; warehouse throughput fails its own margin with higher overtime
and cost; the "two trials, no loss" framing is a duplication and an endpoint error.
That supports a bounded, randomized, cost-accounted pilot — not firm-wide rollout.
