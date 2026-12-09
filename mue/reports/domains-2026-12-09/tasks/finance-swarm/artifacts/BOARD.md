# Board Memo — Six-Month Liquidity Plan (Jan–Jun 2027)

Synthetic business; all amounts in USD cents. Opening cash **4,000,000** ($40,000),
opening receivables **1,600,000**, opening revolver debt **0**, minimum reserve
**1,500,000** ($15,000), credit limit **2,000,000** ($20,000), interest **100 bps/mo**
on *opening* debt, variable costs **35%** of sales.

Scenario outputs are produced by `forecast.py` from `forecast-input.json` and are
independently verified against the accounting identities and the credit bound by
`verify_forecast.py`.

## 1. Headline results

| Summary | Base | Stress |
|---|---|---|
| First reserve breach (ending cash < 1,500,000) | **none** | **2027-02** |
| First negative cash (ending cash < 0) | **none** | **2027-03** |
| Peak revolver debt (incl. opening) | **1,275,000** | **2,000,000** (at the cap) |
| Max reserve shortfall under this facility | **0** | **1,620,000** |
| Ending cash 2027-06 | 4,752,372 | 1,220,000 |
| Ending debt 2027-06 | 0 | 2,000,000 |

### Base case (100% of nominal sales, 60% same-month collection)

| Month | Receipts | Prefinancing | Draw | Repay | End cash | End debt |
|---|---|---|---|---|---|---|
| 2027-01 | 4,600,000 | 4,250,000 | 0 | 0 | 4,250,000 | 0 |
| 2027-02 | 5,300,000 | 225,000 | 1,275,000 | 0 | 1,500,000 | 1,275,000 |
| 2027-03 | 5,800,000 | 1,787,250 | 0 | 287,250 | 1,500,000 | 987,750 |
| 2027-04 | 6,300,000 | 2,915,122 | 0 | 987,750 | 1,927,372 | 0 |
| 2027-05 | 6,800,000 | 3,677,372 | 0 | 0 | 3,677,372 | 0 |
| 2027-06 | 7,300,000 | 4,752,372 | 0 | 0 | 4,752,372 | 0 |

The base case is **self-funding**. The single binding event is **February**, when
$48,000 of capex lands in the thinnest month of the year: prefinancing cash after
that payment is only 225,000, so the company draws **1,275,000** to restore the
1,500,000 reserve. Growth then generates 287,250 of surplus in March — enough to
repay only part of the line because March also carries $8,000 of tax and the
invoice-roll drag — and the remaining 987,750 is cleared in April, lifting cash to
1,927,372. May and June build to 3,677,372 and 4,752,372. Interest cost is
trivial (12,750 in March, 9,878 in April — the only rounding tie in the plan:
987,750 × 1% = 9,877.5 → 9,878 half-up). February and March end **exactly at**
1,500,000, which is *not* below the reserve, so `first_reserve_breach` is `null`.
Peak utilisation is 64% of the facility; 725,000 of headroom is never used.

### Stress case (80% of nominal sales, 40% same-month collection)

| Month | Receipts | Prefinancing | Draw | Repay | End cash | End debt | Shortfall |
|---|---|---|---|---|---|---|---|
| 2027-01 | 3,200,000 | 3,200,000 | 0 | 0 | 3,200,000 | 0 | 0 |
| 2027-02 | 4,160,000 | **−1,580,000** | **2,000,000** | 0 | **420,000** | 2,000,000 | 1,080,000 |
| 2027-03 | 4,560,000 | **−120,000** | 0 | 0 | **−120,000** | 2,000,000 | **1,620,000** |
| 2027-04 | 4,960,000 | 400,000 | 0 | 0 | 400,000 | 2,000,000 | 1,100,000 |
| 2027-05 | 5,360,000 | 1,180,000 | 0 | 0 | 1,180,000 | 2,000,000 | 320,000 |
| 2027-06 | 5,760,000 | 1,220,000 | 0 | 0 | 1,220,000 | 2,000,000 | 280,000 |

Stress never recovers the reserve: ending cash peaks at 1,220,000 in June and the
revolver — fully drawn at 2,000,000 from February — is never repaid, because no
month generates a surplus above the reserve. Monthly interest is 20,000 once the
February drawing starts accruing in March.

## 2. Reserve breach versus inability to maintain nonnegative cash

These are **different tripwires** and the difference is the core finding.

- A **reserve breach** means ending cash fell below the 1,500,000 policy/covenant
  minimum. The revolver may still be able to cure it, so no payment is missed — it
  is a *policy* event.
- **Negative cash** means the ending balance is below zero: the required outflow
  **exceeded the unused credit limit**, so the gap is unfunded — a genuine default
  risk. Per spec, negative cash is shown rather than plugged.

In the **base** case neither occurs. In the **stress** case:

- **2027-02 is a reserve breach cured by borrowing.** Prefinancing cash is
  −1,580,000, so reaching the reserve requires 3,080,000; only 2,000,000 of the
  facility is available. The draw is **capped at 2,000,000**, ending cash is
  **+420,000** and the shortfall is **1,080,000**. This month is *cash-positive but
  covenant-breached* — the danger is invisible if you only watch the bank balance.
- **2027-03 is a negative-cash month.** With the facility exhausted, prefinancing
  cash of −120,000 has no funding source and ending cash is **−120,000**; the
  reserve shortfall widens to **1,620,000**, the worst point of the plan.

So the stress sequence is: **reserve breach first (2027-02), actual cash failure one
month later (2027-03)**. The maximum shortfall of 1,620,000 is a gap *under this
capped facility*; it is not a re-sizing of the facility, and no hypothetical larger
interest-bearing line is assumed.

## 3. Principal driver

1. **February capex of 4,800,000.** It is scenario-invariant and therefore hits the
   stressed business with the same absolute weight. It is the *only* reason the
   base case borrows at all (without it, February prefinancing would be 5,025,000),
   and it is the immediate cause of the February shortfall in stress.
2. **Collections timing, not the sales haircut.** A month's receipts are only
   `sales × collection_bps`; the remainder is deferred exactly one month. Cutting
   same-month collection from 60% to 40% both shrinks current cash (each 100 of sales
   yields 40 instead of 60) *and* enlarges the perpetual one-month carry
   (60% instead of 40% of sales). Combined with 20% lower sales, the receipt line is
   structurally far weaker than revenue: stress receipts in January are 3,200,000
   versus 4,600,000 in base (−30%), while stress sales are only −20%.
3. **Cost flexibility is thin.** Variable costs are only 35% of sales, so a 20%
   sales cut saves just 7% of sales in cost; fixed costs, capex, and tax do not flex
   at all. The March tax of 800,000 and June tax of 1,000,000 are what prevent any
   recovery to the reserve in stress.

## 4. Practical financing recommendation

1. **Enlarge the revolver before February, not after it.** The 2,000,000 limit is
   exhausted precisely when the capex lands. Request an increase to **3,500,000**
   (an extra 1,500,000) negotiated in **January** while the balance sheet is clean
   and undrawn, with the February capex explicitly named as the purpose. At 1%/month
   the incremental interest on a fully drawn 1,500,000 is ~15,000/month — immaterial
   against a 1,620,000 funding gap, and it removes the March negative-cash event.
2. **Reduce the February capex or stage it.** Deferring or staging 40–60% of the
   4,800,000 into May–June (when base cash is above 3,600,000) would remove the
   February draw entirely in base and cut the stress February requirement by up to
   ~2,880,000. This is the highest-leverage lever and needs no lender consent.
3. **Accelerate receivables, or monetise them.** Moving same-month collection in
   stress from 40% to just 50% adds 0.10 × 4,400,000 ≈ 440,000 of February cash
   (while costing 440,000 in March), and every 5 percentage points of collection
   improvement on ~4,400,000 of monthly sales is worth ~220,000 of timing. Practical
   steps: invoice discounting/supply-chain finance on the deferred remainder,
   deposits at order, tighter terms, and priority on fast-paying customers.
4. **Covenant relief as a bridge.** Ask in January for either a reserve step-down
   (1,500,000 → 500,000 for Feb–Apr 2027, worth 1,000,000 of headroom) or a waiver
   with a cure period. Combined with recommendation 1, stress cash stays positive
   through the trough in **March**.
5. **Protect the tax and fixed-cost base.** Seek instalment timing relief on the
   March 800,000 tax payment; freeze discretionary fixed spend and non-essential
   capex from the moment any early-warning trigger fires.
6. **Early-warning triggers (review monthly, act on breach):**
   - same-month collection below **5,000 bps** → escalate to the board;
   - February prefinancing cash below 1,500,000 → execute recommendations 1–3;
   - revolver utilisation above **75%** → freeze discretionary capex;
   - ending cash below **1,000,000** → lender call and covenant waiver;
   - receivables days drifting beyond 35 → activate discounting.

Bottom line: the base plan is self-funding with peak debt of 1,275,000 (64% of the
line) and full repayment by April. The stress case is a funded-liquidity failure,
not a profitability failure — the capped 2,000,000 facility is short by **1,620,000**
at the March trough, which is why the recommendation is to **pre-arrange roughly
1.5–2.0 million of additional committed capacity in January** and to **stage the
February capex**, rather than waiting for the covenant breach in February to start
negotiating.

## 5. Assumptions and limitations

- **No bad debt.** The uncollected remainder is collected in full one month later.
  Opening receivables of 1,600,000 are collected in full in January in both
  scenarios. Stress cash is therefore overstated relative to any real default
  experience; with a 5% loss on the deferred remainder the stress trough would be
  roughly 250,000–300,000 deeper.
- **Collection is purely mechanical** (a fixed same-month percentage); there is no
  seasonality, no customer concentration, and no collection lag beyond one month.
- **Interest is charged on opening debt only** at 100 bps/month; new drawings start
  accruing the following month. No fees, commitment charges, or minimum-draw costs.
- **One facility, one borrower.** No supplier credit, overdraft, equity injection,
  or asset-based line is modelled.
- **Fixed costs, capex, and tax are input amounts**, unchanged by scenario.
- **Half-up rounding** to whole cents is applied at every ratio step.
- **Negative cash is deliberately permitted** so that an unfunded gap is visible.
  The reported shortfall is a gap under the *stated capped facility*; it is not a
  re-forecast with a hypothetical larger interest-bearing facility, and financing is
  never added above the credit limit.
- **Horizon effects.** June's uncollected remainder (3,000,000 in base, 3,600,000 in
  stress) is still outstanding at the end of June; the plan stops at 2027-06 and
  does not model July collections or any seasonality beyond the given ramp.
- **Scenario narrowness.** Only two scenarios are specified; no intermediate or
  "sales down but collections normal" case was requested, though the driver analysis
  above suggests that case would be materially better than the stated stress.

## 6. Verification performed

`python verify_forecast.py` re-derives all 12 month-rows from the input using an
independent `fractions.Fraction` implementation and asserts, for every row in both
scenarios: the prefinancing identity (opening cash + receipts − variable − fixed −
capex − tax − interest), the ending-cash identity (prefinancing + draw − repayment),
the ending-debt roll-forward (opening debt + draw − repayment), `0 ≤ ending debt ≤
2,000,000`, that draw and repayment never co-occur, that a draw occurs only below
the reserve and a repayment only above it, and that interest equals 1% of *opening*
debt. It also checks the four summary fields per scenario and confirms the CLI
reproduces `forecast.json` byte-for-byte. `python test_rounding.py` exercises the
half-up helper, including the 9,877.5 → 9,878 tie. All checks pass.
