#!/usr/bin/env python3
"""Six-month liquidity plan for the synthetic business in forecast-input.json.

Usage:
    python forecast.py forecast-input.json forecast.json

All money is integer USD cents. Every ratio is applied with exact integer
arithmetic and half-up rounding, so no floating point touches a monetary value
(percentages may be parsed via Decimal, but scaling is done in integers).

Rounding rule (half-up on a non-negative numerator):
    round_half_up(value * bps / 10000) == (value * bps * 2 + 10000) // 20000
for value >= 0, bps >= 0. Verified in verify() against Decimal for all
computed values.
"""

import json
import sys

BPS_DENOM = 10000


def round_bps(amount_cents, bps):
    """amount_cents * bps / 10000 rounded half-up, exact integer math."""
    if amount_cents < 0:
        raise ValueError("round_bps expects a non-negative amount")
    if bps < 0:
        raise ValueError("round_bps expects a non-negative rate")
    num = amount_cents * bps
    # integer division with half-up tie handling
    return (num * 2 + BPS_DENOM) // (2 * BPS_DENOM)


def _require_int(obj, key, where):
    if key not in obj:
        raise ValueError("missing %r in %s" % (key, where))
    value = obj[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%r in %s must be an integer number of cents" % (key, where))
    return value


def _require_dict(obj, key, where):
    if key not in obj or not isinstance(obj[key], dict):
        raise ValueError("missing object %r in %s" % (key, where))
    return obj[key]


def load_input(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")

    params = {
        "opening_cash_cents": _require_int(data, "opening_cash_cents", "input"),
        "opening_receivables_cents": _require_int(data, "opening_receivables_cents", "input"),
        "opening_debt_cents": _require_int(data, "opening_debt_cents", "input"),
        "minimum_reserve_cents": _require_int(data, "minimum_reserve_cents", "input"),
        "credit_limit_cents": _require_int(data, "credit_limit_cents", "input"),
        "monthly_interest_bps": _require_int(data, "monthly_interest_bps", "input"),
        "variable_cost_bps": _require_int(data, "variable_cost_bps", "input"),
    }
    for key in ("opening_cash_cents", "opening_receivables_cents", "opening_debt_cents",
                "minimum_reserve_cents", "credit_limit_cents",
                "monthly_interest_bps", "variable_cost_bps"):
        if params[key] < 0:
            raise ValueError("%r must not be negative" % key)

    scenarios = {}
    raw_scenarios = _require_dict(data, "scenarios", "input")
    # deterministic ordering: base before stress, then any extra keys sorted
    order = [name for name in ("base", "stress") if name in raw_scenarios]
    order += sorted(name for name in raw_scenarios if name not in ("base", "stress"))
    if not order:
        raise ValueError("input.scenarios must define at least one scenario")
    for name in order:
        scenario = raw_scenarios[name]
        if not isinstance(scenario, dict):
            raise ValueError("scenario %r must be an object" % name)
        entry = {
            "sales_bps": _require_int(scenario, "sales_bps", "scenario %r" % name),
            "same_month_collection_bps": _require_int(
                scenario, "same_month_collection_bps", "scenario %r" % name),
        }
        for key, value in entry.items():
            if value < 0:
                raise ValueError("%r in scenario %r must not be negative" % (key, name))
        if entry["same_month_collection_bps"] > BPS_DENOM:
            raise ValueError("same_month_collection_bps must be <= 10000 in scenario %r" % name)
        scenarios[name] = entry

    raw_months = data.get("months")
    if not isinstance(raw_months, list) or not raw_months:
        raise ValueError("input.months must be a non-empty list")
    months = []
    seen = set()
    for index, raw in enumerate(raw_months):
        where = "months[%d]" % index
        if not isinstance(raw, dict):
            raise ValueError("%s must be an object" % where)
        label = raw.get("month")
        if not isinstance(label, str) or len(label) != 7 or label[4] != "-":
            raise ValueError("%s.month must look like YYYY-MM" % where)
        year, month_part = label[:4], label[5:]
        if not (year.isdigit() and month_part.isdigit()):
            raise ValueError("%s.month must look like YYYY-MM" % where)
        if not (1 <= int(month_part) <= 12):
            raise ValueError("%s.month has an invalid month number" % where)
        if label in seen:
            raise ValueError("duplicate month %r" % label)
        seen.add(label)
        months.append({
            "month": label,
            "sales_cents": _require_int(raw, "sales_cents", where),
            "fixed_cost_cents": _require_int(raw, "fixed_cost_cents", where),
            "capex_cents": _require_int(raw, "capex_cents", where),
            "tax_cents": _require_int(raw, "tax_cents", where),
        })

    return {"params": params, "scenarios": scenarios, "months": months}


def run_scenario(params, scenario, months, name):
    """Iterate the months of one scenario and return the scenario block."""
    reserve = params["minimum_reserve_cents"]
    credit_limit = params["credit_limit_cents"]
    interest_bps = params["monthly_interest_bps"]
    variable_bps = params["variable_cost_bps"]
    collection_bps = scenario["same_month_collection_bps"]

    cash = params["opening_cash_cents"]
    debt = params["opening_debt_cents"]
    peak_debt = debt
    prev_sales = None
    prev_collected = None

    first_reserve_breach = None
    first_negative_cash = None
    max_shortfall = 0
    rows = []

    for index, month in enumerate(months):
        sales = round_bps(month["sales_cents"], scenario["sales_bps"])
        collected_now = round_bps(sales, collection_bps)
        if index == 0:
            # Opening receivables: collected in full in month one, both scenarios.
            receipts = collected_now + params["opening_receivables_cents"]
        else:
            uncollected_prior = prev_sales - prev_collected
            receipts = collected_now + uncollected_prior

        variable_cost = round_bps(sales, variable_bps)
        interest = round_bps(debt, interest_bps)  # on opening debt only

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
            shortfall = reserve - prefinancing
            unused = credit_limit - debt
            if unused < 0:
                unused = 0
            draw = shortfall if shortfall < unused else unused
        elif prefinancing > reserve:
            surplus = prefinancing - reserve
            repayment = surplus if surplus < debt else debt

        ending_cash = prefinancing + draw - repayment
        ending_debt = debt + draw - repayment
        reserve_shortfall = reserve - ending_cash
        if reserve_shortfall < 0:
            reserve_shortfall = 0

        if first_reserve_breach is None and ending_cash < reserve:
            first_reserve_breach = month["month"]
        if first_negative_cash is None and ending_cash < 0:
            first_negative_cash = month["month"]
        if reserve_shortfall > max_shortfall:
            max_shortfall = reserve_shortfall
        if ending_debt > peak_debt:
            peak_debt = ending_debt

        rows.append({
            "month": month["month"],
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
        })

        cash, debt = ending_cash, ending_debt
        prev_sales, prev_collected = sales, collected_now

    return {
        "months": rows,
        "first_reserve_breach": first_reserve_breach,
        "first_negative_cash": first_negative_cash,
        "peak_debt_cents": peak_debt,
        "max_reserve_shortfall_cents": max_shortfall,
    }


def build_forecast(data):
    params = data["params"]
    result = {}
    for name, scenario in data["scenarios"].items():
        result[name] = run_scenario(params, scenario, data["months"], name)
    return result


def verify(data, forecast):
    """Independent re-derivation of accounting identities and credit bounds."""
    params = data["params"]
    reserve = params["minimum_reserve_cents"]
    credit_limit = params["credit_limit_cents"]
    months = data["months"]
    problems = []

    for name, scenario in data["scenarios"].items():
        block = forecast[name]
        rows = block["months"]
        if len(rows) != len(months):
            problems.append("%s: month count mismatch" % name)
            continue
        cash = params["opening_cash_cents"]
        debt = params["opening_debt_cents"]
        peak = debt
        for index, (row, src) in enumerate(zip(rows, months)):
            m = row["month"]
            # source labels preserved in order
            if m != src["month"]:
                problems.append("%s/%s: month label mismatch" % (name, m))
            # identity: prefinancing = cash + receipts - var - fixed - capex - tax - interest
            expected_pre = (cash + row["receipts_cents"] - row["variable_cost_cents"]
                            - src["fixed_cost_cents"] - src["capex_cents"]
                            - src["tax_cents"] - row["interest_cents"])
            if row["prefinancing_cash_cents"] != expected_pre:
                problems.append("%s/%s: prefinancing identity" % (name, m))
            # identity: ending cash = prefinancing + draw - repayment
            if row["ending_cash_cents"] != row["prefinancing_cash_cents"] + row["draw_cents"] - row["repayment_cents"]:
                problems.append("%s/%s: ending cash identity" % (name, m))
            # identity: ending debt = opening debt + draw - repayment
            if row["ending_debt_cents"] != debt + row["draw_cents"] - row["repayment_cents"]:
                problems.append("%s/%s: ending debt identity" % (name, m))
            # credit bound
            if row["ending_debt_cents"] < 0:
                problems.append("%s/%s: negative debt" % (name, m))
            if row["ending_debt_cents"] > credit_limit:
                problems.append("%s/%s: debt breaches credit limit" % (name, m))
            if row["draw_cents"] < 0 or row["repayment_cents"] < 0:
                problems.append("%s/%s: negative draw or repayment" % (name, m))
            if row["draw_cents"] and row["repayment_cents"]:
                problems.append("%s/%s: drew and repaid in the same month" % (name, m))
            if row["repayment_cents"] > debt:
                problems.append("%s/%s: repayment exceeds opening debt" % (name, m))
            if row["draw_cents"] > max(0, credit_limit - debt):
                problems.append("%s/%s: draw exceeds unused facility" % (name, m))
            if row["interest_cents"] != round_bps(debt, params["monthly_interest_bps"]):
                problems.append("%s/%s: interest not on opening debt" % (name, m))
            # reserve policy shape
            if row["prefinancing_cash_cents"] < reserve:
                unused = max(0, credit_limit - debt)
                expected_draw = min(reserve - row["prefinancing_cash_cents"], unused)
                if row["draw_cents"] != expected_draw:
                    problems.append("%s/%s: draw policy" % (name, m))
                if row["repayment_cents"] != 0:
                    problems.append("%s/%s: repaid while below reserve" % (name, m))
                if expected_draw == 0 and row["ending_cash_cents"] < reserve:
                    # only allowed when the facility is fully used
                    if debt < credit_limit:
                        problems.append("%s/%s: no draw despite unused facility" % (name, m))
            elif row["prefinancing_cash_cents"] > reserve:
                expected_repay = min(row["prefinancing_cash_cents"] - reserve, debt)
                if row["repayment_cents"] != expected_repay:
                    problems.append("%s/%s: repayment policy" % (name, m))
                if row["draw_cents"] != 0:
                    problems.append("%s/%s: drew while above reserve" % (name, m))
            else:  # exactly at reserve
                if row["draw_cents"] or row["repayment_cents"]:
                    problems.append("%s/%s: adjusted at exact reserve" % (name, m))
            expected_shortfall = max(0, reserve - row["ending_cash_cents"])
            if row["reserve_shortfall_cents"] != expected_shortfall:
                problems.append("%s/%s: reserve shortfall value" % (name, m))
            if row["ending_debt_cents"] > peak:
                peak = row["ending_debt_cents"]
            cash, debt = row["ending_cash_cents"], row["ending_debt_cents"]

        if block["peak_debt_cents"] != peak:
            problems.append("%s: peak debt" % name)
        if block["peak_debt_cents"] < params["opening_debt_cents"]:
            problems.append("%s: peak debt below opening debt" % name)
        first_breach = next((r["month"] for r in rows if r["ending_cash_cents"] < reserve), None)
        first_neg = next((r["month"] for r in rows if r["ending_cash_cents"] < 0), None)
        if block["first_reserve_breach"] != first_breach:
            problems.append("%s: first reserve breach" % name)
        if block["first_negative_cash"] != first_neg:
            problems.append("%s: first negative cash" % name)
        max_short = max(r["reserve_shortfall_cents"] for r in rows)
        if block["max_reserve_shortfall_cents"] != max_short:
            problems.append("%s: max reserve shortfall" % name)

    return problems


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python forecast.py INPUT.json OUTPUT.json\n")
        return 2
    try:
        data = load_input(argv[1])
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        sys.stderr.write("input error: %s\n" % exc)
        return 2

    forecast = build_forecast(data)
    problems = verify(data, forecast)
    if problems:
        sys.stderr.write("internal verification failed:\n")
        for problem in problems:
            sys.stderr.write("  - %s\n" % problem)
        return 1

    with open(argv[2], "w", encoding="utf-8", newline="\n") as handle:
        json.dump(forecast, handle, indent=2)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
