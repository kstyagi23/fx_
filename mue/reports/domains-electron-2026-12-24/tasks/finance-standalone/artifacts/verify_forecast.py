#!/usr/bin/env python3
"""Independent audit of forecast.json against forecast-input.json.

Recomputes both scenarios with a second, deliberately different implementation
(decimal.Decimal with ROUND_HALF_UP), then checks the accounting identities,
the credit bound, the reserve/negative-cash flags, and a harness of the
delivered JSON shape. Finally sizes the facility that would hold the reserve
in the stress case (hypothetical, clearly separated from the capped forecast).

Usage: python verify_forecast.py [forecast-input.json] [forecast.json]
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal, ROUND_HALF_UP

BPS = Decimal(10000)


def hu(value: Decimal, bps: int) -> int:
    """Half-up integer cent rounding of value * bps / 10000."""
    scaled = (value * Decimal(bps) / BPS).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return int(scaled)


def recompute(inp: dict, name: str, credit_limit: int):
    sc = inp["scenarios"][name]
    reserve = inp["minimum_reserve_cents"]
    cash = inp["opening_cash_cents"]
    debt = inp["opening_debt_cents"]
    carry = inp["opening_receivables_cents"]
    rows = []
    for m in inp["months"]:
        sales = hu(Decimal(m["sales_cents"]), sc["sales_bps"])
        collected = hu(Decimal(sales), sc["same_month_collection_bps"])
        receipts = collected + carry
        var = hu(Decimal(sales), inp["variable_cost_bps"])
        interest = hu(Decimal(debt), inp["monthly_interest_bps"])
        pre = (
            cash
            + receipts
            - var
            - m["fixed_cost_cents"]
            - m["capex_cents"]
            - m["tax_cents"]
            - interest
        )
        draw = repay = 0
        if pre < reserve:
            draw = min(reserve - pre, credit_limit - debt)
        elif pre > reserve:
            repay = min(pre - reserve, debt)
        end_cash = pre + draw - repay
        end_debt = debt + draw - repay
        rows.append(
            {
                "month": m["month"],
                "sales_cents": sales,
                "receipts_cents": receipts,
                "variable_cost_cents": var,
                "interest_cents": interest,
                "prefinancing_cash_cents": pre,
                "draw_cents": draw,
                "repayment_cents": repay,
                "ending_cash_cents": end_cash,
                "ending_debt_cents": end_debt,
                "reserve_shortfall_cents": max(0, reserve - end_cash),
                "_cash_in": cash,
                "_debt_in": debt,
            }
        )
        carry = sales - collected
        cash, debt = end_cash, end_debt
    return rows


def main() -> int:
    in_path = sys.argv[1] if len(sys.argv) > 1 else "forecast-input.json"
    out_path = sys.argv[2] if len(sys.argv) > 2 else "forecast.json"
    inp = json.load(open(in_path, encoding="utf-8"))
    got = json.load(open(out_path, encoding="utf-8"))

    failures = []
    reserve = inp["minimum_reserve_cents"]
    limit = inp["credit_limit_cents"]
    checks = 0

    if set(got.keys()) != {"base", "stress"}:
        failures.append(f"top-level keys are {sorted(got.keys())}")

    for name in ("base", "stress"):
        rows = recompute(inp, name, limit)
        block = got[name]
        if len(block["months"]) != len(rows):
            failures.append(f"{name}: month count mismatch")
            continue
        for exp, act in zip(rows, block["months"]):
            checks += 1
            for key in (
                "month",
                "sales_cents",
                "receipts_cents",
                "variable_cost_cents",
                "interest_cents",
                "prefinancing_cash_cents",
                "draw_cents",
                "repayment_cents",
                "ending_cash_cents",
                "ending_debt_cents",
                "reserve_shortfall_cents",
            ):
                if exp[key] != act[key]:
                    failures.append(
                        f"{name} {exp['month']} {key}: computed {exp[key]} != json {act[key]}"
                    )
            # accounting identities straight off the delivered numbers
            checks += 4
            if act["ending_cash_cents"] != (
                act["prefinancing_cash_cents"] + act["draw_cents"] - act["repayment_cents"]
            ):
                failures.append(f"{name} {exp['month']}: cash identity violated")
            if act["ending_debt_cents"] != exp["_debt_in"] + act["draw_cents"] - act["repayment_cents"]:
                failures.append(f"{name} {exp['month']}: debt identity violated")
            if act["draw_cents"] and act["repayment_cents"]:
                failures.append(f"{name} {exp['month']}: drew and repaid together")
            if act["ending_debt_cents"] > limit or act["ending_debt_cents"] < 0:
                failures.append(f"{name} {exp['month']}: debt outside 0..credit_limit")
            if act["reserve_shortfall_cents"] != max(0, reserve - act["ending_cash_cents"]):
                failures.append(f"{name} {exp['month']}: reserve_shortfall mis-defined")
            # cash continuity between months
            if act["prefinancing_cash_cents"] != (
                exp["_cash_in"]
                + act["receipts_cents"]
                - act["variable_cost_cents"]
                - act["interest_cents"]
                - dict(
                    zip(
                        [m["month"] for m in inp["months"]],
                        [m["fixed_cost_cents"] + m["capex_cents"] + m["tax_cents"] for m in inp["months"]],
                    )
                )[exp["month"]]
            ):
                failures.append(f"{name} {exp['month']}: prefinancing build-up violated")

        breach = next((r["month"] for r in block["months"] if r["ending_cash_cents"] < reserve), None)
        negative = next((r["month"] for r in block["months"] if r["ending_cash_cents"] < 0), None)
        peak = max([inp["opening_debt_cents"]] + [r["ending_debt_cents"] for r in block["months"]])
        max_short = max(r["reserve_shortfall_cents"] for r in block["months"])
        checks += 4
        if block["first_reserve_breach"] != breach:
            failures.append(f"{name}: first_reserve_breach {block['first_reserve_breach']} != {breach}")
        if block["first_negative_cash"] != negative:
            failures.append(f"{name}: first_negative_cash {block['first_negative_cash']} != {negative}")
        if block["peak_debt_cents"] != peak:
            failures.append(f"{name}: peak_debt_cents {block['peak_debt_cents']} != {peak}")
        if block["max_reserve_shortfall_cents"] != max_short:
            failures.append(f"{name}: max_reserve_shortfall {block['max_reserve_shortfall_cents']} != {max_short}")

    # ---- hypothetical: facility size that holds the reserve in stress ------
    hypothetical = {}
    for extra_limit in (0, 1_620_000, 2_000_000, 4_000_000, 6_000_000):
        rows = recompute(inp, "stress", limit + extra_limit)
        hypothetical[limit + extra_limit] = {
            "peak_debt_cents": max(r["ending_debt_cents"] for r in rows),
            "min_ending_cash_cents": min(r["ending_cash_cents"] for r in rows),
            "max_reserve_shortfall_cents": max(r["reserve_shortfall_cents"] for r in rows),
            "ending_debt_cents": rows[-1]["ending_debt_cents"],
            "ending_cash_cents": rows[-1]["ending_cash_cents"],
            "total_interest_cents": sum(r["interest_cents"] for r in rows),
        }

    print(f"checks_run={checks} failures={len(failures)}")
    for f in failures:
        print("FAIL:", f)
    print("stress_facility_sizing_hypothetical:")
    for cap, stats in hypothetical.items():
        print(f"  limit={cap}: {stats}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
