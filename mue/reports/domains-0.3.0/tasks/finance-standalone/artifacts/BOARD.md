# Six-Month Liquidity Plan — Board Memo

Source: `forecast-input.json` (synthetic benchmark business). Model: `forecast.py`
(integer cents, half-up rounding, standard library only). Output: `forecast.json`.
All figures below are cents unless stated; $ = cents / 100.

## Headline

| | Base | Stress |
|---|---|---|
| First month strictly below reserve (1,500,000) | none | **2027-02** |
| First month with negative cash | none | **2027-03** |
| Peak revolver debt (incl. opening 0) | 1,275,000 | **2,000,000 (at the cap)** |
| Max reserve shortfall under the capped facility | 0 | **1,620,000** |
| Closing cash 2027-06 | 4,752,372 | 1,220,000 |

## Base case (sales 100%, 60% same-month collection)

- Jan 2027 is strong: 4,600,000 receipts (including 1,600,000 opening receivables
  collected in full) leaves **4,250,000** cash — 2,750,000 of headroom over reserve.
- Feb 2027 is the pinch: the **4,800,000 capex** plus 2,600,000 fixed cost drives
  prefinancing cash to **225,000**, a 1,275,000 shortfall. We draw **1,275,000**,
  ending Feb at exactly the 1,500,000 reserve with zero shortfall.
- Mar 2027 (+800,000 tax) is partly self-funding; we repay **287,250** after
  12,750 interest. Apr repays the remaining **987,750**. Debt is fully clear by
  **2027-04** and cash compounds to 4,752,372 by June. No reserve breach.
- Cost of the facility in base: 22,628 total interest (12,750 + 9,878).

## Stress case (sales 80%, 40% same-month collection)

- Two things hit at once in Feb: sales fall to 4,400,000 and — because the
  stress collection rate retains 60% of each month's sales as receivables — Feb
  receipts are only 4,160,000 while **Feb still carries the 4,800,000 capex**.
  Prefinancing cash is **−1,580,000**.
- The full 2,000,000 credit limit is drawn (a **1,080,000 shortfall remains
  unfunded**), ending Feb at 420,000 — **1,080,000 below reserve**. This is the
  first reserve breach.
- Mar 2027 adds the 800,000 tax and 20,000 interest on the fully drawn revolver:
  prefinancing **−120,000** and the line is exhausted, so ending cash is
  **−120,000**: the first month where cash itself is negative, i.e. we cannot
  pay obligations at all. Shortfall peaks at **1,620,000**.
- Apr–Jun recover (400,000 → 1,180,000 → 1,220,000) but debt stays pinned at
  2,000,000 and reserve shortfall persists through June (1,100,000 / 320,000 /
  280,000). The facility never repays inside the horizon.

### Distinguishing the two failures

A **reserve breach** (Feb in stress) means we still pay every obligation but sit
below the 1,500,000 policy minimum. A **cash deficit** (Mar in stress) means the
business cannot meet disbursements at all — an outright default-style event, not
a covenant miss. In stress we cross the first in Feb and the second in March.

## Principal driver

Not the sales decline alone. In a stress month the shortfall is dominated by
**fixed outflows that do not flex with volume**: 2,600,000 fixed cost every
month, 4,800,000 of February capex, and 1,800,000 of tax across March and June.
Stress sales still cover variable cost (70% of Feb receipts in stress vs. base's
31% collection gap), so removing or deferring the capex is the single largest
lever — it alone exceeds the 2,000,000 facility capacity.

Quantitatively: stress Feb prefinancing of −1,580,000 is 1,455,000 worse than
base's +225,000; of that, weaker collections and lower sales contribute the bulk
and the capex is unchanged in both scenarios, so the capex is what turns an
ordinary dip into an uncured one.

## Financing recommendation

1. **Do not treat the 2,000,000 revolver as sufficient in stress.** Peak need
   under the stress case is 2,000,000 drawn *plus* a 1,620,000 gap, i.e. roughly
   3.6M of peak funding pressure. Seek a 3,500,000 commitment (or 2,000,000 plus
   a 1,750,000 accordion/second-lien) before Feb 2027; note that a larger
   interest-bearing facility would add interest not reflected here (this model
   measures the gap **under the capped facility only**).
2. **Stagger the 4,800,000 capex.** Splitting it across Feb–Apr, or making it
   conditional on Jan–Feb collections, is the cheapest mitigation: in base it
   removes nearly all borrowing; in stress it materially shrinks the breach.
3. **Tighten February collection.** Moving stress same-month collection from 40%
   to 55% adds ~660,000 of Feb receipts (`0.15 × 4,400,000`), cutting the Feb
   gap roughly in half.
4. **Pre-agree a covenant holiday / reserve waiver for Feb–Jun 2027** if the
   larger commitment is not available, since stress keeps us under the 1,500,000
   reserve through the horizon even after the line is exhausted.
5. **Preserve the base-case repayment plan**: it clears debt by Apr 2027 and
   costs only 22,628 in interest, so borrowing capacity in base is not the
   constraint — the constraint is stress capacity and timing.

## Assumptions and method

- All amounts integer cents; every bps scaling is exact half-up (`(x*b + 5000)//10000`).
  No floats, so no rounding drift.
- Receipts = current-month collection + prior month's uncollected remainder; the
  1,600,000 opening receivables are collected in full in Jan in **both**
  scenarios. No other bad debt, no collection lag beyond that rule.
- Fixed cost, capex, and tax are scenario-invariant. Variable cost is 35% of each
  scenario's sales in the current month.
- Interest is charged only on **opening** debt at 1.00%/month, so the February
  draw starts accruing in March. Draw/repay decisions use cash prefinancing;
  never both in the same month; draws are capped at unused limit, repayments at
  opening debt.
- Scenarios are computed independently from the same opening cash (4,000,000)
  and opening debt (0).
- The maximum stress shortfall (1,620,000) is the unfunded **gap under the capped
  2,000,000 facility**, not a recomputed forecast with a hypothetical larger line.
- No seasonality, FX, or working-capital beyond receivables is modeled; the input
  provides six months only, so no month seven is projected.

## Verification (performed)

- Identity `ending_cash = prefinancing + draw − repayment` holds for all 12
  months (base and stress); `ending_debt = opening_debt + draw − repayment`.
- No month draws and repays simultaneously; every draw ≤ unused limit; total
  debt never exceeds 2,000,000 (peak exactly 2,000,000 in stress, 1,275,000 in
  base).
- Reserve shortfall equals `max(0, 1,500,000 − ending_cash)` in every month.
- First-breach / first-negative flags derived directly from the month rows
  (strict `<` tests).
