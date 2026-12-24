#!/usr/bin/env python3
"""Independent verification of forecast.json against SPEC.md (supporting file)."""
import json
import sys

DEN = 10000


def bps(amount, rate):
    q, r = divmod(abs(amount) * rate, DEN)
    if r * 2 >= DEN:
        q += 1
    return q if amount >= 0 else -q


def expected(inp, scen):
    s = inp["scenarios"][scen]
    cash = inp["opening_cash_cents"]
    debt = inp["opening_debt_cents"]
    prior = inp["opening_receivables_cents"]
    rows = []
    first_breach = first_neg = None
    peak = debt
    max_short = 0
    for m in inp["months"]:
        sales = bps(m["sales_cents"], s["sales_bps"])
        same = bps(sales, s["same_month_collection_bps"])
        receipts = same + prior
        var = bps(sales, inp["variable_cost_bps"])
        interest = bps(debt, inp["monthly_interest_bps"])
        pre = cash + receipts - var - m["fixed_cost_cents"] - m["capex_cents"] - m["tax_cents"] - interest
        draw = repay = 0
        reserve = inp["minimum_reserve_cents"]
        if pre < reserve:
            draw = min(reserve - pre, max(0, inp["credit_limit_cents"] - debt))
        elif pre > reserve:
            repay = min(pre - reserve, debt)
        assert not (draw and repay)
        end_cash = pre + draw - repay
        end_debt = debt + draw - repay
        short = max(0, reserve - end_cash)
        rows.append({
            "month": m["month"], "sales_cents": sales, "receipts_cents": receipts,
            "variable_cost_cents": var, "interest_cents": interest,
            "prefinancing_cash_cents": pre, "draw_cents": draw,
            "repayment_cents": repay, "ending_cash_cents": end_cash,
            "ending_debt_cents": end_debt, "reserve_shortfall_cents": short,
        })
        if first_breach is None and end_cash < reserve:
            first_breach = m["month"]
        if first_neg is None and end_cash < 0:
            first_neg = m["month"]
        peak = max(peak, end_debt)
        max_short = max(max_short, short)
        cash, debt, prior = end_cash, end_debt, sales - same
    return {
        "months": rows, "first_reserve_breach": first_breach,
        "first_negative_cash": first_neg, "peak_debt_cents": peak,
        "max_reserve_shortfall_cents": max_short,
    }


def main():
    inp = json.load(open("forecast-input.json", encoding="utf-8"))
    out = json.load(open("forecast.json", encoding="utf-8"))
    assert set(out.keys()) == {"base", "stress"}, out.keys()
    fields = ["month", "sales_cents", "receipts_cents", "variable_cost_cents",
              "interest_cents", "prefinancing_cash_cents", "draw_cents",
              "repayment_cents", "ending_cash_cents", "ending_debt_cents",
              "reserve_shortfall_cents"]
    limit = inp["credit_limit_cents"]
    reserve = inp["minimum_reserve_cents"]
    checks = 0
    for scen in ("base", "stress"):
        exp = expected(inp, scen)
        got = out[scen]
        assert set(got.keys()) == {"months", "first_reserve_breach", "first_negative_cash",
                                   "peak_debt_cents", "max_reserve_shortfall_cents"}
        assert got == exp, f"{scen} mismatch"
        checks += 1
        opening_debt = inp["opening_debt_cents"]
        for i, row in enumerate(got["months"]):
            assert set(row.keys()) == set(fields)
            for k in fields[1:]:
                assert isinstance(row[k], int) and not isinstance(row[k], bool)
            # M2 ending-cash identity and debt identity.
            assert row["prefinancing_cash_cents"] + row["draw_cents"] - row["repayment_cents"] == row["ending_cash_cents"]
            assert opening_debt + row["draw_cents"] - row["repayment_cents"] == row["ending_debt_cents"]
            # Credit bound, never both, caps.
            assert row["ending_debt_cents"] <= limit
            assert row["ending_debt_cents"] >= 0
            assert row["draw_cents"] == 0 or row["repayment_cents"] == 0
            assert row["draw_cents"] <= max(0, limit - opening_debt)
            assert row["repayment_cents"] <= opening_debt
            # Interest on opening debt.
            assert row["interest_cents"] == bps(opening_debt, inp["monthly_interest_bps"])
            # Shortfall definition and indicators.
            assert row["reserve_shortfall_cents"] == max(0, reserve - row["ending_cash_cents"])
            checks += 1
            opening_debt = row["ending_debt_cents"]
        assert got["peak_debt_cents"] == max([inp["opening_debt_cents"]] + [r["ending_debt_cents"] for r in got["months"]])
        assert got["max_reserve_shortfall_cents"] == max([0] + [r["reserve_shortfall_cents"] for r in got["months"]])
        breach = next((r["month"] for r in got["months"] if r["ending_cash_cents"] < reserve), None)
        neg = next((r["month"] for r in got["months"] if r["ending_cash_cents"] < 0), None)
        assert got["first_reserve_breach"] == breach
        assert got["first_negative_cash"] == neg
    print(f"OK: both scenarios match independent recomputation; {checks} month/scenario checks plus summary pointers and accounting identities passed")


if __name__ == "__main__":
    main()
