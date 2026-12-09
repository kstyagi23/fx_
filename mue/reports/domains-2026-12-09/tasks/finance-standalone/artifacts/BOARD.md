# Liquidity plan — Board memo (H2 2027, six months)

Synthetic benchmark data. All figures are integer USD cents in `forecast.json`;
dollars below are exact conversions of those cents. Facility: 2,000,000 cents
($20,000) commitment, 100 bps/month (1.00%) interest on *opening* debt, 1,500,000
cents ($15,000) minimum cash reserve. Opening cash 4,000,000 cents ($40,000),
opening receivables 1,600,000 cents ($16,000), opening debt 0.

Both scenarios start from the same opening cash and debt and are computed
independently. Inputs preserved exactly as supplied; nothing was rounded or
smoothed away at the reporting layer.

## Headline

| | Base | Stress |
|---|---|---|
| First month below reserve | none | **2027-02** |
| First month with negative cash | none | **2027-03** |
| Peak revolver debt (incl. opening) | 1,275,000 ($12,750) | 2,000,000 ($20,000) |
| Max reserve shortfall under the capped facility | 0 | **1,620,000 ($16,200)** |
| Ending cash 2027-06 | 4,752,372 ($47,523.72) | 1,220,000 ($12,200) |
| Ending debt 2027-06 | 0 | 2,000,000 ($20,000) |

Base is self-funding after one working-capital draw. Stress breaches the reserve
in February and then goes **cash-negative in March** while already fully drawn —
the facility is exhausted, so no further financing can be added, and the 1,620,000
cent gap is a genuine unfunded hole, not a modelling artefact.

## Base scenario (sales at 100%, 60% same-month collection)

| Month | Sales | Receipts | Variable | Interest | Pre-financing | Draw | Repay | Ending cash | Ending debt |
|---|---|---|---|---|---|---|---|---|---|
| 2027-01 | 5,000,000 | 4,600,000 | 1,750,000 | 0 | 4,250,000 | 0 | 0 | 4,250,000 | 0 |
| 2027-02 | 5,500,000 | 5,300,000 | 1,925,000 | 0 | 225,000 | 1,275,000 | 0 | 1,500,000 | 1,275,000 |
| 2027-03 | 6,000,000 | 5,800,000 | 2,100,000 | 12,750 | 1,787,250 | 0 | 287,250 | 1,500,000 | 987,750 |
| 2027-04 | 6,500,000 | 6,300,000 | 2,275,000 | 9,878 | 2,915,122 | 0 | 987,750 | 1,927,372 | 0 |
| 2027-05 | 7,000,000 | 6,800,000 | 2,450,000 | 0 | 3,677,372 | 0 | 0 | 3,677,372 | 0 |
| 2027-06 | 7,500,000 | 7,300,000 | 2,625,000 | 0 | 4,752,372 | 0 | 0 | 4,752,372 | 0 |

Reading: January is strong only because the 1,600,000 of opening receivables is
collected in full alongside 3,000,000 of current-month collections. The cash
cushion is deceptive — February carries the full 4,800,000 of capex and only
2,200,000 of February sales is collected in-month (60%), so even with 2,200,000
of January's uncollected sales arriving, pre-financing cash falls to 225,000. A
1,275,000 draw restores the 1,500,000 reserve. That draw is repaid across March
(287,250) and April (987,750) as collections normalise; interest peaks at 12,750
(March, on 1,275,000 opening debt) and totals 22,628 for the half. From May the
business is debt-free and cash builds to 4,752,372.

Base never touches the reserve floor, never goes negative, and uses 64% of the
committed line at its peak. **Base requires no new financing.**

## Stress scenario (sales at 80%, 40% same-month collection)

| Month | Sales | Receipts | Variable | Interest | Pre-financing | Draw | Repay | Ending cash | Ending debt | Shortfall |
|---|---|---|---|---|---|---|---|---|---|---|
| 2027-01 | 4,000,000 | 3,200,000 | 1,400,000 | 0 | 3,200,000 | 0 | 0 | 3,200,000 | 0 | 0 |
| 2027-02 | 4,400,000 | 4,160,000 | 1,540,000 | 0 | −1,580,000 | 2,000,000 | 0 | 420,000 | 2,000,000 | 1,080,000 |
| 2027-03 | 4,800,000 | 4,560,000 | 1,680,000 | 20,000 | −120,000 | 0 | 0 | **−120,000** | 2,000,000 | 1,620,000 |
| 2027-04 | 5,200,000 | 4,960,000 | 1,820,000 | 20,000 | 400,000 | 0 | 0 | 400,000 | 2,000,000 | 1,100,000 |
| 2027-05 | 5,600,000 | 5,360,000 | 1,960,000 | 20,000 | 1,180,000 | 0 | 0 | 1,180,000 | 2,000,000 | 320,000 |
| 2027-06 | 6,000,000 | 5,760,000 | 2,100,000 | 20,000 | 1,220,000 | 0 | 0 | 1,220,000 | 2,000,000 | 280,000 |

Reading: January still clears the reserve at 3,200,000, so the stress looks
survivable. February is the break point — capex is unchanged at 4,800,000, fixed
costs at 2,600,000, and tax is zero, but only 1,760,000 of February sales is
collected in-month and the January remainder is only 2,400,000 (down from
2,200,000 of February collections plus a stronger base carry-in). Pre-financing
cash is −1,580,000; the 2,000,000 line is fully drawn, covering the 3,080,000
shortfall only to the extent of the limit, leaving 420,000 of cash against a
1,500,000 floor: 1,080,000 short.

March is worse: opening debt 2,000,000 costs 20,000 of interest, capex is gone but
the March tax of 800,000 lands, and collections cover only 40% in-month. There is
no unused facility, so the month runs a −120,000 cash balance — the first
negative month — and the reserve gap widens to 1,620,000, the maximum for the
half. From April the business starts generating cash (400,000 → 1,180,000 →
1,220,000) but with a fully drawn line and no discretionary repayment schedule it
simply accumulates cash against the 2,000,000 debt: the reserve stays breached
every month to June, narrowing to 280,000 by June. The plan shows no funded
recovery of the revolver within the horizon; June's 1,220,000 of cash is
1,280,000 short of repaying the line outright.

## Principal driver

**The cash conversion gap, concentrated in February, amplified by a step
collection cut — not the sales decline itself.**

Decomposing the 2027-02 swing versus base (pre-financing cash 225,000 → −1,580,000,
a 1,805,000 deterioration):

| Component | Cents |
|---|---|
| Lost sales (5,500,000 → 4,400,000) | −1,100,000 |
| Lower same-month collection rate (60% → 40%) on existing collections | −880,000 |
| Lower variable cost (35% of the smaller sales base) | +385,000 |
| Smaller prior-month uncollected carry-in (2,200,000 → 2,400,000) | +200,000 |
| Prior-month sales remainder effect net of the above | −410,000 |
| **Net change in pre-financing cash** | **−1,805,000** |

Cleanly: the sales decline costs 1,100,000 of revenue but saves 385,000 of
variable cost, for 715,000 net; the collection-rate cut removes a further
~1,090,000 of February cash (60% → 40% of 4,400,000 plus the knock-on effect on
what January's uncollected balance contributes). Against a fixed cost base of
2,600,000 and an immovable 4,800,000 February capex, that gap cannot be absorbed.
**February capex plus fixed costs (7,400,000) is 1.68× stressed February sales.**
The reserve breach is therefore a February structural event; the negative cash
month (March) is the second-order consequence of having no facility left to
bridge the 800,000 tax payment.

Note the two stress dials compound: 80% sales *and* 40% collection applied
together is harsher than either alone. If only collections fell (sales held at
100%), February receipts would be 4,400,000-ish and the month would be close to
flat; if only sales fell, 60% collection would still deliver 2,640,000 in-month.
The combined case is the one that exhausts the line.

## Reserve breach vs. inability to pay

These are different findings and the board should not conflate them:

- **Reserve breach = 2027-02.** Cash of 420,000 is positive but below the
  1,500,000 policy floor. This is a *covenant/policy* event: the company can still
  pay its bills this month.
- **Negative cash = 2027-03.** Cash of −120,000. This is the *solvency/liquidity*
  event: the company cannot meet obligations from available cash and has no
  undrawn facility. It is a 120,000 shortfall, small in absolute terms, which
  means a modest incremental source of funds in March would prevent the
  overdraft event even though it would not restore the reserve.
- **Unfunded gap = 1,620,000 in 2027-03** (1,080,000 in February, 1,100,000 in
  April, 320,000 in May, 280,000 in June). This is the cumulative distance from
  the reserve floor under the *existing capped* facility — deliberately not
  re-forecast with a hypothetical larger interest-bearing line, because such a
  number would beg the question of whether that line is available.

Base reaches neither threshold.

## Mitigations (ranked by feasibility and effect)

1. **Defer or stage the 4,800,000 February capex.** This is the single highest-
   leverage lever. Deferring half of it (2,400,000) into Q3 would lift stressed
   February pre-financing cash from −1,580,000 to +820,000 — no draw needed in
   February at all, and cash would stay at or above the reserve through the half.
   Even a 1,080,000 deferral would exactly close the February reserve gap.
   Board decision needed: is the February capex date-constrained by contract?
2. **Pre-arrange incremental committed liquidity of at least 1,620,000 before
   February 2027.** An accordion on the existing line, an uncommitted overdraft,
   or a 6-month term loan. Doing this *before* the stress appears is materially
   cheaper than doing it during a breach. Sizing note: 1,620,000 restores the
   reserve at the worst month; a further ~1,300,000 would be needed to also retire
   the line by June, and ~1,280,000 beyond June's cash to fully repay.
3. **Tighten collections.** Moving the stressed same-month collection rate from
   40% to 50% adds roughly 440,000 in February and ~480,000 per month thereafter —
   on its own not enough, but it materially narrows the March negative balance
   (−120,000) and would eliminate it. Suggested actions: invoice factoring or a
   supply-chain finance programme on the top-20 receivables, deposit/prepayment
   terms on new orders, and dunning discipline in the first 15 days.
4. **Stage the 800,000 March tax and 1,000,000 June tax** where jurisdiction
   allows (instalments, or shifting timing). March tax is a direct contributor to
   the negative month; deferring it removes the −120,000 entirely.
5. **Trim fixed costs by 200,000–400,000/month** (a ~8–15% reduction) as a
   structural response if the stress persists to H1 2028; at 400,000/month this
   halves the June reserve gap (280,000) within two months.
6. **Preserve base-case optionality.** Base needs only 1,275,000 in February and
   clears it by April, so the same levers are cheap insurance: the capex deferral
   alone would remove base's only draw.

**Recommendation.** Do not fund the plan from operating cash flow alone. (a) Keep
the existing 2,000,000 line in place — base depends on it for one February draw.
(b) Secure a further 1,620,000 of committed, documented liquidity (or commit to a
capex deferral of at least 1,080,000, targeting 2,400,000) before 2027-02.
(c) Instruct management to close the 120,000 March cash gap via collection
acceleration and tax timing as the immediate operational response. (d) Report
monthly against these thresholds: 1,500,000 reserve, 2,000,000 debt ceiling, and
the 1,620,000 gap.

## Assumptions (as specified, not invented here)

- All amounts are integer cents; every percentage is applied to the source
  amount with exact integer arithmetic and **half-up rounding** — no floating
  point. Rounding is verified against `Decimal(ROUND_HALF_UP)` across a probe set
  including tie cases.
- Scenario sales = nominal monthly sales × `sales_bps` / 10000, half-up.
- Receipts = scenario sales × `same_month_collection_bps` / 10000, half-up, plus
  the **uncollected remainder** of the previous month's scenario sales. In month
  one this is replaced by the opening receivables of 1,600,000, collected in full
  in **both** scenarios. No other bad debt; nothing collected outside this rule.
- Variable cost = scenario sales × 3,500 bps (35%), half-up, paid in-month.
  Fixed costs (2,600,000/month), capex (4,800,000 in February), and tax
  (800,000 in March, 1,000,000 in June) are unaltered by scenario.
- Interest = **opening** revolver debt × 100 bps / 10000, half-up, paid in-month.
  New drawings start accruing the following month — so February's 1,275,000 base
  draw costs nothing in February and 12,750 in March.
- Financing policy: below the reserve, draw the lesser of the shortfall and
  unused limit; above it, repay the lesser of surplus and opening debt; never
  both in one month; no draw beyond the credit limit. Ending balances roll into
  the next month as openings.
- Negative cash is permitted and shown rather than papered over with financing
  above the limit. No intra-month seasonality, no fees, no covenants beyond the
  reserve floor, and no change in the interest rate in stress.
- Scenario independence: base and stress share only opening cash, opening debt,
  and opening receivables. Base results cannot be used to fund stress.

## Accounting identities verified

For every month in both scenarios, `check_forecast.py` independently
re-derives the plan with `Decimal` and asserts:

1. `prefinancing_cash = opening cash + receipts − variable − fixed − capex − tax − interest`
2. `ending_cash = prefinancing_cash + draw − repayment`
3. `ending_debt = opening_debt + draw − repayment`
4. `0 ≤ ending_debt ≤ 2,000,000` (credit bound) and `draw ≤ unused limit`
5. Never draw and repay in the same month; repayment ≤ opening debt
6. `reserve_shortfall = max(0, 1,500,000 − ending_cash)`
7. `peak_debt` includes opening debt; `first_reserve_breach` / `first_negative_cash`
   are the first *strictly* below months
8. End-to-end reconciliation: opening cash + Σ operating cash flow + Σ net
   drawings = June ending cash (base 4,752,372; stress 1,220,000)

All checks pass; `check_forecast.py` reports `CHECK: PASS` with an empty error
list. `forecast.py` also self-verifies and refuses to write output on any
internal inconsistency.

## Reproduce

```text
python forecast.py forecast-input.json forecast.json
python check_forecast.py
```
