#!/usr/bin/env python3
"""Six-month base/stress liquidity and revolver forecast.

Usage:
    python forecast.py forecast-input.json forecast.json

All money is integer USD cents. Rates are integer basis points (1/10000).
Every proportional amount is rounded half-up to whole cents using exact
integer arithmetic; no floating point is used anywhere in the projection.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List

BPS = 10000

# --- input bounds (validate outside data) -----------------------------------
MAX_MONTHS = 120
MAX_CENTS = 10**15
REQUIRED_INPUT_KEYS = (
    "opening_cash_cents",
    "opening_receivables_cents",
    "opening_debt_cents",
    "minimum_reserve_cents",
    "credit_limit_cents",
    "monthly_interest_bps",
    "variable_cost_bps",
    "scenarios",
    "months",
)
MONTH_KEYS = (
    "month",
    "sales_cents",
    "fixed_cost_cents",
    "capex_cents",
    "tax_cents",
)


class InputError(ValueError):
    """Raised when the forecast input violates the documented contract."""


def bps_round_half_up(amount_cents: int, bps: int) -> int:
    """Return amount_cents * bps / 10000 rounded half-up, in integer cents.

    The amount must be non-negative; the sign is handled by the caller.
    """
    if amount_cents < 0:
        raise InputError("bps_round_half_up requires a non-negative amount")
    if bps < 0 or bps > BPS:
        raise InputError(f"rate out of range: {bps} bps")
    return (amount_cents * bps + BPS // 2) // BPS


def _require_int(obj: Dict[str, Any], key: str, where: str) -> int:
    if key not in obj:
        raise InputError(f"{where}: missing required key {key!r}")
    value = obj[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise InputError(f"{where}: {key!r} must be an integer, got {value!r}")
    return value


def _bounded_cents(value: int, key: str, where: str) -> int:
    if value < -MAX_CENTS or value > MAX_CENTS:
        raise InputError(f"{where}: {key!r} is out of bounds ({value})")
    return value


def validate_input(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise InputError("input root must be a JSON object")
    for key in REQUIRED_INPUT_KEYS:
        if key not in data:
            raise InputError(f"input: missing required key {key!r}")

    opening_cash = _bounded_cents(
        _require_int(data, "opening_cash_cents", "input"), "opening_cash_cents", "input"
    )
    opening_ar = _bounded_cents(
        _require_int(data, "opening_receivables_cents", "input"),
        "opening_receivables_cents",
        "input",
    )
    opening_debt = _bounded_cents(
        _require_int(data, "opening_debt_cents", "input"), "opening_debt_cents", "input"
    )
    reserve = _bounded_cents(
        _require_int(data, "minimum_reserve_cents", "input"),
        "minimum_reserve_cents",
        "input",
    )
    limit = _bounded_cents(
        _require_int(data, "credit_limit_cents", "input"), "credit_limit_cents", "input"
    )
    if opening_cash < 0:
        raise InputError("opening_cash_cents must be non-negative")
    if opening_ar < 0:
        raise InputError("opening_receivables_cents must be non-negative")
    if opening_debt < 0:
        raise InputError("opening_debt_cents must be non-negative")
    if reserve < 0:
        raise InputError("minimum_reserve_cents must be non-negative")
    if opening_debt > limit:
        raise InputError("opening_debt_cents exceeds credit_limit_cents")

    monthly_interest_bps = _require_int(data, "monthly_interest_bps", "input")
    variable_cost_bps = _require_int(data, "variable_cost_bps", "input")
    for name, rate in (
        ("monthly_interest_bps", monthly_interest_bps),
        ("variable_cost_bps", variable_cost_bps),
    ):
        if rate < 0 or rate > BPS:
            raise InputError(f"input: {name!r} must be within 0..10000 bps, got {rate}")

    months = data["months"]
    if not isinstance(months, list):
        raise InputError("input: 'months' must be a list")
    if len(months) == 0:
        raise InputError("input: 'months' must not be empty")
    if len(months) > MAX_MONTHS:
        raise InputError(f"input: 'months' exceeds the {MAX_MONTHS}-month bound")

    seen = set()
    clean_months: List[Dict[str, Any]] = []
    for index, raw in enumerate(months):
        where = f"input.months[{index}]"
        if not isinstance(raw, dict):
            raise InputError(f"{where}: must be a JSON object")
        for key in MONTH_KEYS:
            if key not in raw:
                raise InputError(f"{where}: missing required key {key!r}")
        label = raw["month"]
        if not isinstance(label, str) or len(label) != 7 or label[4] != "-":
            raise InputError(f"{where}: 'month' must look like YYYY-MM, got {label!r}")
        if not (label[:4].isdigit() and label[5:].isdigit()):
            raise InputError(f"{where}: 'month' must look like YYYY-MM, got {label!r}")
        month_number = int(label[5:])
        if month_number < 1 or month_number > 12:
            raise InputError(f"{where}: month out of range in {label!r}")
        if label in seen:
            raise InputError(f"{where}: duplicate month {label!r}")
        seen.add(label)

        sales = _bounded_cents(
            _require_int(raw, "sales_cents", where), "sales_cents", where
        )
        if sales < 0:
            raise InputError(f"{where}: sales_cents must be non-negative")
        fixed = _bounded_cents(
            _require_int(raw, "fixed_cost_cents", where), "fixed_cost_cents", where
        )
        capex = _bounded_cents(
            _require_int(raw, "capex_cents", where), "capex_cents", where
        )
        tax = _bounded_cents(_require_int(raw, "tax_cents", where), "tax_cents", where)
        if fixed < 0 or capex < 0 or tax < 0:
            raise InputError(f"{where}: cost, capex and tax must be non-negative")
        clean_months.append(
            {
                "month": label,
                "sales_cents": sales,
                "fixed_cost_cents": fixed,
                "capex_cents": capex,
                "tax_cents": tax,
            }
        )

    scenarios = data["scenarios"]
    if not isinstance(scenarios, dict):
        raise InputError("input: 'scenarios' must be a JSON object")
    clean_scenarios: Dict[str, Dict[str, int]] = {}
    for name in ("base", "stress"):
        if name not in scenarios:
            raise InputError(f"input.scenarios: missing required scenario {name!r}")
        raw = scenarios[name]
        if not isinstance(raw, dict):
            raise InputError(f"input.scenarios.{name}: must be a JSON object")
        params: Dict[str, int] = {}
        for key in ("sales_bps", "same_month_collection_bps"):
            value = _require_int(raw, key, f"input.scenarios.{name}")
            if value < 0 or value > BPS:
                raise InputError(
                    f"input.scenarios.{name}: {key!r} must be within 0..10000, got {value}"
                )
            params[key] = value
        clean_scenarios[name] = params

    return {
        "opening_cash_cents": opening_cash,
        "opening_receivables_cents": opening_ar,
        "opening_debt_cents": opening_debt,
        "minimum_reserve_cents": reserve,
        "credit_limit_cents": limit,
        "monthly_interest_bps": monthly_interest_bps,
        "variable_cost_bps": variable_cost_bps,
        "scenarios": clean_scenarios,
        "months": clean_months,
    }


def run_scenario(spec: Dict[str, Any], name: str) -> Dict[str, Any]:
    scenario = spec["scenarios"][name]
    sales_bps = scenario["sales_bps"]
    collection_bps = scenario["same_month_collection_bps"]

    reserve = spec["minimum_reserve_cents"]
    limit = spec["credit_limit_cents"]
    interest_bps = spec["monthly_interest_bps"]
    variable_bps = spec["variable_cost_bps"]

    cash = spec["opening_cash_cents"]
    debt = spec["opening_debt_cents"]
    # Month one collects the whole opening receivable balance; later months
    # collect the exact uncollected remainder of the previous month's sales.
    carry_in = spec["opening_receivables_cents"]

    rows: List[Dict[str, Any]] = []
    first_reserve_breach = None
    first_negative_cash = None
    peak_debt = debt  # peak debt includes opening debt

    for month in spec["months"]:
        label = month["month"]

        sales = bps_round_half_up(month["sales_cents"], sales_bps)
        collected_this_month = bps_round_half_up(sales, collection_bps)
        receipts = collected_this_month + carry_in

        variable_cost = bps_round_half_up(sales, variable_bps)
        interest = bps_round_half_up(debt, interest_bps)

        prefinancing = (
            cash
            + receipts
            - variable_cost
            - month["fixed_cost_cents"]
            - month["capex_cents"]
            - month["tax_cents"]
            - interest
        )

        draw = 0
        repayment = 0
        if prefinancing < reserve:
            shortfall_to_reserve = reserve - prefinancing
            unused_limit = limit - debt
            draw = min(shortfall_to_reserve, unused_limit)
        elif prefinancing > reserve:
            surplus = prefinancing - reserve
            repayment = min(surplus, debt)

        ending_cash = prefinancing + draw - repayment
        ending_debt = debt + draw - repayment
        reserve_shortfall = max(0, reserve - ending_cash)

        # accounting identities (checked for every month)
        if ending_cash != prefinancing + draw - repayment:
            raise AssertionError(f"{name} {label}: cash roll-forward failed")
        if ending_debt != debt + draw - repayment:
            raise AssertionError(f"{name} {label}: debt roll-forward failed")
        if draw and repayment:
            raise AssertionError(f"{name} {label}: drew and repaid in the same month")
        if ending_debt > limit:
            raise AssertionError(f"{name} {label}: credit limit exceeded")
        if ending_debt < 0:
            raise AssertionError(f"{name} {label}: negative revolver debt")

        if first_reserve_breach is None and ending_cash < reserve:
            first_reserve_breach = label
        if first_negative_cash is None and ending_cash < 0:
            first_negative_cash = label
        if ending_debt > peak_debt:
            peak_debt = ending_debt

        rows.append(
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
                "reserve_shortfall_cents": reserve_shortfall,
            }
        )

        # roll the state forward
        carry_in = sales - collected_this_month
        cash = ending_cash
        debt = ending_debt

    return {
        "months": rows,
        "first_reserve_breach": first_reserve_breach,
        "first_negative_cash": first_negative_cash,
        "peak_debt_cents": peak_debt,
        "max_reserve_shortfall_cents": max(
            (row["reserve_shortfall_cents"] for row in rows), default=0
        ),
    }


def build_forecast(raw: Any) -> Dict[str, Any]:
    spec = validate_input(raw)
    return {
        "base": run_scenario(spec, "base"),
        "stress": run_scenario(spec, "stress"),
    }


def main(argv: List[str]) -> int:
    if len(argv) != 3:
        sys.stderr.write("usage: python forecast.py <input.json> <output.json>\n")
        return 2
    in_path, out_path = argv[1], argv[2]
    try:
        with open(in_path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as exc:
        sys.stderr.write(f"cannot read {in_path}: {exc}\n")
        return 1
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"{in_path} is not valid JSON: {exc}\n")
        return 1

    try:
        forecast = build_forecast(raw)
    except InputError as exc:
        sys.stderr.write(f"invalid input: {exc}\n")
        return 1

    try:
        with open(out_path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(forecast, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
    except OSError as exc:
        sys.stderr.write(f"cannot write {out_path}: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
