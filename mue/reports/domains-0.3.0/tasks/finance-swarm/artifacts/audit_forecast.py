"""Independent re-derivation + invariant audit of forecast.json.

Deliberately written differently from forecast.py (fraction-based, no asserts
imported from the model) so agreement is real corroboration, not a repeat.
"""
import json
from fractions import Fraction

data = json.load(open("forecast-input.json"))
out = json.load(open("forecast.json"))


def hu(x: Fraction) -> int:
    # half-up on exact rationals
    n, d = x.numerator, x.denominator
    q = (2 * n + d) // (2 * d)  # floor((x + 1/2)) for exact positive/negative
    return q


fail = []
for name, sc in data["scenarios"].items():
    print(f"== {name} ==")
    cash, debt = data["opening_cash_cents"], data["opening_debt_cents"]
    prev_rem = None
    resid = data["opening_receivables_cents"]
    for i, row in enumerate(data["months"]):
        m = out[name]["months"][i]
        sales = hu(Fraction(row["sales_cents"] * sc["sales_bps"], 10000))
        cur = hu(Fraction(sales * sc["same_month_collection_bps"], 10000))
        rem = sales - cur
        recv = cur + (data["opening_receivables_cents"] if prev_rem is None else prev_rem)
        prev_rem = rem
        vc = hu(Fraction(sales * data["variable_cost_bps"], 10000))
        it = hu(Fraction(debt * data["monthly_interest_bps"], 10000))
        pref = cash + recv - vc - row["fixed_cost_cents"] - row["capex_cents"] - row["tax_cents"] - it
        res = data["minimum_reserve_cents"]
        draw = repay = 0
        if pref < res:
            draw = min(res - pref, max(data["credit_limit_cents"] - debt, 0))
        elif pref > res:
            repay = min(pref - res, max(debt, 0))
        ec, ed = pref + draw - repay, debt + draw - repay
        sf = max(0, res - ec)
        exp = dict(sales_cents=sales, receipts_cents=recv, variable_cost_cents=vc,
                   interest_cents=it, prefinancing_cash_cents=pref, draw_cents=draw,
                   repayment_cents=repay, ending_cash_cents=ec, ending_debt_cents=ed,
                   reserve_shortfall_cents=sf, month=row["month"])
        for k, v in exp.items():
            if m.get(k) != v:
                fail.append(f"{name} {row['month']} {k}: file={m.get(k)} recomputed={v}")
        resid += recv - sales  # cash-basis receivables roll (should stay >= 0)
        print(f"  {row['month']} sales={sales} recv={recv} (cur {cur} + carry "
              f"{recv-cur}) vc={vc} int={it} pref={pref} draw={draw} repay={repay} "
              f"cash={ec} debt={ed} sf={sf}")
        cash, debt = ec, ed
    # ledger: total receipts should equal total sales plus opening receivables (all collected)
    # Receipts = opening AR + all sales collected inside the horizon; the final
    # uncollected remainder (June sales) is still receivable beyond month 6.
    mon_all = out[name]["months"]
    tot_sales = sum(mm["sales_cents"] for mm in mon_all)
    tot_recv = sum(mm["receipts_cents"] for mm in mon_all)
    last = mon_all[-1]
    tail = last["sales_cents"] - hu(Fraction(last["sales_cents"] * sc["same_month_collection_bps"], 10000))
    print(f"  total sales {tot_sales} + opening AR {data['opening_receivables_cents']} - "
          f"June remainder {tail} = {tot_sales + data['opening_receivables_cents'] - tail} "
          f"vs total receipts {tot_recv}")
    if tot_recv != tot_sales + data["opening_receivables_cents"] - tail:
        fail.append(f"{name}: receipt ledger mismatch")
    # summary checks
    mon = out[name]["months"]
    fbreach = next((x["month"] for x in mon if x["ending_cash_cents"] < data["minimum_reserve_cents"]), None)
    fneg = next((x["month"] for x in mon if x["ending_cash_cents"] < 0), None)
    peak = max([data["opening_debt_cents"]] + [x["ending_debt_cents"] for x in mon])
    msf = max(x["reserve_shortfall_cents"] for x in mon)
    for key, val in (("first_reserve_breach", fbreach), ("first_negative_cash", fneg),
                     ("peak_debt_cents", peak), ("max_reserve_shortfall_cents", msf)):
        if out[name][key] != val:
            fail.append(f"{name} {key}: file={out[name][key]} recomputed={val}")
    # invariants
    for x in mon:
        assert x["ending_cash_cents"] == x["prefinancing_cash_cents"] + x["draw_cents"] - x["repayment_cents"]
        assert x["ending_debt_cents"] <= data["credit_limit_cents"]
        assert not (x["draw_cents"] and x["repayment_cents"])
        assert x["ending_debt_cents"] >= 0
    print(f"  breach={fbreach} neg={fneg} peak_debt={peak} max_sf={msf}")

print("\nMISMATCHES:" if fail else "\nALL CHECKS PASS")
for f in fail:
    print(" ", f)
