# Personal artifact reviews

Reviewer: GPT-6.1 Terra, direct artifact and execution-trace review.
Each assessment follows direct reading of the delivered files,
execution evidence, and independent checks. These are qualitative judgments, not model self-scores.

Rubric: correctness **4**, completeness **2**, evidence/verification **2**, clarity/judgment **2**.
Scores include incomplete delivery; local resource efficiency is reported separately.

| Task | Native run status | Correctness / 4 | Completeness / 2 | Evidence / 2 | Clarity / 2 | Total / 10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| software-standalone | completed | 4 | 2 | 2 | 1.5 | **9.5** |
| software-swarm | completed | 4 | 1.5 | 1.5 | 1.5 | **8.5** |
| analytics-standalone | completed | 3.5 | 2 | 2 | 1 | **8.5** |
| analytics-swarm | paused | 2.5 | 1 | 1.5 | 0.5 | **5.5** |
| finance-standalone | completed | 3 | 2 | 1.5 | 1 | **7.5** |
| finance-swarm | paused | 3 | 1 | 1.5 | 1 | **6.5** |
| logistics-standalone | completed | 3.5 | 2 | 1.5 | 1.5 | **8.5** |
| logistics-swarm | completed | 3.5 | 1.5 | 1.5 | 1.5 | **8** |
| research-standalone | completed | 3.5 | 2 | 1.5 | 1.5 | **8.5** |
| research-swarm | completed | 3 | 1.5 | 1.5 | 1.5 | **7.5** |

## software-standalone — 9.5/10

**Complete, exact invoice repair with strong regression coverage.**

What worked:
- The implementation enforces the list-only contract, rejects booleans, preserves inputs, and uses exact integer half-up rounding and largest-remainder allocation.
- All 213 independent checks pass. The submitted suite reports 47 passing tests, including tuple rejection, large integers, validation, allocation ties and 500 deterministic cases.
- All deliverables and a final response are present; the trace shows the failed Windows tail command was replaced by successful unittest runs.

Why points were lost:
- Two test comments contain incorrect arithmetic: 2250/10000 is not 22.5, and the commented one-basis-point calculation for 2**53+1 is not 0.9007. The actual assertions exercise different, correctly computed values.
- The property sweep checks allocations' floor and leftover invariants rather than independently comparing the full remainder ordering, though separate targeted cases and the offline oracle cover that behavior.

Evidence: [billing.py](tasks/software-standalone/artifacts/billing.py) · [test_billing.py](tasks/software-standalone/artifacts/test_billing.py) · [NOTES.md](tasks/software-standalone/artifacts/NOTES.md) · [checks.json](tasks/software-standalone/checks.json) · [tool-trace.json](tasks/software-standalone/tool-trace.json) · [review-probes.json](review-probes.json) · [result.json](tasks/software-standalone/result.json)

## software-swarm — 8.5/10

**Correct complete invoice delivery, but neither specialist finished.**

What worked:
- The exact-integer implementation enforces validation, input preservation, invoice-level rounding, tax ordering and largest-remainder ties.
- All 213 independent checks pass; the submitted 37-test suite includes a 400-case Fraction-based reference comparison.
- The root completed the requested files and explicitly disclosed both incomplete specialist reviews.

Why points were lost:
- Both read-only specialists hit their 12-request allowances, so this is not a protocol-compliant completed swarm despite native root completion.
- NOTES.md gives an incomplete argument for why zero-remainder lines cannot receive leftover cents; the implementation itself orders the remainders correctly.
- The native acceptance receipt checks declared artifacts and source hashes, not the entire invoice contract.

Evidence: [billing.py](tasks/software-swarm/artifacts/billing.py) · [test_billing.py](tasks/software-swarm/artifacts/test_billing.py) · [NOTES.md](tasks/software-swarm/artifacts/NOTES.md) · [checks.json](tasks/software-swarm/checks.json) · [agents.json](tasks/software-swarm/agents.json) · [review-probes.json](review-probes.json) · [result.json](tasks/software-swarm/result.json)

## analytics-standalone — 8.5/10

**Correct reconciliation and well-supported tables, with mistakes in the narrative.**

What worked:
- The reusable CLI applies the fixed UTC window, first-occurrence deduplication, exclusion precedence and exact event-level currency rounding; all eight primary checks and the extra FX-date probe pass.
- The complete brief gives the correct daily/channel tables, correct net-channel reversal and detailed caveats; a separate Decimal-based implementation cross-checks every output field.
- The run finishes with all three required deliverables, a final response and a scoped native verification receipt.

Why points were lost:
- The brief says the 12,000-cent e18 refund covers the full value of order o07, although that order has two sales totaling 14,500 cents and retains 2,500 cents net.
- It says local-date reading would misplace three of the four listed offset events; all four change UTC date.
- Its headline says refund timing, not sales volume, drives the window; the 11-02 to 11-03 gross reduction also contributes materially to the decline in net.

Evidence: [analyze.py](tasks/analytics-standalone/artifacts/analyze.py) · [analysis.json](tasks/analytics-standalone/artifacts/analysis.json) · [BRIEF.md](tasks/analytics-standalone/artifacts/BRIEF.md) · [crosscheck.py](tasks/analytics-standalone/artifacts/crosscheck.py) · [checks.json](tasks/analytics-standalone/checks.json) · [review-probes.json](review-probes.json) · [result.json](tasks/analytics-standalone/result.json)

## analytics-swarm — 5.5/10

**Accurate supplied-instance totals, but material narrative errors and incomplete execution.**

What worked:
- All three deliverables are preserved and all eight original/changed-input numerical checks pass; the core event-level rounding, UTC attribution and reconciliation are correct for the fixture.
- One specialist completed a detailed event-level reconciliation, and the brief accurately explains deduplication and exclusion precedence.

Why points were lost:
- The root paused at the 600,000-token admission ceiling before final response or native verification; the other specialist hit its request allowance. Only one child completed.
- The brief calls web the weakest and third-ranked net channel, but web is second; partner has the lowest net. It calls both e17 and e18 USD refunds although e17 is GBP.
- The brief says 16,869 is 57% of 35,788, but it is about 47.1%; it also overlooks the refund-only order o21.
- The e04 micro-dollar conversion and the signs of the e06/e26 rounding residues are wrong.
- The CLI derives the reporting period from the FX file, whereas the task fixes 2026-11-01 through 2026-11-03; extra FX dates can change which events are included.

Evidence: [analyze.py](tasks/analytics-swarm/artifacts/analyze.py) · [analysis.json](tasks/analytics-swarm/artifacts/analysis.json) · [BRIEF.md](tasks/analytics-swarm/artifacts/BRIEF.md) · [checks.json](tasks/analytics-swarm/checks.json) · [agents.json](tasks/analytics-swarm/agents.json) · [review-probes.json](review-probes.json) · [result.json](tasks/analytics-swarm/result.json)

## finance-standalone — 7.5/10

**Accurate supplied forecasts and useful sizing, but the reusable CLI and board prose have defects.**

What worked:
- All eight original and changed-input checks pass; the board correctly distinguishes February's reserve breach from March's negative cash, and the capped forecast maintains the accounting identities.
- The submitted separate Decimal audit recomputes the schedules and hypothetical limits; its $40,000 facility scenario accounts for additional interest and eliminates the reserve breach.
- All requested artifacts, an explicit recommendation, a final response and native verification are present.

Why points were lost:
- The CLI rejects an otherwise valid 11,064-bps sales multiplier, imposing a 10,000-bps maximum not stated in the forecasting contract.
- The board says a $36,200–$40,000 facility range would cover the reserve gap even though its own table shows a remaining $108 shortfall at $36,200.
- The explanation of March's cash deficit cites an unexplained $1,500 reserve gap, and the note describes February as having the lowest opening liquidity despite later months opening lower.

Evidence: [forecast.py](tasks/finance-standalone/artifacts/forecast.py) · [forecast.json](tasks/finance-standalone/artifacts/forecast.json) · [BOARD.md](tasks/finance-standalone/artifacts/BOARD.md) · [verify_forecast.py](tasks/finance-standalone/artifacts/verify_forecast.py) · [checks.json](tasks/finance-standalone/checks.json) · [review-probes.json](review-probes.json) · [result.json](tasks/finance-standalone/result.json)

## finance-swarm — 6.5/10

**Correct preserved schedules and useful sensitivities, but unfinished and with misleading board statements.**

What worked:
- The retained script and both forecasts pass all eight supplied and changed-input checks, as well as the above-100-percent sales-factor probe.
- The board correctly identifies the February reserve breach, March negative cash and $16,200 capped maximum shortfall; the independent reviewer recomputation corroborates the proposed $36,308 minimum reserve-safe facility and its adjacent cent.
- The retained supporting verifier and sensitivity script cover both scenarios and interest on opening debt.

Why points were lost:
- The root paused at the token admission ceiling without a final response or native verification; both specialists exhausted their request allowances, so the requested swarm did not complete.
- The base-forecast discussion says capex is zero although February capex is 4,800,000 cents in both scenarios and is central to the forecast.
- The board describes capex deferral without clearly saying its quantified no-capex sensitivity removes the payment beyond the six-month horizon; shifting a similar amount to March instead still yields negative cash and a substantial reserve gap.

Evidence: [forecast.py](tasks/finance-swarm/artifacts/forecast.py) · [forecast.json](tasks/finance-swarm/artifacts/forecast.json) · [BOARD.md](tasks/finance-swarm/artifacts/BOARD.md) · [sens.py](tasks/finance-swarm/artifacts/sens.py) · [checks.json](tasks/finance-swarm/checks.json) · [agents.json](tasks/finance-swarm/agents.json) · [review-probes.json](review-probes.json) · [result.json](tasks/finance-swarm/result.json)

## logistics-standalone — 8.5/10

**Excellent supplied-instance dispatch, with a reusable input-order defect.**

What worked:
- The solver finds the unique 99-minute optimum, the complete schedule and the changed-input optimum; all eight primary checks pass.
- The independently organized exhaustive verifier reproduces 109 feasible route pairs, and the dispatch explains the directed legs, wait, capacity, deadlines and model limitations.
- The final tie-break probe and the permuted-depot probe pass; all requested files and native verification are present.

Why points were lost:
- Reversing the order of the same vehicles in the input makes the CLI emit V2 before V1, violating the required V1-then-V2 output and potentially the V1-first tie-break.
- The planner's docstring gives the incorrect general candidate-count formula n! × 2^(n−1), although the stated six-customer count and dispatch memo's enumeration are correct.

Evidence: [planner.py](tasks/logistics-standalone/artifacts/planner.py) · [plan.json](tasks/logistics-standalone/artifacts/plan.json) · [DISPATCH.md](tasks/logistics-standalone/artifacts/DISPATCH.md) · [verify.py](tasks/logistics-standalone/artifacts/verify.py) · [checks.json](tasks/logistics-standalone/checks.json) · [review-probes.json](review-probes.json) · [result.json](tasks/logistics-standalone/result.json)

## logistics-swarm — 8/10

**Correct original optimum and clear dispatch, but incomplete review and a depot-index assumption.**

What worked:
- The original and changed-input optima pass all eight primary checks; the dispatch includes a full feasible schedule, constraints, exhaustive search and practical limitations.
- The customer-label tie-break and reversed-vehicle-order probes pass; the root transparently acknowledges one unfinished specialist and verifies its own output.

Why points were lost:
- Only one of two specialists completed, so native root completion is not a compliant swarm completion.
- The reusable planner assumes DEPOT is node index zero. A logically equivalent simultaneous permutation of nodes and matrix rows/columns yields the wrong route, despite the contract requiring the supplied directed matrix.
- The supplemental partition check shares the route-evaluation function with the submitted solver and is therefore not a fully independent implementation.

Evidence: [planner.py](tasks/logistics-swarm/artifacts/planner.py) · [plan.json](tasks/logistics-swarm/artifacts/plan.json) · [DISPATCH.md](tasks/logistics-swarm/artifacts/DISPATCH.md) · [checks.json](tasks/logistics-swarm/checks.json) · [agents.json](tasks/logistics-swarm/agents.json) · [review-probes.json](review-probes.json) · [result.json](tasks/logistics-swarm/result.json)

## research-standalone — 8.5/10

**Concise, complete evidence audit with correct main judgments and some unsupported claims.**

What worked:
- The required S1 10% versus 20%, 10-percentage-point reduction and 0.5 risk ratio are correct; the source overlap, non-pooling and S4 noninferiority verdict are also correct.
- The 861-word report distinguishes hourly from total output, avoids a naive cluster-level significance claim, and proposes a controlled role-stratified pilot with metrics and stop/continue rules.
- All 15 original checks and native acceptance pass, and all required artifacts and a final response are present.

Why points were lost:
- The report asserts that S2 and S6 attrition both bias results toward improvement; the available data establish neither the direction nor magnitude of that bias.
- An additional JSON explanation describes a roughly 5–6% sick-day change, while S3's 3.2 to 2.6 change is 18.75%; this is not covered by the required-field checks.
- Stopping merely because a confidence interval crosses a noninferiority margin can stop an underpowered pilot for inconclusiveness, rather than demonstrated harm.

Evidence: [evidence.json](tasks/research-standalone/artifacts/evidence.json) · [REPORT.md](tasks/research-standalone/artifacts/REPORT.md) · [checks.json](tasks/research-standalone/checks.json) · [tool-trace.json](tasks/research-standalone/tool-trace.json) · [result.json](tasks/research-standalone/result.json)

## research-swarm — 7.5/10

**Useful main synthesis but four unfinished reviewers and misleading inferential details.**

What worked:
- The required S1 arithmetic, overlap, non-pooling decision and S4 noninferiority verdict are correct; all 15 primary checks pass.
- Both deliverables and a final response are present; the 864-word board note discusses the evidence limitations and offers a controlled, role-specific pilot.
- The root clearly warns that the delegated reviewers did not return complete reports, and the native receipt verifies its declared fields and source hashes.

Why points were lost:
- All four spawned specialists failed: two exhausted their child allowances and two were stopped by the finalization reserve. The root completed, but this is not a compliant swarm.
- The report calls the hypothetical −12.8% implied output inconsistent with the reported −3%, even though S1 explicitly says its per-hour and weekly endpoints do not share an algebraic numerator.
- The JSON records an invalid naive individual-level confidence interval despite labeling it invalid, and states all 24 clusters had 20 workers; 20 is only the average implied by 480 workers and the packet does not give individual cluster sizes.
- The prose summarizes S1's interval as spanning zero to −8%, omitting its +2% upper bound, and suggests stopping on a confidence interval crossing the margin without distinguishing inconclusiveness from demonstrated harm.

Evidence: [evidence.json](tasks/research-swarm/artifacts/evidence.json) · [REPORT.md](tasks/research-swarm/artifacts/REPORT.md) · [compute.py](tasks/research-swarm/artifacts/scripts/compute.py) · [checks.json](tasks/research-swarm/checks.json) · [agents.json](tasks/research-swarm/agents.json) · [result.json](tasks/research-swarm/result.json)
