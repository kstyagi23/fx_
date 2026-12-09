#!/usr/bin/env python3
"""Six-month liquidity / revolver forecast (integer USD cents).

Usage:
    python forecast.py forecast-input.json forecast.json

All money is integer cents. Every scaling uses exact integer arithmetic with
half-up rounding (no floats). Each scenario starts from the same opening cash
and opening debt and is computed independently.
"""

import json
import sys


def bps(value_cents, rate_bps):
    """Apply a basis-point rate to a cent amount, half-up, exactly."""
    return (value_cents * rate_bps + 5000) // 10000


def run_scenario(inp, scen):
    opening_cash = int(inp["opening_cash_cents"])
    opening_debt = int(inp["opening_debt_cents"])
    reserve = int(inp["minimum_reserve_cents"])
    limit = int(inp["credit_limit_cents"])
    interest_bps = int(inp["monthly_interest_bps"])
    var_bps = int(inp["variable_cost_bps"])
    sales_bps = int(scen["sales_bps"])
    collect_bps = int(scen["same_month_collection_bps"])

    cash = opening_cash
    debt = opening_debt
    peak_debt = opening_debt
    prior_sales = None
    rows = []

    for m in inp["months"]:
        sales = bps(int(m["sales_cents"]), sales_bps)
        same_month = bps(sales, collect_bps)
        if prior_sales is None:
            # Month one: opening receivables are collected in full.
            receipts = same_month + int(inp["opening_receivables_cents"])
        else:
            receipts = same_month + (prior_sales - bps(prior_sales, collect_bps))
        var_cost = bps(sales, var_bps)
        interest = bps(debt, interest_bps)
        pre = (cash + receipts - var_cost - int(m["fixed_cost_cents"])
               - int(m["capex_cents"]) - int(m["tax_cents"]) - interest)

        draw = 0
        repay = 0
        if pre < reserve:
            draw = min(reserve - pre, limit - debt)
        elif pre > reserve:
            repay = min(pre - reserve, debt)

        end_cash = pre + draw - repay
        end_debt = debt + draw - repay
        rows.append({
            "month": m["month"],
            "sales_cents": sales,
            "receipts_cents": receipts,
            "variable_cost_cents": var_cost,
            "interest_cents": interest,
            "prefinancing_cash_cents": pre,
            "draw_cents": draw,
            "repayment_cents": repay,
            "ending_cash_cents": end_cash,
            "ending_debt_cents": end_debt,
            "reserve_shortfall_cents": max(0, reserve - end_cash),
        })
        peak_debt = max(peak_debt, end_debt)
        cash, debt = end_cash, end_debt
        prior_sales = sales

    first_breach = next((r["month"] for r in rows
                         if r["ending_cash_cents"] < reserve), None)
    first_negative = next((r["month"] for r in rows
                           if r["ending_cash_cents"] < 0), None)
    return {
        "months": rows,
        "first_reserve_breach": first_breach,
        "first_negative_cash": first_negative,
        "peak_debt_cents": peak_debt,
        "max_reserve_shortfall_cents": max(r["reserve_shortfall_cents"]
                                           for r in rows),
    }


def forecast(inp):
    return {name: run_scenario(inp, scen)
            for name, scen in inp["scenarios"].items()}


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python forecast.py INPUT.json OUTPUT.json\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as fh:
        inp = json.load(fh)
    out = forecast(inp)
    with open(argv[2], "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=2)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
