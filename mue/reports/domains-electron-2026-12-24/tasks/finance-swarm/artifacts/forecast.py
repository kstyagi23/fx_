#!/usr/bin/env python3
"""Six-month liquidity forecast for the synthetic business in forecast-input.json.

Usage:
    python forecast.py forecast-input.json forecast.json

All money is integer USD cents. Every percentage is applied with half-up
rounding to cents, implemented in exact integer arithmetic (no floats).
Standard library only. Each scenario is computed independently from the same
opening cash, receivables and debt.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional

BPS_DENOMINATOR = 10000


def apply_bps(amount_cents: int, bps: int) -> int:
    """Return amount_cents * bps / 10000 rounded half-up (ties away from zero)."""
    numerator = amount_cents * bps
    sign = -1 if numerator < 0 else 1
    magnitude = abs(numerator)
    quotient, remainder = divmod(magnitude, BPS_DENOMINATOR)
    if remainder * 2 >= BPS_DENOMINATOR:
        quotient += 1
    return sign * quotient


def require_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer number of cents/bps, got {value!r}")
    return value


def run_scenario(inputs: Dict[str, Any], name: str) -> Dict[str, Any]:
    scenario = inputs["scenarios"][name]
    sales_bps = require_int(scenario["sales_bps"], f"scenarios.{name}.sales_bps")
    collection_bps = require_int(
        scenario["same_month_collection_bps"], f"scenarios.{name}.same_month_collection_bps"
    )

    reserve = require_int(inputs["minimum_reserve_cents"], "minimum_reserve_cents")
    credit_limit = require_int(inputs["credit_limit_cents"], "credit_limit_cents")
    interest_bps = require_int(inputs["monthly_interest_bps"], "monthly_interest_bps")
    variable_cost_bps = require_int(inputs["variable_cost_bps"], "variable_cost_bps")

    opening_cash = require_int(inputs["opening_cash_cents"], "opening_cash_cents")
    opening_debt = require_int(inputs["opening_debt_cents"], "opening_debt_cents")
    opening_receivables = require_int(
        inputs["opening_receivables_cents"], "opening_receivables_cents"
    )

    cash = opening_cash
    debt = opening_debt
    # Collected in full in month one in every scenario; afterwards it is the
    # uncollected remainder of the previous month's scenario sales.
    prior_remainder = opening_receivables

    rows: List[Dict[str, Any]] = []
    peak_debt = opening_debt
    first_reserve_breach: Optional[str] = None
    first_negative_cash: Optional[str] = None
    max_shortfall = 0

    for index, month in enumerate(inputs["months"]):
        label = str(month["month"])
        nominal_sales = require_int(month["sales_cents"], f"months[{index}].sales_cents")
        fixed_cost = require_int(month["fixed_cost_cents"], f"months[{index}].fixed_cost_cents")
        capex = require_int(month["capex_cents"], f"months[{index}].capex_cents")
        tax = require_int(month["tax_cents"], f"months[{index}].tax_cents")

        sales = apply_bps(nominal_sales, sales_bps)
        same_month_collection = apply_bps(sales, collection_bps)
        receipts = same_month_collection + prior_remainder
        variable_cost = apply_bps(sales, variable_cost_bps)
        # Interest accrues on opening revolver debt only.
        interest = apply_bps(debt, interest_bps)

        prefinancing_cash = (
            cash + receipts - variable_cost - fixed_cost - capex - tax - interest
        )

        draw = 0
        repayment = 0
        if prefinancing_cash < reserve:
            shortfall = reserve - prefinancing_cash
            unused_limit = credit_limit - debt
            if unused_limit < 0:
                unused_limit = 0
            draw = min(shortfall, unused_limit)
        elif prefinancing_cash > reserve:
            surplus = prefinancing_cash - reserve
            repayment = min(surplus, debt)
        # Never draw and repay in the same month: the branches are exclusive.

        ending_cash = prefinancing_cash + draw - repayment
        ending_debt = debt + draw - repayment
        reserve_shortfall = max(0, reserve - ending_cash)

        rows.append(
            {
                "month": label,
                "sales_cents": sales,
                "receipts_cents": receipts,
                "variable_cost_cents": variable_cost,
                "interest_cents": interest,
                "prefinancing_cash_cents": prefinancing_cash,
                "draw_cents": draw,
                "repayment_cents": repayment,
                "ending_cash_cents": ending_cash,
                "ending_debt_cents": ending_debt,
                "reserve_shortfall_cents": reserve_shortfall,
            }
        )

        if first_reserve_breach is None and ending_cash < reserve:
            first_reserve_breach = label
        if first_negative_cash is None and ending_cash < 0:
            first_negative_cash = label
        peak_debt = max(peak_debt, ending_debt)
        max_shortfall = max(max_shortfall, reserve_shortfall)

        cash = ending_cash
        debt = ending_debt
        prior_remainder = sales - same_month_collection

    return {
        "months": rows,
        "first_reserve_breach": first_reserve_breach,
        "first_negative_cash": first_negative_cash,
        "peak_debt_cents": peak_debt,
        "max_reserve_shortfall_cents": max_shortfall,
    }


def build_forecast(inputs: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(inputs.get("months"), list) or not inputs["months"]:
        raise ValueError("input must contain a non-empty 'months' list")
    scenarios = inputs.get("scenarios")
    if not isinstance(scenarios, dict):
        raise ValueError("input must contain a 'scenarios' object")
    result: Dict[str, Any] = {}
    for name in ("base", "stress"):
        if name not in scenarios:
            raise ValueError(f"missing scenario {name!r}")
        result[name] = run_scenario(inputs, name)
    return result


def main(argv: List[str]) -> int:
    if len(argv) != 3:
        sys.stderr.write("usage: python forecast.py INPUT.json OUTPUT.json\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        inputs = json.load(handle)
    forecast = build_forecast(inputs)
    with open(argv[2], "w", encoding="utf-8", newline="\n") as handle:
        json.dump(forecast, handle, indent=2)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
