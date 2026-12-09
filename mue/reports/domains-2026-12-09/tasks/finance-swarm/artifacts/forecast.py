#!/usr/bin/env python3
"""Six-month liquidity plan: base and stress cash / revolver forecasts.

Usage:
    python forecast.py forecast-input.json forecast.json

All money is integer USD cents; every ratio application uses round-half-up.
Scenario outputs are computed independently from the same opening cash/debt.
Standard library only.
"""

import json
import sys

BPS_DENOM = 10000


def div_half_up(numerator, denominator):
    """Integer division rounding halves away from zero (half-up).

    Values here are non-negative, but sign is handled so the helper is safe
    to reuse; half-up always moves the magnitude up at an exact .5.
    """
    if numerator < 0:
        return -div_half_up(-numerator, denominator)
    return (2 * numerator + denominator) // (2 * denominator)


def bps(amount, rate_bps):
    """amount * rate_bps / 10000, rounded half-up to whole cents."""
    return div_half_up(amount * rate_bps, BPS_DENOM)


def run_scenario(cfg, scenario):
    sales_bps = scenario["sales_bps"]
    collection_bps = scenario["same_month_collection_bps"]

    min_reserve = cfg["minimum_reserve_cents"]
    credit_limit = cfg["credit_limit_cents"]
    interest_bps = cfg["monthly_interest_bps"]
    var_cost_bps = cfg["variable_cost_bps"]

    cash = cfg["opening_cash_cents"]
    debt = cfg["opening_debt_cents"]

    months = []
    first_reserve_breach = None
    first_negative_cash = None
    peak_debt = debt  # includes opening debt
    max_shortfall = 0

    prior_uncollected = None  # None => first month, use opening receivables

    for m in cfg["months"]:
        # 1. scenario sales
        sales = bps(m["sales_cents"], sales_bps)

        # 2. receipts: same-month collections plus last month's uncollected
        #    remainder (or the full opening receivables in month one).
        collected_now = bps(sales, collection_bps)
        prior_collection = (
            cfg["opening_receivables_cents"]
            if prior_uncollected is None
            else prior_uncollected
        )
        receipts = collected_now + prior_collection
        prior_uncollected = sales - collected_now

        # 3. variable costs (fixed / capex / tax are input amounts, unchanged)
        variable_cost = bps(sales, var_cost_bps)
        fixed = m["fixed_cost_cents"]
        capex = m["capex_cents"]
        tax = m["tax_cents"]

        # 4. interest on OPENING revolver debt; new drawings accrue next month.
        interest = bps(debt, interest_bps)

        # 5. cash before financing decisions
        prefinancing = (
            cash + receipts - variable_cost - fixed - capex - tax - interest
        )

        # 6. draw to reach the reserve, or repay surplus. Never both.
        draw = 0
        repayment = 0
        if prefinancing < min_reserve:
            shortfall = min_reserve - prefinancing
            available_credit = credit_limit - debt
            draw = min(shortfall, max(0, available_credit))
        elif prefinancing > min_reserve:
            surplus = prefinancing - min_reserve
            repayment = min(surplus, debt)

        # 7. roll forward
        cash = prefinancing + draw - repayment
        debt = debt + draw - repayment

        # 8. gap under this capped facility (negative cash permitted)
        reserve_shortfall = max(0, min_reserve - cash)

        if first_reserve_breach is None and cash < min_reserve:
            first_reserve_breach = m["month"]
        if first_negative_cash is None and cash < 0:
            first_negative_cash = m["month"]
        peak_debt = max(peak_debt, debt)
        max_shortfall = max(max_shortfall, reserve_shortfall)

        months.append({
            "month": m["month"],
            "sales_cents": sales,
            "receipts_cents": receipts,
            "variable_cost_cents": variable_cost,
            "interest_cents": interest,
            "prefinancing_cash_cents": prefinancing,
            "draw_cents": draw,
            "repayment_cents": repayment,
            "ending_cash_cents": cash,
            "ending_debt_cents": debt,
            "reserve_shortfall_cents": reserve_shortfall,
        })

    return {
        "months": months,
        "first_reserve_breach": first_reserve_breach,
        "first_negative_cash": first_negative_cash,
        "peak_debt_cents": peak_debt,
        "max_reserve_shortfall_cents": max_shortfall,
    }


def build_forecast(cfg):
    return {
        name: run_scenario(cfg, scenario)
        for name, scenario in cfg["scenarios"].items()
    }


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python forecast.py INPUT.json OUTPUT.json\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    result = build_forecast(cfg)
    with open(argv[2], "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
