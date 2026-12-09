import json
d = json.load(open("forecast.json", encoding="utf-8"))
for s in d:
    print(s, d[s]["first_reserve_breach"], d[s]["first_negative_cash"],
          d[s]["peak_debt_cents"], d[s]["max_reserve_shortfall_cents"])
    cum = None
    for r in d[s]["months"]:
        print("  ", r["month"], r["sales_cents"], r["receipts_cents"], r["variable_cost_cents"],
              r["interest_cents"], r["prefinancing_cash_cents"], r["draw_cents"],
              r["repayment_cents"], r["ending_cash_cents"], r["ending_debt_cents"],
              r["reserve_shortfall_cents"])
