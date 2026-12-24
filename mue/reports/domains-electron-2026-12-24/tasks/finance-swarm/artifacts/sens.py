#!/usr/bin/env python3
"""Supporting sensitivity analysis for BOARD.md (not part of the requested forecast).

Re-runs the same engine as forecast.py with one assumption changed at a time so the
mitigations quoted on the board are computed, not asserted. Usage:
    python sens.py forecast-input.json
"""
import copy
import json
import sys

import forecast


def load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def ending_cash_by_month(result):
    return [(m["month"], m["ending_cash_cents"], m["ending_debt_cents"], m["reserve_shortfall_cents"])
            for m in result["months"]]


def run(inputs, scenario):
    return forecast.run_scenario(inputs, scenario)


def main():
    inputs = load(sys.argv[1] if len(sys.argv) > 1 else "forecast-input.json")
    reserve = inputs["minimum_reserve_cents"]
    report = {}

    # 1. Stress with the 2027-02 capex (4.8M) deferred outside the six-month window.
    i1 = copy.deepcopy(inputs)
    for m in i1["months"]:
        if m["month"] == "2027-02":
            m["capex_cents"] = 0
    r1 = run(i1, "stress")
    report["stress_no_feb_capex"] = {
        "ending_cash_by_month": ending_cash_by_month(r1),
        "first_reserve_breach": r1["first_reserve_breach"],
        "first_negative_cash": r1["first_negative_cash"],
        "peak_debt_cents": r1["peak_debt_cents"],
        "max_reserve_shortfall_cents": r1["max_reserve_shortfall_cents"],
    }

    # 2. Stress with same-month collection lifted from 4000 to base's 6000 bps.
    i2 = copy.deepcopy(inputs)
    i2["scenarios"]["stress"]["same_month_collection_bps"] = 6000
    r2 = run(i2, "stress")
    report["stress_collection_6000bps"] = {
        "ending_cash_by_month": ending_cash_by_month(r2),
        "first_reserve_breach": r2["first_reserve_breach"],
        "first_negative_cash": r2["first_negative_cash"],
        "peak_debt_cents": r2["peak_debt_cents"],
        "max_reserve_shortfall_cents": r2["max_reserve_shortfall_cents"],
    }

    # 3. Minimal credit limit (cents) that keeps stress ending cash >= reserve every month,
    #    with endogenous interest on the larger drawings.
    lo, hi = inputs["credit_limit_cents"], 20_000_000
    def ok(limit):
        i = copy.deepcopy(inputs)
        i["credit_limit_cents"] = limit
        return run(i, "stress")["max_reserve_shortfall_cents"] == 0
    if not ok(hi):
        report["stress_reserve_safe_limit_cents"] = None
    else:
        while lo < hi:
            mid = (lo + hi) // 2
            if ok(mid):
                hi = mid
            else:
                lo = mid + 1
        i3 = copy.deepcopy(inputs)
        i3["credit_limit_cents"] = lo
        r3 = run(i3, "stress")
        report["stress_reserve_safe_limit_cents"] = lo
        report["stress_reserve_safe_limit_detail"] = {
            "extra_limit_vs_current_cents": lo - inputs["credit_limit_cents"],
            "ending_cash_by_month": ending_cash_by_month(r3),
            "peak_debt_cents": r3["peak_debt_cents"],
        }

    # 4. Minimal credit limit that keeps stress ending cash >= 0 every month.
    def ok_nonneg(limit):
        i = copy.deepcopy(inputs)
        i["credit_limit_cents"] = limit
        return run(i, "stress")["first_negative_cash"] is None
    lo2, hi2 = inputs["credit_limit_cents"], 20_000_000
    while lo2 < hi2:
        mid = (lo2 + hi2) // 2
        if ok_nonneg(mid):
            hi2 = mid
        else:
            lo2 = mid + 1
    report["stress_nonneg_cash_safe_limit_cents"] = lo2
    report["stress_nonneg_cash_extra_limit_cents"] = lo2 - inputs["credit_limit_cents"]

    # 5. Stress sensitivity: sales bps needed (with everything else unchanged) for no breach.
    def ok_sales(bps):
        i = copy.deepcopy(inputs)
        i["scenarios"]["stress"]["sales_bps"] = bps
        return run(i, "stress")["max_reserve_shortfall_cents"] == 0
    lo3, hi3 = 8000, 20000
    if ok_sales(hi3):
        while lo3 < hi3:
            mid = (lo3 + hi3) // 2
            if ok_sales(mid):
                hi3 = mid
            else:
                lo3 = mid + 1
        report["stress_breakeven_sales_bps_no_breach"] = lo3
    else:
        report["stress_breakeven_sales_bps_no_breach"] = None

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
