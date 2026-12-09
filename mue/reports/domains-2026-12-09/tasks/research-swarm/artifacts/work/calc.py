import json
from decimal import Decimal as D, getcontext
getcontext().prec = 40

xi, xc, n = D(24), D(48), D(240)
ri, rc = xi / n, xc / n
arr = (rc - ri) * 100
rr = ri / rc
rrr = (rc - ri) / rc * 100

def f(d, q):
    return float(d.quantize(D(1).scaleb(-q)) if q else d.quantize(D(1)))

print("intervention risk", ri, f(ri, 4))
print("control risk", rc, f(rc, 4))
print("ARR pp", arr, f(arr, 4))
print("risk ratio", rr, f(rr, 4))
print("RRR %", rrr, f(rrr, 4))

# descriptive individual-level 95% CI (not the study's valid inference: cluster randomized)
import math
p1, p2 = float(ri), float(rc)
se = math.sqrt(p1*(1-p1)/240 + p2*(1-p2)/240)
d = p1 - p2
print("naive RD", d, "naive SE", se, "naive 95% CI", d-1.96*se, d+1.96*se)
print("naive chi2 p (independence, uncorrected for clustering):")
from statistics import NormalDist
z = d/se
print("  z=", z, "two-sided p=", 2*(1-NormalDist().cdf(abs(z))))
