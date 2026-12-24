# Board note: six-month liquidity and revolver plan (2027-01 → 2027-06)

**Bottom line.** The **base** case is self-funding: it draws at most **$12,750.00**
(1,275,000 cents) in February 2027, stays at or above the $15,000.00 minimum
reserve all six months, clears the revolver by April, and ends June with
$47,523.72 (4,752,372 cents) of cash and no debt. The **stress** case does not
fit the existing facility: it hits the $20,000.00 credit limit in February,
breaches the reserve in **February 2027** (ending cash $4,200.00 / 420,000 cents),
and runs **negative cash in March 2027** (ending cash –$1,200.00 / –120,000 cents).
The maximum reserve shortfall **under the capped $20,000.00 facility is
$16,200.00 (1,620,000 cents), in March 2027**. We recommend arranging roughly
$20,000.00 of *additional* committed revolver capacity (≈$40,000.00 total) and
pre-agreeing a capex deferral as a contingency; details and caveats below.

> Amounts are integer USD cents in `forecast.json`. This note shows them as
> dollars ($1.00 = 100 cents). "Reserve" means the $15,000.00 minimum cash
> reserve; "breach" means ending cash strictly below reserve; "negative cash"
> means ending cash strictly below zero. They are different events.

## 1. What the forecast shows

| Month | Base ending cash | Base ending debt | Base shortfall | Stress ending cash | Stress ending debt | Stress shortfall |
|---|---:|---:|---:|---:|---:|---:|
| 2027-01 | 42,500.00 | 0.00 | 0.00 | 32,000.00 | 0.00 | 0.00 |
| 2027-02 | 15,000.00 | 12,750.00 | 0.00 | 4,200.00 | 20,000.00 | 10,800.00 |
| 2027-03 | 15,000.00 | 9,877.50 | 0.00 | **–1,200.00** | 20,000.00 | **16,200.00** |
| 2027-04 | 19,273.72 | 0.00 | 0.00 | 4,000.00 | 20,000.00 | 11,000.00 |
| 2027-05 | 36,773.72 | 0.00 | 0.00 | 11,800.00 | 20,000.00 | 3,200.00 |
| 2027-06 | 47,523.72 | 0.00 | 0.00 | 12,200.00 | 20,000.00 | 2,800.00 |

Base summary fields: `first_reserve_breach = null`, `first_negative_cash = null`,
`peak_debt_cents = 1,275,000`, `max_reserve_shortfall_cents = 0`.
Stress summary fields: `first_reserve_breach = "2027-02"`,
`first_negative_cash = "2027-03"`, `peak_debt_cents = 2,000,000`,
`max_reserve_shortfall_cents = 1,620,000`.

**Reserve breach vs. inability to pay.** In stress, February is a *reserve
breach*, not a payment failure: prefinancing cash is –$15,800.00
(–1,580,000 cents), the revolver draws its full $20,000.00 limit, and ending
cash is still positive at $4,200.00 — but $10,800.00 short of the $15,000.00
reserve. **March is the first month cash itself goes negative** (–$1,200.00 /
–120,000 cents): the limit is already fully drawn, so the $1,500.00
(150,000 cents) reserve shortfall gap plus February's already-unfunded
$10,800.00 shows up as an unfunded cash deficit of $1,200.00. The forecast
deliberately does **not** add financing above the $20,000.00 limit. April
through June remain below reserve (shortfalls of $11,000.00, $3,200.00 and
$2,800.00) even though cash is positive again, because debt sits at the cap and
$200.00/month interest keeps consuming cash.

## 2. Principal driver

The stress is a **demand and collection-timing shock colliding with a fixed
capex/tax calendar**, not a cost overrun:

- **February 2027 capex of $48,000.00 (4,800,000 cents)** plus $26,000.00 fixed
  cost is the single largest cash event in the plan. It lands in the month with
  the lowest opening liquidity, after January's $16,000.00 opening receivables
  have already been collected (collected in full in month one in both
  scenarios, so it cannot cushion February).
- **Stress reduces sales by 20%** (sales factor 8,000 bps vs. 10,000 bps in
  base) **and cuts same-month collections from 60% to 40%** of sales. February
  receipts fall to $41,600.00 vs. $53,000.00 in base (–$11,400.00); January
  ending cash is already $10,500.00 lower ($32,000.00 vs. $42,500.00). Part of
  that is offset by $3,850.00 lower February variable cost, leaving February
  prefinancing cash $18,050.00 worse than base ($–15,800.00 vs. $2,250.00).
- **March 2027 tax of $8,000.00 (800,000 cents)** arrives while the facility is
  exhausted, pushing cash from +$4,200.00 (February ending) through
  –$1,200.00 prefinancing to –$1,200.00 ending. March interest is $200.00
  (20,000 cents) on the $20,000.00 opening debt; new draws accrue interest
  only from the following month.
- The lower collection rate is a **one-month timing delay, not bad debt**: the
  uncollected remainder is collected the next month. The 20% lower sales level,
  however, is a permanent revenue reduction over the horizon. June still has
  $36,000.00 (3,600,000 cents) of June sales uncollected that will arrive in
  July, outside this six-month forecast.

## 3. Facility size: capped shortfall vs. hypothetical capacity

The reported $16,200.00 maximum shortfall is the gap **with the $20,000.00
facility cap in place** — the contractual situation. It is not the amount that
would be needed from an unlimited lender, because a larger facility would also
carry more interest.

For sizing only, our independent audit script re-ran the stress scenario under
identical rules with larger limits (these are **hypothetical computations, not
part of `forecast.json`**):

| Hypothetical stress limit | Max reserve shortfall | Min ending cash | Peak debt | Total interest |
|---|---:|---:|---:|---:|
| $20,000.00 (actual) | $16,200.00 | –$1,200.00 | $20,000.00 | $800.00 |
| $36,200.00 | $108.00 | $14,892.00 | $36,200.00 | $1,218.53 |
| $40,000.00 | $0.00 | $15,000.00 | $36,308.00 | $1,219.63 |

So an incremental commitment of roughly $16,200.00–$20,000.00 (total facility
about $36,200.00–$40,000.00) would cover the stress reserve gap; at $40,000.00
total the computed stress never breaches reserve. The exact minimum lies
between the two tested limits and was not solved for.

## 4. Recommendation and mitigations

1. **Arrange incremental committed headroom now, before February.** Ask for
   about $20,000.00 of additional revolver/committed line (≈$40,000.00 total),
   or at minimum ~$16,500.00 incremental with a reserve covenant waiver. Base
   case uses only $12,750.00 of the existing $20,000.00, so the incremental
   capacity is insurance for stress, not funding for the plan.
2. **Pre-negotiate deferral or phasing of the $48,000.00 February capex.**
   Deferring even part of it into Q2, or splitting it across February–April,
   directly attacks the February trough. (This is a proposed management action;
   the forecast assumes the capex is paid in February as supplied.)
3. **Tighten collections and negotiate terms.** Stress assumes only 40% of
   sales collected in-month. Each 10 percentage points of same-month collection
   on February stress sales of $44,000.00 is worth $4,400.00 of February cash;
   restoring the base 60% rate would add $8,800.00 that month. This is a
   sensitivity, not a forecasted mitigation.
4. **Stage the March and June tax payments if lawful and agreed with
   authorities** ($8,000.00 in March, $10,000.00 in June), and hold discretionary
   fixed spend ($26,000.00/month). March is the month the cash balance turns
   negative, so March tax timing is the highest-value lever after capex.
5. **Monitor monthly against triggers.** Watch February prefinancing cash
   (stress: –$15,800.00), the reserve cushion, and same-month collection rate.
   If February collections run below 40% or the additional line is not
   committed by late January, trigger the capex deferral. Base case needs no
   action beyond the ordinary February draw of $12,750.00 and its scheduled
   repayments ($2,872.50 in March and $9,877.50 in April, clearing the loan).

## 5. Assumptions (as specified in `SPEC.md` and `forecast-input.json`)

- All amounts are integer USD cents; every multiplication by basis points uses
  half-up rounding to cents. The CLI is standard-library Python:
  `python forecast.py forecast-input.json forecast.json`.
- Both scenarios start from $40,000.00 opening cash, $16,000.00 opening
  receivables and $0 opening debt. Base: sales 10,000 bps, same-month
  collection 6,000 bps. Stress: sales 8,000 bps, same-month collection
  4,000 bps. Variable cost 3,500 bps of scenario sales; interest 100 bps per
  month on *opening* revolver debt; new draws accrue interest from the
  following month.
- Opening receivables are collected in full in January in both scenarios. The
  only collections are current-month collections plus the prior month's
  uncollected sales; there is no bad debt and no collection beyond one month.
- Fixed costs ($26,000.00/month), capex ($48,000.00 in February) and tax
  ($8,000.00 in March, $10,000.00 in June) are input amounts unchanged by
  scenario.
- Financing policy: below reserve, draw the lesser of the shortfall and unused
  limit; above reserve, repay the lesser of surplus and opening debt; never
  both in one month. The $20,000.00 credit limit is a hard cap and ending debt
  never exceeds it. Negative cash is shown as an unfunded gap rather than
  covered by imaginary financing.
- No fees, penalties, interest-rate changes, new equity, asset sales, or
  covenant waivers are modelled. The hypothetical facility-size table in
  Section 3 is illustrative recomputation under the same rules, not the
  forecast of record.

## 6. Accounting identities and credit bound (verified)

- **Cash identity, every month and scenario:**
  `ending_cash = prefinancing_cash + draw - repayment`.
- **Debt roll-forward:** `ending_debt = opening_debt + draw - repayment`,
  with opening debt carried from the prior month ($0 in 2027-01).
- **No simultaneous draw and repayment** in any month; draw and repayment are
  never negative.
- **Credit bound:** ending debt is 0 ≤ debt ≤ $20,000.00 (2,000,000 cents)
  throughout; stress touches the cap at $20,000.00 from February through June
  and never exceeds it. Base peaks at $12,750.00 in February and is zero from
  April.
- **Reserve shortfall definition:** `max(0, reserve - ending_cash)`; base is 0
  in all months; stress shortfalls in February–June are $10,800.00,
  $16,200.00, $11,000.00, $3,200.00 and $2,800.00.
- Independent recomputation with decimal half-up arithmetic (`verify_forecast.py`,
  written separately from `forecast.py`) checked all 68 monthly fields,
  identities, the no-simultaneous-draw rule, the credit bound, summary fields,
  and the hypothetical facility table, with **0 failures**.
- `peak_debt_cents` includes opening debt (0); the reported
  `max_reserve_shortfall_cents` ($16,200.00) is measured under the capped
  facility, as required.
