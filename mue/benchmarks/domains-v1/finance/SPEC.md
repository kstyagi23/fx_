# Six-month liquidity plan

The synthetic business in `forecast-input.json` needs base and stress forecasts.
All money is integer USD cents. Write a standard-library CLI:

```text
python forecast.py forecast-input.json forecast.json
```

Compute each scenario independently, starting from the same opening cash and
debt. Iterate the input months in order:

1. Scenario sales = nominal monthly sales * scenario `sales_bps` / 10000,
   rounded half-up to cents.
2. Current receipts = current scenario sales * `same_month_collection_bps`
   / 10000, half-up. Add the **uncollected remainder** of the previous
   month's scenario sales, or the opening receivables in the first month.
   Opening receivables are collected in full in month one in both scenarios.
   There is no other bad debt or collection outside this rule.
3. Variable costs = current scenario sales * `variable_cost_bps` / 10000,
   half-up, paid in the current month. Fixed costs, capex, and tax are input
   amounts, unchanged by the scenario.
4. Interest = **opening** revolver debt * monthly interest bps / 10000,
   half-up, paid this month. New drawings start accruing next month.
5. `prefinancing_cash` = opening cash + receipts - variable costs - fixed
   costs - capex - tax - interest.
6. If this is below the minimum reserve, draw the lesser of the shortfall
   and the unused credit limit. If above the reserve, repay the lesser of
   the surplus and opening debt. Never draw and repay in the same month.
7. Ending cash = prefinancing cash + draw - repayment. Ending debt =
   opening debt + draw - repayment. These become next month's openings.
8. Reserve shortfall = max(0, minimum reserve - ending cash). Negative cash
   is allowed in the forecast to expose an unfunded gap; do not silently add
   financing above the credit limit.

`forecast.json` must have top-level keys `base` and `stress`. Each contains:

```text
{
  "months": [
    {"month": "YYYY-MM", "sales_cents": integer, "receipts_cents": integer,
     "variable_cost_cents": integer, "interest_cents": integer,
     "prefinancing_cash_cents": integer, "draw_cents": integer,
     "repayment_cents": integer, "ending_cash_cents": integer,
     "ending_debt_cents": integer, "reserve_shortfall_cents": integer}
  ],
  "first_reserve_breach": "YYYY-MM" or null,
  "first_negative_cash": "YYYY-MM" or null,
  "peak_debt_cents": integer,
  "max_reserve_shortfall_cents": integer
}
```

Report the first month strictly below reserve and strictly below zero,
respectively. `peak_debt_cents` includes opening debt. The maximum reserve
shortfall is a gap **under this capped facility**, not a recomputed forecast
with a hypothetical larger interest-bearing facility.

Deliver the reusable script, computed JSON, and `BOARD.md` explaining liquidity,
the principal driver, mitigations, and assumptions. Distinguish a reserve breach
from inability to maintain nonnegative cash. Cite months and amounts. Verify
the accounting identities and credit bound.
