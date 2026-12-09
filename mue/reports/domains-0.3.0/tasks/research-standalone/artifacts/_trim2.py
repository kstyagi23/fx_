# -*- coding: utf-8 -*-
import io
p = "REPORT.md"
s = io.open(p, encoding="utf-8").read()

def cut(old, new=""):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)

cut("- **Transfer:** the office result does not generalize; the contact-center direction is negative [S3] and the warehouse trial is inconclusive with added costs [S4].",
    "- **Transfer:** office results do not generalize; the contact-center direction is negative [S3] and the warehouse trial is inconclusive [S4].")

cut("S1 reports output per paid hour **+9%** and total weekly output **\u22123%, 95% CI [\u22128%, +2%]** [S1]. A 32-hour week delivers 80% of paid hours; naively scaling the hourly gain gives 1.09 \u00d7 0.8 = 0.872, i.e. \u221212.8% weekly output, which does not reproduce \u22123%.",
    "S1 reports output per paid hour **+9%** and total weekly output **\u22123%, 95% CI [\u22128%, +2%]** [S1]. A 32-hour week delivers 80% of paid hours, so naively scaling gives 1.09 \u00d7 0.8 = 0.872, or \u221212.8%, which does not reproduce \u22123%.")

cut("**Metrics:** total weekly output against the margin (primary); output per paid hour; errors per 100 tasks with interval; overtime hours; cover and labor cost per unit; queue wait and outsourced overflow; burnout prevalence at a fixed threshold; voluntary turnover, sickness absence and retention; injuries per exposure hours; schedule compliance.",
    "**Metrics:** total weekly output against the margin (primary); output per paid hour; errors per 100 tasks with interval; overtime hours; labor cost per unit; queue wait and outsourced overflow; burnout prevalence at a fixed threshold; voluntary turnover, sickness absence and retention; injuries per exposure hours.")

cut("Rejecting the policy would overstate the negative evidence; rolling it out would overstate one volunteer office trial and ignore the warehouse and contact-center signals.",
    "Rejecting the policy would overstate the negative evidence; rolling it out would overstate one volunteer office trial and ignore the warehouse and contact-center signals. Only a controlled pilot can settle whether this packet's mixed signals hold.")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("words", len(s.split()), "bytes", len(s.encode("utf-8")))
