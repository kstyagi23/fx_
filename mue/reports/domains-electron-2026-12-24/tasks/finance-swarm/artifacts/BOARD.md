# Six-month liquidity board note — 2027-01 to 2027-06

All amounts are USD cents from `forecast.json` (integer arithmetic; USD = cents / 100).
Reproduce with `python forecast.py forecast-input.json forecast.json`; the independent
checker `python verify.py` recomputes both scenarios and confirms every figure below.

## Bottom line

| Indicator | Base | Stress |
|---|---|---|
| First month below 1,500,000 reserve | none | **2027-02** |
| First month with negative cash | none | **2027-03** (ending cash -120,000 = -$1,200) |
| Peak revolver debt (incl. opening debt) | 1,275,000 | 2,000,000 (= credit limit) |
| Maximum reserve shortfall (under capped facility) | 0 | 1,620,000 (2027-03) |
| Ending debt at 2027-06 | 0 | 2,000,000 |

Base is self-funding from 2027-04 onward. Stress exhausts the 2,000,000 revolver in
2027-02, breaches the 1,500,000 minimum reserve the same month, and runs cash negative
in 2027-03 because no unused limit remains. The revolver is never repaid in stress.

## Base forecast (cents)

| Month | Receipts | Variable cost | Interest | Prefinancing cash | Draw | Repayment | Ending cash | Ending debt | Shortfall |
|---|---|---|---|---|---|---|---|---|---|
| 2027-01 | 4,600,000 | 1,750,000 | 0 | 4,250,000 | 0 | 0 | 4,250,000 | 0 | 0 |
| 2027-02 | 5,300,000 | 1,925,000 | 0 | 225,000 | 1,275,000 | 0 | 1,500,000 | 1,275,000 | 0 |
| 2027-03 | 5,800,000 | 2,100,000 | 12,750 | 1,787,250 | 0 | 287,250 | 1,500,000 | 987,750 | 0 |
| 2027-04 | 6,300,000 | 2,275,000 | 9,878 | 2,915,122 | 0 | 987,750 | 1,927,372 | 0 | 0 |
| 2027-05 | 6,800,000 | 2,450,000 | 0 | 3,677,372 | 0 | 0 | 3,677,372 | 0 | 0 |
| 2027-06 | 7,300,000 | 2,625,000 | 0 | 4,752,372 | 0 | 0 | 4,752,372 | 0 | 0 |

Fixed costs are 2,600,000 each month; tax is 800,000 in 2027-03 and 1,000,000 in 2027-06;
capex is zero. Base interest totals 22,628 (12,750 in 2027-03 on opening debt 1,275,000 at
100 bps; 9,878 in 2027-04 on opening debt 987,750 = 9,877.5 rounded half-up). The revolver
is fully repaid by 2027-04 (draw 1,275,000 in February; repayments 287,250 in March and
987,750 in April), and never draws or repays in the same month.

## Stress forecast (cents)

| Month | Receipts | Variable cost | Interest | Prefinancing cash | Draw | Repayment | Ending cash | Ending debt | Shortfall |
|---|---|---|---|---|---|---|---|---|---|
| 2027-01 | 3,200,000 | 1,400,000 | 0 | 3,200,000 | 0 | 0 | 3,200,000 | 0 | 0 |
| 2027-02 | 4,160,000 | 1,540,000 | 0 | -1,580,000 | 2,000,000 | 0 | 420,000 | 2,000,000 | 1,080,000 |
| 2027-03 | 4,560,000 | 1,680,000 | 20,000 | -120,000 | 0 | 0 | -120,000 | 2,000,000 | 1,620,000 |
| 2027-04 | 4,960,000 | 1,820,000 | 20,000 | 400,000 | 0 | 0 | 400,000 | 2,000,000 | 1,100,000 |
| 2027-05 | 5,360,000 | 1,960,000 | 20,000 | 1,180,000 | 0 | 0 | 1,180,000 | 2,000,000 | 320,000 |
| 2027-06 | 5,760,000 | 2,100,000 | 20,000 | 1,220,000 | 0 | 0 | 1,220,000 | 2,000,000 | 280,000 |

Stress sales are 80% of nominal and only 40% of stress sales are collected in-month
(60% in base), with the prior month's uncollected remainder arriving one month later and
opening receivables of 1,600,000 collected in full in January. Stress interest is 20,000
per month from March through June on opening debt of 2,000,000 (100 bps).

## Principal driver

The single decisive event is the **4,800,000 February 2027 capex** combined with fixed
costs of 2,600,000, landing in the month when working capital is at its low point: January
collections include the 1,600,000 opening receivables, after which cash depends on
current collections. February prefinancing cash is +225,000 in base but -1,580,000 in
stress — a 1,805,000 swing driven by 1,140,000 lower February receipts (4,160,000 vs
5,300,000 under the 80% sales / 40% collection stress) on the same 4,800,000 capex and
2,600,000 fixed cost. In base, February's 1,275,000 reserve top-up is repaid within two
months. In stress, February's reserve shortfall is 3,080,000 (1,500,000 - (-1,580,000))
before financing, the 2,000,000 limit supplies only 2,000,000 of it, and the resulting
420,000 ending cash is already 1,080,000 below reserve. March's 800,000 tax payment plus
20,000 interest turns that into the -120,000 cash deficit because the limit is fully
drawn. June's 1,000,000 tax keeps stress cash at 1,220,000 — still 280,000 below reserve —
and debt remains at 2,000,000 at the horizon. Slow stress collections (40% in-month) and
20% lower sales are the amplifier; the February capex is the trigger.

## Reserve breach versus negative cash

These are distinct events and are reported separately:

- **Reserve breach — 2027-02.** Ending cash 420,000 is below the 1,500,000 minimum
  reserve, a shortfall of 1,080,000, even though cash is still positive. The facility is
  drawn to its 2,000,000 limit in that month, so the shortfall is an unfunded gap under
  this capped facility, not a forecast of a hypothetical larger loan. Stress stays below
  reserve in every month thereafter (shortfalls 1,080,000 / 1,620,000 / 1,100,000 /
  320,000 / 280,000 for February through June).
- **Inability to maintain nonnegative cash — 2027-03.** Ending cash is -120,000
  (-$1,200) because March prefinancing cash is -120,000 after 800,000 tax and 20,000
  interest, and there is no unused limit to draw against. The forecast deliberately keeps
  negative cash visible rather than adding financing above the 2,000,000 credit limit.
  April recovers to +400,000 on higher collections, but the 2,000,000 debt cannot be
  repaid within the horizon.

## Accounting identities and credit bound

Checked by `verify.py` for all 12 month/scenario rows:

- Ending cash identity: `prefinancing_cash + draw - repayment = ending_cash`. Example,
  stress 2027-02: -1,580,000 + 2,000,000 - 0 = 420,000. Base 2027-04: 2,915,122 + 0 -
  987,750 = 1,927,372.
- Debt roll-forward: `ending_debt = opening_debt + draw - repayment`. Stress 2027-03:
  2,000,000 + 0 - 0 = 2,000,000. Base 2027-04: 987,750 - 987,750 = 0.
- Credit bound: `ending_debt <= 2,000,000` in every month; stress peaks at exactly
  2,000,000 (February) and base at 1,275,000 (February). No month both draws and repays.
- Shortfall: `max(0, 1,500,000 - ending_cash)` each month; base maximum 0, stress maximum
  1,620,000 (March).
- Indicators: first_reserve_breach = first month with ending cash < 1,500,000;
  first_negative_cash = first month with ending cash < 0; peak_debt_cents includes
  opening debt (0).

## Recommendation and quantified mitigations

**Recommendation: do not run the stress path on the current 2,000,000 facility.** Before
committing the February capex, either (a) pre-arrange additional committed liquidity, or
(b) phase/defer the capex, or (c) make the collection improvement a condition. Supporting
sensitivities below were computed with the same engine (`python sens.py forecast-input.json`)
and are illustrative of the mechanics, not part of the required capped forecast.

1. **Expand the revolver (cleanest fix).** A limit of **3,630,800** (+1,630,800 over the
   current 2,000,000) is the smallest that keeps stress ending cash at or above the
   1,500,000 reserve in every month; peak debt would be 3,630,800 in March. A limit of
   **2,121,212** (+121,212) is the smallest that merely prevents negative cash in March,
   but leaves the reserve breached. Note interest would rise on the larger balance (about
   36,308 per month at full draw), so the 3,630,800 figure is a floor from the same model,
   not a term sheet.
2. **Defer or phase the 4,800,000 February capex.** Removing it from February in the
   stress scenario eliminates both the reserve breach and negative cash: peak debt 0,
   maximum shortfall 0, ending cash 3,200,000 / 3,220,000 / 2,700,000 / 3,240,000 /
   4,040,000 / 4,100,000 for January through June. Even a partial deferral or splitting it
   across March–June reduces the February draw requirement roughly cent-for-cent.
3. **Accelerate stress collections to 6,000 bps (the base assumption).** Negative cash is
   avoided and maximum shortfall falls from 1,620,000 to 660,000 (February 200,000, March
   660,000, April 60,000, then 0 in May–June), with peak debt 2,000,000 repaid down to
   1,200,000 in May and 1,072,000 in June. A reserve breach in February still occurs, so
   collections alone are insufficient.
4. **Sales recovery.** Stress sales would need to be **11,064 bps** (110.64% of nominal
   sales) to avoid a reserve breach under stress collection and cost behaviour — above
   nominal. This confirms the gap is structural (February capex/tax timing plus working
   capital) rather than a modest sales shortfall.

Practical sequence: negotiate at least 1,630,800 of additional committed headroom (or a
capex deferral of similar size) before February 2027; keep the 1,500,000 reserve as the
covenant floor; target stress collections above 4,000 bps; and revisit the June 1,000,000
tax payment, which prevents debt repayment in the second half even after April recovery.

## Assumptions

- Inputs exactly as in `forecast-input.json`; scenarios computed independently from the
  same opening cash 4,000,000, opening receivables 1,600,000 and opening debt 0.
- Every bps rate applied to the relevant amount with half-up rounding to cents in exact
  integer arithmetic: scenario sales = nominal x sales_bps/10000; in-month receipts =
  scenario sales x same_month_collection_bps/10000; variable cost = scenario sales x
  3,500/10000; interest = opening revolver debt x 100/10000.
- Receipts add the prior month's uncollected remainder (sales minus in-month collection);
  January adds the 1,600,000 opening receivables in full; no other collections, bad debt
  or timing differences.
- Fixed costs, capex and tax are input amounts, unchanged by scenario. No fees, covenants
  or financing costs other than the 100 bps monthly interest; no interest on cash.
- Draw only when prefinancing cash is below the 1,500,000 minimum reserve, capped by
  unused limit; repay only when above reserve, capped by opening debt; never both.
- Negative cash is permitted to expose the unfunded gap; no financing above the
  2,000,000 limit is assumed. Reserve shortfall is measured under this capped facility;
  the shortfall series is not a forecast with a hypothetical larger interest-bearing
  facility.
- Sensitivities in the recommendation use the same engine and rules and are supporting
  analysis only; they are not the required capped base/stress forecast.
