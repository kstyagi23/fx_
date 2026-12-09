# -*- coding: utf-8 -*-
import io, re, sys

p = "REPORT.md"
s = io.open(p, encoding="utf-8").read()

def cut(old, new=""):
    global s
    assert old in s, old[:60]
    s = s.replace(old, new, 1)

cut("All 480 workers supplied the endpoint. S1 reports a cluster-adjusted improvement but no adjusted interval, ICC or threshold. Teams were randomized, so the team is the unit of inference; a naive test on 480 individuals would understate the standard error and is not performed. Treat 10 pp / RR 0.5 as a descriptive estimate from one study in three volunteer office firms, not a proven halving of burnout.",
    "All 480 workers supplied the endpoint. S1 reports a cluster-adjusted improvement without an adjusted interval, ICC or threshold, and randomization was by team, so a naive test on 480 individuals is invalid. Treat 10 pp / RR 0.5 as descriptive from one study in three volunteer office firms, not a proven halving of burnout.")

cut("S1 states its endpoints are distinct measures from different numerators, so they cannot be reconciled and must be read separately. No total-output margin was prespecified, so [\u22128%, +2%] spans small losses and gains and cannot show weekly output held. Using 9% per-hour as \"proof\" weekly output held is a category error [S5]. Error rates were 1.8 versus 1.7 per 100 tasks with no precision, so quality is not established.",
    "S1 states its endpoints are distinct measures with different numerators, so the two cannot be reconciled and must be read separately. No total-output margin was prespecified, so [\u22128%, +2%] spans small losses and gains and cannot show weekly output held; using 9% per-hour as proof otherwise is a category error [S5]. Error rates were 1.8 versus 1.7 per 100 tasks without precision, so quality is unestablished.")

cut("\"Two independent trials\" is wrong twice: the cited sources are S1 and S6, and S6 is the month-12 follow-up of the same 480 workers, controls crossing over at month six [S1][S6]. After crossover there is no concurrent untreated group, no attrition analysis and no new output contrast; S6's 12% high burnout among 430 respondents is single-arm persistence, not replication. Four studies are distinct (S1\u2013S4); only S1 and S4 are randomized, and S2 has no control. The newsletter adds no data [S5].",
    "\"Two independent trials\" is wrong twice: it cites S1 and S6, and S6 is the month-12 follow-up of the same 480 workers, with controls crossing over at month six [S1][S6]. After crossover there is no concurrent untreated group, no attrition analysis and no new output contrast; S6's 12% high burnout among 430 respondents is single-arm persistence, not replication. Four studies are distinct (S1\u2013S4); only S1 and S4 are randomized, and S2 has no control. The newsletter adds no data [S5].")

cut("S2's revenue rise is nominal, uncontrolled and unadjusted for seasonality, inflation and co-interventions, so it is not causal productivity [S2].",
    "S2's revenue rise is nominal, uncontrolled and unadjusted for seasonality and co-interventions, so it is not causal productivity [S2].")

cut("- **Confounding:** S2 is 22 self-selected firms with no concurrent control and unadjusted seasonality, pricing and hiring. S3 used manager-selected adoption, matched only on baseline call volume and tenure; queue waits and outsourced overflow went unmeasured.",
    "- **Confounding:** S2's 22 self-selected firms have no concurrent control and no adjustment for seasonality, pricing or hiring. S3 used manager-selected adoption, matched only on baseline call volume and tenure, with queue waits and outsourced overflow unmeasured.")

cut("- **Attrition:** S2 retained 320 of 500 baseline respondents (64%); its 4.1\u21923.4 stress drop compares unpaired means with nothing on nonresponders, so selection can create or mask it. S6 surveyed 430 of 480 with no attrition analysis. S3 (3 months) and S4 (2 months) are too short to see turnover and fatigue.",
    "- **Attrition:** S2 retained 320 of 500 respondents (64%); its 4.1\u21923.4 stress drop compares unpaired means with nothing on nonresponders, so selection can create or mask it. S6 surveyed 430 of 480 without attrition analysis. S3 (3 months) and S4 (2 months) are too short to see turnover and fatigue.")

cut("- **Endpoints:** burnout threshold, 0\u20136 stress scale, calls per FTE, weekly throughput and nominal revenue are not interchangeable; pooling has no common denominator, no shared margin, and directions conflict.",
    "- **Endpoints:** burnout threshold, 0\u20136 stress scale, calls per FTE, weekly throughput and nominal revenue are not interchangeable; pooling has no shared margin and directions conflict.")

cut("S4 prespecified a **\u22125%** margin on total weekly throughput; the effect was **\u22124%, 95% CI [\u221211%, +3%]** [S4]. The interval is not wholly above \u22125% \u2014 its lower bound of \u221211% is on the harmful side \u2014 so noninferiority is **not established**. The result is inconclusive: not equivalence, not proven harm, and the point estimate sits on the unfavorable side of the margin. A nonsignificant difference is not equivalence. Injuries were one per arm, too few to infer similar safety risk. Overtime rose 18% and labor cost per unit 12%, so throughput is partly bought with extra paid and purchased capacity.",
    "S4 prespecified a **\u22125%** margin on total weekly throughput; the effect was **\u22124%, 95% CI [\u221211%, +3%]** [S4]. The interval is not wholly above \u22125% \u2014 its lower bound of \u221211% lies on the harmful side \u2014 so noninferiority is **not established**. The result is inconclusive rather than equivalence or proven harm, and the point estimate is on the unfavorable side. Injuries were one per arm, too few to infer similar safety. Overtime rose 18% and labor cost per unit 12%, so throughput is partly bought with extra paid and purchased capacity.")

cut("**Design:** 32 paid hours over four days at unchanged pay, staged in office and contact-center teams; warehouse participation capped and instrumented for overtime and cover cost. Team-level randomization with concurrent control, stratified by function and site, at least six months, powered on team-level ICC. Prespecify one primary endpoint and one noninferiority margin per function.",
    "**Design:** 32 paid hours over four days at unchanged pay, staged in office and contact-center teams, with warehouse participation capped and instrumented for overtime and cover cost. Team-level randomization with concurrent control, stratified by function and site, at least six months, powered on team-level ICC. Prespecify one primary endpoint and one noninferiority margin per function.")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("words", len(s.split()), "bytes", len(s.encode("utf-8")))
