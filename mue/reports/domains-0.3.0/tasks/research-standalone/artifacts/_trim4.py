# -*- coding: utf-8 -*-
import io
p = "REPORT.md"
s = io.open(p, encoding="utf-8").read()

def cut(old, new=""):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)

cut("- **Uncertainty:** only S1's weekly output and S3's calls per FTE carry intervals; S1's burnout contrast, S3's +0.1 satisfaction, S4's satisfaction and the error rates report none.",
    "- **Uncertainty:** only S1's weekly output and S3's calls per FTE carry intervals; S1's burnout contrast, both satisfaction results and the error rates report none.")

cut("All 480 workers supplied the endpoint. S1 reports a cluster-adjusted improvement without an adjusted interval, ICC or threshold, and randomization was by team, so a naive test on 480 individuals is invalid.",
    "All 480 workers supplied the endpoint. S1 reports a cluster-adjusted improvement without an adjusted interval, ICC or threshold; teams were randomized, so a naive test on 480 individuals is invalid.")

cut("The packet supports a bounded randomized pilot with prespecified margins; it does not support company-wide rollout, and the newsletter's claims are unsupported.",
    "The packet supports a bounded randomized pilot with prespecified margins, not company-wide rollout; the newsletter's claims are unsupported.")

cut("S1 cluster-randomized 24 office teams (480 workers, 240 per arm) for six months at unchanged pay. High burnout at month six: 24/240 (10.0%) versus 48/240 control (20.0%).",
    "S1 cluster-randomized 24 office teams (480 workers, 240 per arm) for six months at unchanged pay. High burnout at month six: 24/240 (10.0%) versus 48/240 (20.0%) control.")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("words", len(s.split()), "bytes", len(s.encode("utf-8")))
