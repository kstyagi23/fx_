import json, math
from decimal import Decimal, ROUND_HALF_UP

out = {}
def pct(x): return round(x * 100, 4)

ri = 24 / 240
rc = 48 / 240
out["s1_int_pct"] = pct(ri)
out["s1_ctl_pct"] = pct(rc)
out["s1_arr_pp"] = round((rc - ri) * 100, 4)
out["s1_rr"] = round(ri / rc, 6)
out["s1_rrr_pct"] = round((1 - ri / rc) * 100, 4)
out["s1_or"] = round((24 * 192) / (48 * 216), 6)
# naive individual-level CI on log RR (NOT valid under cluster randomization)
se = math.sqrt(1 / 24 - 1 / 240 + 1 / 48 - 1 / 240)
out["naive_se_logrr"] = round(se, 6)
out["naive_rr_ci95"] = [round(math.exp(math.log(0.5) - 1.96 * se), 4),
                        round(math.exp(math.log(0.5) + 1.96 * se), 4)]
# baseline-adjusted risk ratio implied if naive is descriptive only
out["s1_implied_total_if_numerator_linked"] = round(1.09 * 0.80, 4)
out["s1_implied_total_pct"] = round((1.09 * 0.80 - 1) * 100, 4)
out["s1_observed_total_pct"] = -3.0
out["s1_total_ci"] = [-8.0, 2.0]
# per-paid-hour gain consistent with observed -3% total
out["s1_per_hour_implied_by_minus3_total"] = round(0.97 / 0.80, 4)

out["s2_response_pct"] = pct(320 / 500)
out["s2_lost_pct"] = pct(1 - 320 / 500)
out["s2_stress_abs"] = round(3.4 - 4.1, 4)
out["s2_stress_rel_pct"] = round((3.4 - 4.1) / 4.1 * 100, 4)
out["s3_sick_abs"] = round(2.6 - 3.2, 4)
out["s3_sick_rel_pct"] = round((2.6 - 3.2) / 3.2 * 100, 4)
out["s3_calls_ci"] = [-9.0, -3.0]
out["s3_per_paid_hour_implied_if_per_worker"] = round(0.94 / 0.80, 4)
out["s4_est"] = -4.0
out["s4_ci"] = [-11.0, 3.0]
out["s4_margin"] = -5.0
out["s4_lower_bound_misses_margin_by_pp"] = round(-11 - (-5), 4)
out["s6_retention_pct"] = pct(430 / 480)
out["hours_reduction_pct"] = pct((32 - 40) / 40)
print(json.dumps(out, indent=2))
