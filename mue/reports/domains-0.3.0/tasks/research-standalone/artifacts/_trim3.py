# -*- coding: utf-8 -*-
import io
p = "REPORT.md"
s = io.open(p, encoding="utf-8").read()

def cut(old, new=""):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)

cut('"No productivity loss" is contradicted or unsupported: S1\'s output interval includes an 8% loss; S3\'s answered calls per FTE fell 6%, adjusted 95% CI [\u22129%, \u22123%] [S3]; S4\'s throughput interval reaches \u221211% [S4]. S2\'s revenue rise is nominal, uncontrolled and unadjusted for seasonality and co-interventions, so it is not causal productivity [S2].',
    '"No productivity loss" is contradicted or unsupported: S1\'s output interval includes an 8% loss, S3\'s answered calls per FTE fell 6% with adjusted 95% CI [\u22129%, \u22123%] [S3], and S4\'s throughput interval reaches \u221211% [S4]. S2\'s nominal, uncontrolled, unadjusted revenue rise is not causal productivity [S2].')

cut("- **Overlap:** S6 duplicates S1's cohort; S5 cites only those. S2 states no overlap with S1; S3 states none of its 640 workers appear in S1, S2 or S4; S4 states independence from S1\u2013S3.",
    "- **Overlap:** S6 duplicates S1's cohort and S5 cites only those. S2 states no overlap with S1; S3 states no worker overlap with S1, S2 or S4; S4 is independent of S1\u2013S3.")

cut("**Continue if:** weekly-output 95% CI lower bound at or above the margin per function; quality and cost within tolerance; burnout and turnover not worse than tolerance with \u226580% follow-up response; effects hold in more than one function.",
    "**Continue if:** weekly-output 95% CI lower bound at or above the margin per function; quality and cost within tolerance; burnout and turnover not worse than tolerance with \u226580% follow-up; effects hold in more than one function.")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("words", len(s.split()), "bytes", len(s.encode("utf-8")))
