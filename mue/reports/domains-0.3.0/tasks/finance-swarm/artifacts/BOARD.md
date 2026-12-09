# Six-Month Liquidity Plan — Board Summary (2027-01 … 2027-06)

Prepared from `forecast-input.json` by `forecast.py` (integer cents, half-up
rounding). Reproduce with:

```
python forecast.py forecast-input.json forecast.json
python audit_forecast.py
```

All figures are computed from the model, not estimated. This is the operating
plan as specified: base (full sales, 60% same-month collection) and stress
(80% sales, 40% same-month collection), against a $20,000 revolver-equivalent
credit line of **2,000,000 cents** and a **1,500,000 cent** minimum reserve,
opening cash 4,000,000 and opening receivables 1,600,000.

---

## 1. Headline result

| | Base | Stress |
|---|---|---|
| Ending cash, June 2027 | 4,752,372 | 1,220,000 |
| Lowest ending cash | 1,500,000 (Feb, Mar) | **−120,000 (Mar)** |
| First month below reserve (1,500,000) | **none** | **2027-02** |
| First month with negative cash | **none** | **2027-03** |
| Peak revolver debt | 1,275,000 | **2,000,000 (limit)** |
| Max reserve shortfall under capped facility | 0 | **1,620,000** |

Base case: liquidity stays at or above the reserve every month without ever
breaching it. Stress case: the facility is fully drawn in February, cash turns
negative in March, and the company finishes June still below the reserve.

## 2. Base case — self-funding after a one-month peak

| Month | Sales | Receipts | Variable | Interest | Prefin. | Draw | Repay | End cash | End debt |
|---|---|---|---|---|---|---|---|---|---|
| 2027-01 | 5,000,000 | 4,600,000 | 1,750,000 | 0 | 4,250,000 | 0 | 0 | 4,250,000 | 0 |
| 2027-02 | 5,500,000 | 5,300,000 | 1,925,000 | 0 | 225,000 | 1,275,000 | 0 | 1,500,000 | 1,275,000 |
| 2027-03 | 6,000,000 | 5,800,000 | 2,100,000 | 12,750 | 1,787,250 | 0 | 287,250 | 1,500,000 | 987,750 |
| 2027-04 | 6,500,000 | 6,300,000 | 2,275,000 | 9,878 | 2,915,122 | 0 | 987,750 | 1,927,372 | 0 |
| 2027-05 | 7,000,000 | 6,800,000 | 2,450,000 | 0 | 3,677,372 | 0 | 0 | 3,677,372 | 0 |
| 2027-06 | 7,500,000 | 7,300,000 | 2,625,000 | 0 | 4,752,372 | 0 | 0 | 4,752,372 | 0 |

The February need is entirely the 4,800,000 capex item against a
working-capital trough; the facility is repaid in full by April and the
revolver is idle for the last two months. That capex payment is the single
largest discretionary outflow in the plan and the reason the base case touches
its floor exactly rather than comfortably clearing it.

## 3. Stress case — the funding gap

| Month | Sales | Receipts | Variable | Interest | Prefin. | Draw | Repay | End cash | End debt | Shortfall |
|---|---|---|---|---|---|---|---|---|---|---|
| 2027-01 | 4,000,000 | 3,200,000 | 1,400,000 | 0 | 3,200,000 | 0 | 0 | 3,200,000 | 0 | 0 |
| 2027-02 | 4,400,000 | 4,160,000 | 1,540,000 | 0 | −1,580,000 | 2,000,000 | 0 | 420,000 | 2,000,000 | 1,080,000 |
| 2027-03 | 4,800,000 | 4,560,000 | 1,680,000 | 20,000 | −120,000 | 0 | 0 | **−120,000** | 2,000,000 | 1,620,000 |
| 2027-04 | 5,200,000 | 4,960,000 | 1,820,000 | 20,000 | 400,000 | 0 | 0 | 400,000 | 2,000,000 | 1,100,000 |
| 2027-05 | 5,600,000 | 5,360,000 | 1,960,000 | 20,000 | 1,180,000 | 0 | 0 | 1,180,000 | 2,000,000 | 320,000 |
| 2027-06 | 6,000,000 | 5,760,000 | 2,100,000 | 20,000 | 1,220,000 | 0 | 0 | 1,220,000 | 2,000,000 | 280,000 |

By June the stress case has recovered to positive cash (1,220,000) but is still
280,000 short of the reserve and still carries the full 2,000,000 revolver, on
which it pays 20,000 per month of interest — the debt cannot be repaid inside
the horizon because every month's cash generation is absorbed by the reserve
cushion.

**Reserve breach vs. negative cash are different events.** In the stress case
the company violates its *policy* floor in **February 2027** (ending cash
420,000 against a 1,500,000 reserve) and only becomes *unable to pay* in
**March 2027** (ending cash −120,000). February is curable with committed
liquidity; March is not. The two months must not be reported as one event:
a reserve breach is an internal covenant-style tripwire, a negative balance is
a payment default.

## 4. Principal driver

The dominant driver of the stress gap is **receivables collection, not volume
or cost**. Holding everything else constant:

- Stress sales are 80% of nominal, so monthly sales fall by 20%, and variable
  costs fall with them (35% of sales). The gross margin lost to volume is
  therefore much smaller than the cash lost to collection.
- Same-month collection drops from 60% to 40%, which pushes each month's
  uncollected remainder up (e.g. February: 2,400,000 carried vs 2,000,000 in
  base). The receipts ledger confirms the mechanics: over the six months the
  stress case converts 30,000,000 of sales plus 1,600,000 of opening
  receivables into 28,000,000 of receipts, leaving a 3,600,000 remainder
  outstanding at the horizon (base: 36,100,000 of receipts and a 3,000,000
  remainder).

The timing effect compounds at exactly the wrong moment: the collection lag
peaks in the same February window in which the 4,800,000 capex payment falls
due. That coincidence — a working-capital squeeze landing on a lumpy
discretionary outflow — is what exhausts the facility. The 20,000 per month
of interest on a fully drawn line is a secondary, second-order cost
(120,000 over five months), not the cause of the shortfall.

## 5. Mitigations, in order of preference

1. **Defer or stage February capex.** It is the only discretionary 4,800,000
   outflow in the plan. Moving even half of it past June removes the base-case
   draw entirely and roughly halves the stress gap. This is the cheapest and
   most controllable lever.
2. **Accelerate collections / shorten terms.** The stress case needs each
   month's same-month collection to be closer to the base case. Because the
   gap is timing, not economics (the receivables are eventually collected),
   a collections push, early-pay incentives, or receivable discounting during
   Jan–Mar attacks the actual driver.
3. **Add committed liquidity before February.** Under the stated terms the
   capped facility leaves a 1,620,000 reserve shortfall at its March trough and
   an unfunded 120,000 payment gap. Securing roughly **540,000** of additional
   committed headroom beyond the 2,000,000 line (1,620,000 total shortfall less
   the 1,080,000 February gap already covered by the existing limit) would keep
   March cash non-negative; restoring the full 1,500,000 reserve through the
   trough would need the full 1,620,000. This is a sizing indication for the
   ask, not a recomputed forecast with a larger interest-bearing facility.
4. **Trim fixed costs or delay tax.** Fixed costs are 2,600,000 per month and
   unchanged by scenario; the June 1,000,000 tax and March 800,000 tax are the
   other fixed drains. Neither is available in February, so these help the
   recovery months rather than the trough.

## 6. Assumptions and limits of this forecast

- Only the rules in `SPEC.md` are applied: no bad debt, no collection outside
  the same-month/remainder rule, no other financing source, no seasonality
  beyond the given monthly sales. Opening receivables are collected in full in
  January in both scenarios.
- Fixed costs, capex, and tax are taken as given and are unaffected by the
  scenario; interest is charged on **opening** debt at 100 bps/month, so
  February's 2,000,000 draw first accrues interest in March (20,000/month).
- The revolver is treated as limiting the draw but is never repaid from
  outside cash; no minimum draw, fee, or covenant other than the reserve floor
  and the credit limit is modeled.
- The maximum reserve shortfall (1,620,000) is the gap **under this capped
  facility**. It is not the amount a larger facility would be asked to fund
  after re-running interest — that counterfactual has not been computed here.
- Cash is a cash-basis figure only: no capex depreciation, no working-capital
  items other than receivables, no payables timing.

## 7. Accounting verification

Checked by `audit_forecast.py`, an independent second implementation, and by
assertions inside `forecast.py`:

- **Cash identity** holds in every month of both scenarios:
  `ending_cash = prefinancing_cash + draw − repayment`, and equivalently
  `ending_cash = opening_cash + receipts − variable − fixed − capex − tax −
  interest + draw − repayment`.
- **Debt identity** holds: `ending_debt = opening_debt + draw − repayment`, and
  each month's ending balances are the next month's openings.
- **No month both draws and repays**; draws occur only when prefinancing cash
  is below 1,500,000 and repayments only when it is above.
- **Credit bound** holds: ending debt never exceeds 2,000,000 (stress peaks
  exactly at the limit in Feb–Jun; base peaks at 1,275,000 in February).
- **Receipts ledger** closes: opening receivables plus all sales, less the
  final month's uncollected remainder, equals total receipts in both scenarios
  (base 36,100,000; stress 28,000,000).
- **Shortfall** is computed as `max(0, 1,500,000 − ending_cash)` and is zero in
  every base month.

No financing is added above the credit limit anywhere in the output: the
stress trough is reported as negative cash rather than silently funded.
