#!/usr/bin/env python3
"""Six-month base/stress liquidity forecast with a capped revolver facility.

Usage:
    python forecast.py forecast-input.json forecast.json

All money is integer USD cents; every proportional calculation uses exact
integer arithmetic with half-up rounding (see ``bps_of``). The business rules
implemented here are the ones stated in SPEC.md.
"""

import json
import sys
from typing import Any, Dict, List, Optional


def bps_of(amount_cents: int, bps: int) -> int:
    """amount * bps / 10000 rounded half-up (ties away from zero upward)."""
    numerator = amount_cents * bps
    # Half-up for non-negative values; mirror the sign for negatives so the
    # rule stays symmetric if the input ever carries a credit balance.
    if numerator >= 0:
        return (numerator + 5000) // 10000
    return -((-numerator + 5000) // 10000)


def run_scenario(data: Dict[str, Any], scenario: Dict[str, Any]) -> Dict[str, Any]:
    sales_bps = int(scenario["sales_bps"])
    collection_bps = int(scenario["same_month_collection_bps"])

    opening_cash = int(data["opening_cash_cents"])
    opening_receivables = int(data["opening_receivables_cents"])
    reserve = int(data["minimum_reserve_cents"])
    credit_limit = int(data["credit_limit_cents"])
    interest_bps = int(data["monthly_interest_bps"])
    variable_bps = int(data["variable_cost_bps"])

    cash = opening_cash
    debt = int(data["opening_debt_cents"])
    peak_debt = debt

    # Uncollected remainder of the previous month's scenario sales. In month
    # one the opening receivables play this role and are collected in full.
    prior_remainder: Optional[int] = None

    months: List[Dict[str, Any]] = []
    first_reserve_breach: Optional[str] = None
    first_negative_cash: Optional[str] = None
    max_shortfall = 0

    for row in data["months"]:
        label = row["month"]

        # 1. Scenario sales.
        sales = bps_of(int(row["sales_cents"]), sales_bps)

        # 2. Receipts: current-month collection plus the prior remainder
        #    (opening receivables in full in month one).
        current_collection = bps_of(sales, collection_bps)
        remainder = sales - current_collection
        if prior_remainder is None:
            carried_in = opening_receivables
        else:
            carried_in = prior_remainder
        receipts = current_collection + carried_in
        prior_remainder = remainder

        # 3. Costs. Fixed cost, capex, and tax are scenario-invariant.
        variable_cost = bps_of(sales, variable_bps)
        fixed_cost = int(row["fixed_cost_cents"])
        capex = int(row["capex_cents"])
        tax = int(row["tax_cents"])

        # 4. Interest on opening debt; new drawings accrue next month.
        interest = bps_of(debt, interest_bps)

        # 5. Prefinancing cash.
        prefinancing = (
            cash + receipts - variable_cost - fixed_cost - capex - tax - interest
        )

        # 6. Draw only when below reserve, else repay; never both.
        draw = 0
        repayment = 0
        if prefinancing < reserve:
            shortfall = reserve - prefinancing
            unused = credit_limit - debt
            draw = min(shortfall, max(unused, 0))
        elif prefinancing > reserve:
            surplus = prefinancing - reserve
            repayment = min(surplus, max(debt, 0))

        # 7. Ending balances.
        ending_cash = prefinancing + draw - repayment
        ending_debt = debt + draw - repayment

        # Identity and credit-bound guards (cheap, exact, integer-only).
        assert ending_cash == prefinancing + draw - repayment
        assert ending_debt == debt + draw - repayment
        assert draw == 0 or repayment == 0
        assert ending_debt <= credit_limit
        assert ending_cash == prefinancing + (draw - repayment)

        # 8. Reserve shortfall under the capped facility.
        shortfall_cents = max(0, reserve - ending_cash)

        if first_reserve_breach is None and ending_cash < reserve:
            first_reserve_breach = label
        if first_negative_cash is None and ending_cash < 0:
            first_negative_cash = label

        peak_debt = max(peak_debt, ending_debt)
        max_shortfall = max(max_shortfall, shortfall_cents)

        months.append(
            {
                "month": label,
                "sales_cents": sales,
                "receipts_cents": receipts,
                "variable_cost_cents": variable_cost,
                "interest_cents": interest,
                "prefinancing_cash_cents": prefinancing,
                "draw_cents": draw,
                "repayment_cents": repayment,
                "ending_cash_cents": ending_cash,
                "ending_debt_cents": ending_debt,
                "reserve_shortfall_cents": shortfall_cents,
            }
        )

        cash = ending_cash
        debt = ending_debt

    return {
        "months": months,
        "first_reserve_breach": first_reserve_breach,
        "first_negative_cash": first_negative_cash,
        "peak_debt_cents": peak_debt,
        "max_reserve_shortfall_cents": max_shortfall,
    }


def build_forecast(data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        name: run_scenario(data, scenario)
        for name, scenario in data["scenarios"].items()
    }


def main(argv: List[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        data = json.load(handle)
    result = build_forecast(data)
    with open(argv[2], "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
