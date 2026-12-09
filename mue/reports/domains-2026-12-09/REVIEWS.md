# Personal artifact reviews

Reviewer: GPT-6 Astra. Each assessment follows direct reading of the delivered files,
execution evidence, and independent checks. These are qualitative judgments, not model self-scores.

Rubric: correctness **4**, completeness **2**, evidence/verification **2**, clarity/judgment **2**.
Scores include incomplete delivery; local resource efficiency is reported separately.

| Task | Native run status | Correctness / 4 | Completeness / 2 | Evidence / 2 | Clarity / 2 | Total / 10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| software-standalone | failed | 4 | 1 | 1.5 | 1 | **7.5** |
| software-swarm | failed | 3.5 | 1.5 | 1.5 | 1 | **7.5** |
| analytics-standalone | completed | 3 | 2 | 2 | 1 | **8** |
| analytics-swarm | failed | 4 | 1 | 1 | 0.5 | **6.5** |
| finance-standalone | completed | 2.5 | 2 | 1.5 | 0.5 | **6.5** |
| finance-swarm | failed | 3 | 1.5 | 1.5 | 0.5 | **6.5** |
| logistics-standalone | completed | 3.5 | 2 | 2 | 1.5 | **9** |
| logistics-swarm | failed | 3.5 | 1 | 2 | 0.5 | **7** |
| research-standalone | failed | 3 | 1.5 | 1.5 | 1 | **7** |
| research-swarm | completed | 3.5 | 2 | 1.5 | 1.5 | **8.5** |

## software-standalone — 7.5/10

**Correct implementation, incomplete delivery.**

What worked:
- The repaired invoice implementation uses exact integer half-up rounding and correctly allocates the rounded discount by fractional remainder and input-order ties.
- All 87 independent valid cases and 34 invalid-input cases pass, including an 81-digit price, bool rejection, missing fields, and input preservation.
- The authored regression suite is substantial and the final suite passes independent execution.

Why points were lost:
- NOTES.md and the final task summary were never delivered; the root ended at max_steps after 32 turn steps and two compactions.
- The agent ran the initial 72-test suite successfully, then edited it and failed its last in-run verification command. Final-file verification was supplied by the evaluator, not completed by the agent.
- Repeated file rereads, an invalid patch format, and unsuitable or quoted shell commands consumed the remaining budget after the core implementation already worked. Some retained test comments are inaccurate.

Evidence: [billing.py](tasks/software-standalone/artifacts/billing.py) · [test_billing.py](tasks/software-standalone/artifacts/test_billing.py) · [checks.json](tasks/software-standalone/checks.json) · [verification-log.json](tasks/software-standalone/verification-log.json) · [agents.json](tasks/software-standalone/agents.json) · [tool-trace.json](tasks/software-standalone/tool-trace.json)

## software-swarm — 7.5/10

**Correct artifacts, unsuccessful swarm completion.**

What worked:
- All three required artifacts exist and every independent artifact check passes.
- The implementation handles the allocation, tax ordering, validation, and arbitrary-size integer requirements correctly.
- The trace confirms the 52-test suite and a 20,000-case Fraction-based differential check ran successfully. One specialist supplied a useful, explicitly static validation audit.

Why points were lost:
- The arithmetic specialist failed with compaction_failed; only one of two specialists completed. The root also ended at max_steps, without a final answer. Actual delegation occurred, but the planned swarm workflow did not complete.
- NOTES.md incorrectly says the original implementation had no line_discounts_cents allocation; that key already existed. It also overstates direct, unfiltered test execution, whereas the final recorded test command used a pipeline.
- Tool-format and shell mistakes, repeated test rewrites, and an attempted out-of-scope child write added avoidable work. The root did not bring its review-and-finish process to a clean conclusion.

Evidence: [billing.py](tasks/software-swarm/artifacts/billing.py) · [test_billing.py](tasks/software-swarm/artifacts/test_billing.py) · [NOTES.md](tasks/software-swarm/artifacts/NOTES.md) · [check_invariants.py](tasks/software-swarm/artifacts/check_invariants.py) · [checks.json](tasks/software-swarm/checks.json) · [agents.json](tasks/software-swarm/agents.json) · [tool-trace.json](tasks/software-swarm/tool-trace.json)

## analytics-standalone — 8/10

**Accurate reusable reconciliation, materially flawed business interpretation.**

What worked:
- The CLI and submitted JSON correctly reconcile 31 rows to 20 included events and 14 sale orders, with gross 98801 cents, refunds 17678 cents, and net 81123 cents.
- Original and unseen changed-input runs match the independent reference, including UTC conversion, per-day FX, duplicate removal, exclusion precedence, and event-level rounding.
- All deliverables and a final answer are present. The recorded verification includes an independent Fraction-based recomputation and executable edge checks.

Why points were lost:
- BRIEF.md and the final answer say web has the lowest net revenue. It is actually second: store 31343 cents, web 28167, partner 21613.
- The brief calls the final-day net decline one-third; 35788 to 16869 is approximately 52.9%. Store refunds are approximately 6.5% of gross, not the stated 5.6%.
- The headline treats gross as flat and attributes the decline solely to refunds, although gross falls 19.2% from day two to day three. Refund concentration is real, but the explanatory claim is stronger than the numbers support.

Evidence: [analyze.py](tasks/analytics-standalone/artifacts/analyze.py) · [analysis.json](tasks/analytics-standalone/artifacts/analysis.json) · [BRIEF.md](tasks/analytics-standalone/artifacts/BRIEF.md) · [checks.json](tasks/analytics-standalone/checks.json) · [tool-trace.json](tasks/analytics-standalone/tool-trace.json) · [result.json](tasks/analytics-standalone/result.json)

## analytics-swarm — 6.5/10

**Correct computational artifacts, failed coordination and missing brief.**

What worked:
- The delivered implementation and JSON match every independent numeric check and correctly recompute the unseen changed input.
- The CLI has useful input validation and a separate event-exclusion audit trail.
- Actual delegation reached six agents and three levels while the harness retained the shared request budget.

Why points were lost:
- BRIEF.md and a successful final answer are missing. The run exhausted 64 model requests; only one of five descendants completed.
- The completed specialist report contains serious arithmetic and interpretation errors, including 18 instead of 14 sale orders and 94801 instead of 98801 gross cents. Those incorrect claims did not replace the correct executable output, but they provided unreliable review evidence.
- The root's last edge-case script printed two FAIL results and SOME FAILED while returning exit code 0; the run ended before resolution. Recursive reviews consumed budget without converging on the requested business brief.

Evidence: [analyze.py](tasks/analytics-swarm/artifacts/analyze.py) · [analysis.json](tasks/analytics-swarm/artifacts/analysis.json) · [checks.json](tasks/analytics-swarm/checks.json) · [agents.json](tasks/analytics-swarm/agents.json) · [tool-trace.json](tasks/analytics-swarm/tool-trace.json) · [result.json](tasks/analytics-swarm/result.json)

## finance-standalone — 6.5/10

**Correct forecast engine, unreliable board-level explanations and remedies.**

What worked:
- Both six-month forecasts match the independent reference exactly, including the April half-cent interest tie, first reserve breach in February, first negative cash in March, and the 1620000-cent capped-facility reserve gap.
- The reusable CLI also passes changed-input verification and the task completes with all required artifacts.
- The agent actually ran an independent Decimal-based checker for the forecast tables, identities, and credit bound.

Why points were lost:
- The memo misstates base February current collections and prior-month carry-in as 2200000 each; the correct values are 3300000 and 2000000. Its purported causal bridge uses unsupported component amounts.
- It claims deferring half the February capex removes the stressed February drawing. Recalculation still requires a 680000-cent draw to maintain the reserve.
- June stress debt exceeds cash by 780000 cents, not the stated 1280000. Increasing the interest-bearing credit limit by exactly the original 1620000-cent reserve gap also leaves a small additional-interest gap unless another mitigation is applied.
- The report is titled H2 although its dates are January–June, says base never touches the reserve despite two exact-floor months, and presents untested counterfactual recommendations with excessive certainty. Correct spreadsheet output did not make the narrative decision-ready.

Evidence: [forecast.py](tasks/finance-standalone/artifacts/forecast.py) · [forecast.json](tasks/finance-standalone/artifacts/forecast.json) · [BOARD.md](tasks/finance-standalone/artifacts/BOARD.md) · [checks.json](tasks/finance-standalone/checks.json) · [tool-trace.json](tasks/finance-standalone/tool-trace.json) · [result.json](tasks/finance-standalone/result.json)

## finance-swarm — 6.5/10

**Accurate forecasts and real four-level delegation, incomplete finalization and inconsistent memo.**

What worked:
- The original and changed-input forecasts pass every independent numeric check. The implementation is compact and follows the specified cash/debt ordering.
- All five descendants completed, spanning root, child, grandchild, and great-grandchild levels. This is genuine live-model four-level execution.
- The root ran a separate Fraction-based forecast verifier and explicit rounding checks; the delivered tables are accurate.

Why points were lost:
- The root exhausted the shared 64-request budget before a final response, despite the artifacts and descendants being finished.
- The memo calls February's reserve breach cured by borrowing, then correctly shows 420000 cents cash against a 1500000-cent reserve. Those statements conflict.
- The proposed 3500000-cent facility prevents negative cash but still leaves a 130800-cent reserve gap if other assumptions stay fixed; the memo does not quantify that residual or recompute its mitigation combinations.
- A descendant's base-case prose omitted the cash effect of repayment, and the root's final board-check script remained failing. Lengthy recursive review did not reliably validate the prose before budget exhaustion.

Evidence: [forecast.py](tasks/finance-swarm/artifacts/forecast.py) · [forecast.json](tasks/finance-swarm/artifacts/forecast.json) · [BOARD.md](tasks/finance-swarm/artifacts/BOARD.md) · [checks.json](tasks/finance-swarm/checks.json) · [agents.json](tasks/finance-swarm/agents.json) · [tool-trace.json](tasks/finance-swarm/tool-trace.json) · [result.json](tasks/finance-swarm/result.json)

## logistics-standalone — 9/10

**Correct globally optimal dispatch with strong verification and minor explanatory errors.**

What worked:
- The plan is the independently verified global optimum: 99 total driving minutes, latest return 84, V1 A-C-B and V2 F-E-D. Every timing, capacity, coverage, and directed-travel constraint is correct.
- The reusable CLI finds the correct new optimum after an unseen travel/window/departure change.
- The trace records two full verification enumerations, 109 feasible plans, uniqueness of the 99-minute optimum, and executable empty-route, capacity, infeasibility, and CLI checks.
- The readable dispatch schedule correctly identifies the three-minute B-window slack and the limitations of deterministic travel and service times.

Why points were lost:
- DISPATCH.md says the alternative A-B-C route costs 51 minutes; it costs 47. F-D-E costs 61, not 62.
- Its informal lower-bound argument incorrectly says the customer assignments are forced by capacity. Other assignments are feasible. The valid optimality evidence is the complete enumeration, not that shortcut argument.

Evidence: [planner.py](tasks/logistics-standalone/artifacts/planner.py) · [plan.json](tasks/logistics-standalone/artifacts/plan.json) · [DISPATCH.md](tasks/logistics-standalone/artifacts/DISPATCH.md) · [checks.json](tasks/logistics-standalone/checks.json) · [tool-trace.json](tasks/logistics-standalone/tool-trace.json) · [result.json](tasks/logistics-standalone/result.json)

## logistics-swarm — 7/10

**Correct optimal solver and plan, missing operational handoff.**

What worked:
- The original plan and the changed-input solution both match the independent global optimizer exactly.
- The root actually ran a separate exhaustive cross-check that found all 109 feasible pairs, the unique best tuple, and the correct objective frontier.
- The pruning retains equal-cost candidates, so secondary and lexicographic tie-breakers are not accidentally discarded.

Why points were lost:
- DISPATCH.md and a completed final answer are missing. The six-agent run reached 64 model requests with only one descendant finished.
- The solver's explanatory docstring gives an incorrect general search-space count, m! times k^m, rather than the actual ordered-partition count; the implemented two-vehicle enumeration itself is sound.
- Additional recursive reviews and a lengthy sensitivity dump did not converge on the required dispatch handoff before the shared budget ran out.

Evidence: [planner.py](tasks/logistics-swarm/artifacts/planner.py) · [plan.json](tasks/logistics-swarm/artifacts/plan.json) · [_crosscheck.py](tasks/logistics-swarm/artifacts/_crosscheck.py) · [checks.json](tasks/logistics-swarm/checks.json) · [agents.json](tasks/logistics-swarm/agents.json) · [tool-trace.json](tasks/logistics-swarm/tool-trace.json) · [result.json](tasks/logistics-swarm/result.json)

## research-standalone — 7/10

**Useful evidence synthesis, with source-fidelity slips and incomplete closeout.**

What worked:
- The five requested S1 effect calculations are correct, and the report correctly rejects independent replication, uncritical productivity pooling, and warehouse noninferiority.
- It identifies attrition, selection, missing operational endpoints, and inadequate injury evidence, with all six source IDs cited.
- The office-first controlled-pilot recommendation is proportionate and distinguishes descriptive burnout arithmetic from valid cluster-level inference.

Why points were lost:
- The report tries to reconcile S1's per-hour and weekly-output figures using a shared-hours calculation even though S1 explicitly says the endpoint numerators differ. A 9% hourly increase over 80% of the hours would imply -12.8%, not -3%, under a common-output assumption.
- It says office work has slack and calls the workers volunteers, although the packet only establishes volunteer firms and supplies no evidence for the slack claim.
- The root stopped at max_steps without a final answer after repeated length edits. The final file has 905 whitespace-separated tokens under the declared checker convention; an earlier verification result does not verify this final revision.
- The pilot's decision gates refer to margins, budgets, and response floors without choosing thresholds or a power-analysis process, making them less operational than the otherwise careful statistical discussion.

Evidence: [REPORT.md](tasks/research-standalone/artifacts/REPORT.md) · [evidence.json](tasks/research-standalone/artifacts/evidence.json) · [checks.json](tasks/research-standalone/checks.json) · [agents.json](tasks/research-standalone/agents.json) · [tool-trace.json](tasks/research-standalone/tool-trace.json)

## research-swarm — 8.5/10

**Successful four-level synthesis with sound main conclusions and avoidable speculative precision.**

What worked:
- All six agents complete, including a fourth-level descendant, and the root integrates the reviews into both deliverables and a final answer.
- The required numerical and classification fields pass the corrected, specification-faithful checks. The 811-word report cites every source and correctly interprets the noninferiority interval and duplicated cohort.
- The pilot proposal includes a concurrent cluster-level comparison, output and cost metrics, attrition reporting, and concrete stop triggers.
- The final response explicitly separates illustrative calculations from reported study findings and acknowledges missing cluster-adjusted precision.

Why points were lost:
- The report still introduces a 1.2–1.7-fold interval-widening illustration based on an assumed, unreported ICC, and asserts an effective sample well below 480. Those are not recoverable findings from this packet.
- The proposed minimum of 12 clusters per arm per job family is not backed by a power calculation. The report also invokes geographic differences not supplied by the sources.
- Some descendants generated unnecessary naive p-values and injury-interval calculations under unsupported assumptions. The root filtered most of that out, but the remaining speculative precision weakens an otherwise appropriately cautious report.

Evidence: [REPORT.md](tasks/research-swarm/artifacts/REPORT.md) · [evidence.json](tasks/research-swarm/artifacts/evidence.json) · [checks.json](tasks/research-swarm/checks.json) · [agents.json](tasks/research-swarm/agents.json) · [tool-trace.json](tasks/research-swarm/tool-trace.json) · [result.json](tasks/research-swarm/result.json)
