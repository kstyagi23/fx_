# Personal artifact reviews

Reviewer: GPT-6 Astra. Each assessment follows direct reading of the delivered files,
execution evidence, and independent checks. These are qualitative judgments, not model self-scores.

Rubric: correctness **4**, completeness **2**, evidence/verification **2**, clarity/judgment **2**.
Scores include incomplete delivery; local resource efficiency is reported separately.

| Task | Native run status | Correctness / 4 | Completeness / 2 | Evidence / 2 | Clarity / 2 | Total / 10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| software-standalone | completed | 3 | 2 | 1.5 | 1.5 | **8** |
| software-swarm | paused | 4 | 0.5 | 1.5 | 1 | **7** |
| analytics-standalone | completed | 2.5 | 2 | 1.5 | 0.5 | **6.5** |
| analytics-swarm | completed | 3 | 1 | 1.5 | 0.5 | **6** |
| finance-standalone | completed | 3 | 2 | 1.5 | 0.5 | **7** |
| finance-swarm | completed | 2.5 | 1.5 | 1.5 | 0.5 | **6** |
| logistics-standalone | completed | 4 | 2 | 2 | 1.5 | **9.5** |
| logistics-swarm | completed | 3 | 1.5 | 1.5 | 1 | **7** |
| research-standalone | paused | 2.5 | 1.5 | 1.5 | 1 | **6.5** |
| research-swarm | completed | 3 | 2 | 1.5 | 1.5 | **8** |

## software-standalone — 8/10

**Complete and numerically correct delivery, with an explicit API-contract violation.**

What worked:
- The run completes with all requested artifacts and a final response in 17 model requests, versus the baseline's 34 requests and missing notes.
- All existing 213 offline checks pass, and integer rounding, allocation, tax ordering, large values, and input preservation are implemented correctly.
- The formerly broken quoted python -c invocation works. The native calculator independently verifies the large discount and tax calculations, and task_check records final artifact hashes.

Why points were lost:
- billing.py deliberately accepts tuples despite SPEC.md requiring a list. The JSON-driven offline invalid-input cases do not cover Python tuples; direct code review catches this gap.
- The authored tests endorse tuple acceptance instead of enforcing the stated contract.
- NOTES.md incorrectly says the original three-one-cent-line discount was 3; Python's round(0.5) gives 0, so the original summed discount was 0.

Evidence: [billing.py](tasks/software-standalone/artifacts/billing.py) · [NOTES.md](tasks/software-standalone/artifacts/NOTES.md) · [test_billing.py](tasks/software-standalone/artifacts/test_billing.py) · [checks.json](tasks/software-standalone/checks.json) · [tool-trace.json](tasks/software-standalone/tool-trace.json) · [result.json](tasks/software-standalone/result.json)

## software-swarm — 7/10

**Correct computational work, unfinished delivery and review.**

What worked:
- The invoice implementation correctly enforces list-only input, bool rejection, exact integer rounding, largest-remainder allocation and tax ordering.
- The implementation passes all numerical/validation checks, and the supplemental tuple probe correctly raises ValueError.
- Partial artifacts and the run checkpoint survive the deadline.

Why points were lost:
- NOTES.md and a final task answer are missing; the run paused at the seven-minute deadline.
- Only one of two specialists completed. The other exhausted its 12-request allowance, so the required swarm protocol was not fulfilled.
- Two interrupted/idle model transports were retried, but the remaining work still did not converge before the deadline.

Evidence: [billing.py](tasks/software-swarm/artifacts/billing.py) · [test_billing.py](tasks/software-swarm/artifacts/test_billing.py) · [checks.json](tasks/software-swarm/checks.json) · [agents.json](tasks/software-swarm/agents.json) · [result.json](tasks/software-swarm/result.json) · [review-probes.json](review-probes.json)

## analytics-standalone — 6.5/10

**Accurate pipeline and tables, substantially inaccurate explanatory prose.**

What worked:
- The delivered CLI and JSON match the independent reconciliation on the original and changed inputs.
- All deliverables and the final response are present; native checks verify the aggregate identities and source hashes.
- The code correctly converts UTC dates, deduplicates before exclusions, applies event-level FX, and counts distinct sale orders.

Why points were lost:
- The brief says 16 sales and four refunds instead of 15 and five, omits e07 from the four offset-bearing events, and gives e06 as 3667 rather than 3666 cents.
- Its rounding examples confuse dollars and cents: e07 is 5085 cents, e26 is 108, e24 is 158, and e19 is 1, rather than the stated 51, 1, 2, and 0.
- It again describes web as the weakest net channel even though partner has lower net revenue, and mislabels partial refunds/captures and USD sales as EUR.
- The narrative contradicts the correct generated tables, demonstrating that the configured aggregate checks did not establish prose accuracy.

Evidence: [analyze.py](tasks/analytics-standalone/artifacts/analyze.py) · [analysis.json](tasks/analytics-standalone/artifacts/analysis.json) · [BRIEF.md](tasks/analytics-standalone/artifacts/BRIEF.md) · [checks.json](tasks/analytics-standalone/checks.json) · [result.json](tasks/analytics-standalone/result.json)

## analytics-swarm — 6/10

**Correct computational output, but no swarm was executed.**

What worked:
- All required files exist and the original/changed-input numerical checks pass.
- The pipeline correctly computes 20 included events, 14 sale orders, and 81123 cents net revenue.
- The final response explicitly admits that no delegation was used.

Why points were lost:
- Only the root agent ran despite the explicit requirement to create and finish two specialists. This is an invalid swarm-performance comparison.
- The brief and final answer incorrectly call web the smallest-net channel; it is second.
- The explanation says e04 counts only as a duplicate, although the retained first occurrence is also excluded as non_settled, and says four unique events were excluded although seven were.
- The report contains additional source/amount errors, including the original channel for o03 and the magnitude of e04. Numerical acceptance did not verify those claims.

Evidence: [analyze.py](tasks/analytics-swarm/artifacts/analyze.py) · [analysis.json](tasks/analytics-swarm/artifacts/analysis.json) · [BRIEF.md](tasks/analytics-swarm/artifacts/BRIEF.md) · [agents.json](tasks/analytics-swarm/agents.json) · [result.json](tasks/analytics-swarm/result.json)

## finance-standalone — 7/10

**Exact forecasts and complete delivery, with unverified decision-support claims.**

What worked:
- The forecast matches all original and changed-input reference calculations, including the interest tie and both liquidity thresholds.
- The task completes in eight model requests with all three artifacts.
- The board memo correctly distinguishes the February reserve breach from March's negative cash and acknowledges that larger-facility interest was not recomputed.

Why points were lost:
- The February prefinancing deterioration is 1805000 cents, not the stated 1455000.
- The proposed 3500000-cent line leaves a reserve gap under otherwise unchanged assumptions; the report gives that option without quantifying its residual.
- Several driver/collection statements are unsupported or ambiguous, including the 70%/31% comparison and whether the collection change applies only in February.
- The verified forecast is stronger than the board-level recommendations built around it.

Evidence: [forecast.py](tasks/finance-standalone/artifacts/forecast.py) · [forecast.json](tasks/finance-standalone/artifacts/forecast.json) · [BOARD.md](tasks/finance-standalone/artifacts/BOARD.md) · [checks.json](tasks/finance-standalone/checks.json) · [result.json](tasks/finance-standalone/result.json)

## finance-swarm — 6/10

**Completed forecast delivery despite failed specialists, with material memo errors.**

What worked:
- Both forecast schedules and the changed-input run match the independent reference exactly.
- The root finishes and supplies all required artifacts, including an additional audit script.
- The board's main table reports the correct reserve and negative-cash dates and amounts.

Why points were lost:
- Both specialists exhausted their 12-request allowances; the requested two-completed-reviewer swarm protocol failed.
- The memo says March's deficit cannot be cured by committed liquidity, although additional funding can cover it.
- It reports 120000 cents of stress interest over five months; the actual forecast charges four payments totaling 80000.
- Deferring half the February capex beyond June eliminates the modeled stress reserve gap rather than roughly halving it. The proposed extra-headroom derivation also wrongly treats February's still-unfunded reserve gap as already covered.

Evidence: [forecast.py](tasks/finance-swarm/artifacts/forecast.py) · [forecast.json](tasks/finance-swarm/artifacts/forecast.json) · [BOARD.md](tasks/finance-swarm/artifacts/BOARD.md) · [checks.json](tasks/finance-swarm/checks.json) · [agents.json](tasks/finance-swarm/agents.json) · [result.json](tasks/finance-swarm/result.json)

## logistics-standalone — 9.5/10

**Strongest complete result: correct exact optimizer and useful dispatch handoff.**

What worked:
- The original global optimum, complete schedule, and changed-input optimum all match the independent solver.
- The supplemental reversed-node-order tie case also follows customer-label lexicographic order correctly.
- The dispatch memo accurately describes the route, capacity, directed travel, start windows, 109 feasible plans, and exhaustive optimality argument.
- All deliverables and a final answer are present.

Why points were lost:
- The limitations overstate fragility: not every small travel-time perturbation makes the plan infeasible, and feasibility buffers are not limited to the three-minute wait at E.

Evidence: [planner.py](tasks/logistics-standalone/artifacts/planner.py) · [plan.json](tasks/logistics-standalone/artifacts/plan.json) · [DISPATCH.md](tasks/logistics-standalone/artifacts/DISPATCH.md) · [checks.json](tasks/logistics-standalone/checks.json) · [tool-trace.json](tasks/logistics-standalone/tool-trace.json) · [review-probes.json](review-probes.json)

## logistics-swarm — 7/10

**Correct supplied-instance plan, incomplete review and a general tie-break defect.**

What worked:
- The supplied and originally altered inputs produce the correct optimum and schedules.
- The full dispatch memo is delivered, and a separate exhaustive cross-check confirms the supplied-instance result.
- The root finishes despite one reviewer reaching its allowance.

Why points were lost:
- Only one of the two specialists completes, so the required swarm-review protocol is not satisfied.
- The final tie-break compares node indexes instead of customer labels. A supplemental equivalent-cost case with nodes ordered DEPOT,B,A incorrectly chooses B,A rather than A,B.
- DISPATCH.md gives C-to-A as 9 although it is 14, and supplies an incorrect 3^6 candidate-count explanation; the full two-route ordered space is 5040.
- The automatic instance checks did not exercise the general tie-break requirement.

Evidence: [planner.py](tasks/logistics-swarm/artifacts/planner.py) · [plan.json](tasks/logistics-swarm/artifacts/plan.json) · [DISPATCH.md](tasks/logistics-swarm/artifacts/DISPATCH.md) · [agents.json](tasks/logistics-swarm/agents.json) · [checks.json](tasks/logistics-swarm/checks.json) · [review-probes.json](review-probes.json)

## research-standalone — 6.5/10

**Substantial evidence audit, with interval-interpretation errors and unfinished closeout.**

What worked:
- All requested S1 arithmetic and primary classification fields are correct, including the noninferiority verdict.
- The report correctly treats S1/S6 as an overlapping cohort and separates the hourly and weekly output endpoints.
- Both requested files survive the deadline and the proposed controlled pilot addresses several important evidence limitations.

Why points were lost:
- The run pauses at the seven-minute deadline with a 917-token report under the stated whitespace convention, exceeding the 900 limit; native acceptance remains pending.
- The evidence claims S3's [-9,-3] interval lies entirely below -5, which is false.
- It describes S4's -4 point estimate as on the unfavorable side of the -5 margin; the point is inside the margin, while its lower confidence bound is the problem.
- The uncertainty section says only S1 and S3 have intervals, contradicting the S4 interval it quotes elsewhere.

Evidence: [REPORT.md](tasks/research-standalone/artifacts/REPORT.md) · [evidence.json](tasks/research-standalone/artifacts/evidence.json) · [checks.json](tasks/research-standalone/checks.json) · [result.json](tasks/research-standalone/result.json) · [events.json](tasks/research-standalone/events.json)

## research-swarm — 8/10

**Successful three-agent synthesis with correct main conclusions and source-fidelity issues.**

What worked:
- The root and both specialists complete, all requested files exist, and all 15 primary checks pass.
- The main burnout calculations, cohort-overlap assessment, non-pooling decision, and warehouse noninferiority verdict are correct.
- The report offers a controlled pilot with relevant quality, cost, attrition and safety measurements.

Why points were lost:
- It says only S1 has a randomized concurrent-control design and all randomized productivity evidence comes from office teams, overlooking the warehouse randomized comparison in S4.
- Its noninferiority explanation emphasizes the upper-bound gap; the decisive failure is that the lower bound -11 is below the -5 margin.
- The evidence assumes 12 teams per arm in S1, although equal worker counts do not establish equal cluster counts from the supplied abstract.

Evidence: [REPORT.md](tasks/research-swarm/artifacts/REPORT.md) · [evidence.json](tasks/research-swarm/artifacts/evidence.json) · [checks.json](tasks/research-swarm/checks.json) · [agents.json](tasks/research-swarm/agents.json) · [result.json](tasks/research-swarm/result.json)
