"""Independent checker: recomputes the plan with Decimal arithmetic and
cross-checks the produced forecast.json, including schema, rounding,
identities, credit bound, and the headline metrics used in BOARD.md."""
import json
from decimal import Decimal, ROUND_HALF_UP

inp = json.load(open("forecast-input.json", encoding="utf-8"))
out = json.load(open("forecast.json", encoding="utf-8"))
errors = []


def hu(amount, bps):
    exact = Decimal(amount) * Decimal(bps) / Decimal(10000)
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def half_up_probe():
    # brute-force small cases against the integer formula used in forecast.py
    import importlib.util
    spec = importlib.util.spec_from_file_location("fc", "forecast.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    bad = 0
    for amount in list(range(0, 400)) + [999_995, 1_000_005, 1_234_567, 2_499_999]:
        for bps in (0, 1, 35, 2500, 3500, 3999, 4000, 6000, 9999, 10000):
            if mod.round_bps(amount, bps) != hu(amount, bps):
                bad += 1
    return bad


probe_errors = half_up_probe()
if probe_errors:
    errors.append("round_bps mismatch vs Decimal in %d probes" % probe_errors)

P = inp
reserve = P["minimum_reserve_cents"]
limit = P["credit_limit_cents"]

if list(out.keys()) != ["base", "stress"]:
    errors.append("top-level keys are %r" % list(out.keys()))

for name in ("base", "stress"):
    sc = P["scenarios"][name]
    block = out[name]
    if list(block.keys()) != ["months", "first_reserve_breach", "first_negative_cash",
                              "peak_debt_cents", "max_reserve_shortfall_cents"]:
        errors.append("%s: block keys %r" % (name, list(block.keys())))
    cash, debt = P["opening_cash_cents"], P["opening_debt_cents"]
    peak = debt
    prev_sales = prev_coll = None
    for i, (src, row) in enumerate(zip(P["months"], block["months"])):
        if list(row.keys()) != ["month", "sales_cents", "receipts_cents", "variable_cost_cents",
                                "interest_cents", "prefinancing_cash_cents", "draw_cents",
                                "repayment_cents", "ending_cash_cents", "ending_debt_cents",
                                "reserve_shortfall_cents"]:
            errors.append("%s[%d]: row keys %r" % (name, i, list(row.keys())))
        if not all(isinstance(v, int) and not isinstance(v, bool) for k, v in row.items() if k != "month"):
            errors.append("%s[%d]: non-integer money" % (name, i))
        m = src["month"]
        if row["month"] != m:
            errors.append("%s: label %r != %r" % (name, row["month"], m))
        sales = hu(src["sales_cents"], sc["sales_bps"])
        coll = hu(sales, sc["same_month_collection_bps"])
        receipts = coll + (P["opening_receivables_cents"] if i == 0 else prev_sales - prev_coll)
        var = hu(sales, P["variable_cost_bps"])
        interest = hu(debt, P["monthly_interest_bps"])
        pre = cash + receipts - var - src["fixed_cost_cents"] - src["capex_cents"] - src["tax_cents"] - interest
        draw = repay = 0
        if pre < reserve:
            draw = min(reserve - pre, max(0, limit - debt))
        elif pre > reserve:
            repay = min(pre - reserve, debt)
        end_cash = pre + draw - repay
        end_debt = debt + draw - repay
        short = max(0, reserve - end_cash)
        expect = dict(month=m, sales_cents=sales, receipts_cents=receipts,
                      variable_cost_cents=var, interest_cents=interest,
                      prefinancing_cash_cents=pre, draw_cents=draw,
                      repayment_cents=repay, ending_cash_cents=end_cash,
                      ending_debt_cents=end_debt, reserve_shortfall_cents=short)
        for key, val in expect.items():
            if row[key] != val:
                errors.append("%s/%s: %s reported %r expected %r" % (name, m, key, row[key], val))
        if end_debt > limit:
            errors.append("%s/%s: credit bound broken" % (name, m))
        peak = max(peak, end_debt)
        cash, debt = end_cash, end_debt
        prev_sales, prev_coll = sales, coll
    first_breach = next((r["month"] for r in block["months"] if r["ending_cash_cents"] < reserve), None)
    first_neg = next((r["month"] for r in block["months"] if r["ending_cash_cents"] < 0), None)
    max_short = max(r["reserve_shortfall_cents"] for r in block["months"])
    for got, want, label in ((block["first_reserve_breach"], first_breach, "first_reserve_breach"),
                             (block["first_negative_cash"], first_neg, "first_negative_cash"),
                             (block["peak_debt_cents"], peak, "peak_debt_cents"),
                             (block["max_reserve_shortfall_cents"], max_short, "max_reserve_shortfall_cents")):
        if got != want:
            errors.append("%s: %s reported %r expected %r" % (name, label, got, want))
    # terminal cash reconciliation: opening + sum(cash flow) + net drawings
    flows = sum(r["receipts_cents"] - r["variable_cost_cents"] - s["fixed_cost_cents"]
                - s["capex_cents"] - s["tax_cents"] - r["interest_cents"]
                for r, s in zip(block["months"], P["months"]))
    net_draw = sum(r["draw_cents"] - r["repayment_cents"] for r in block["months"])
    if P["opening_cash_cents"] + flows + net_draw != block["months"][-1]["ending_cash_cents"]:
        errors.append("%s: cash-flow reconciliation failed" % name)

print(json.dumps({"errors": errors}, indent=2))
print("CHECK:", "PASS" if not errors else "FAIL")
