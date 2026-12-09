# Revenue Reconciliation Brief — 2026-11-01 through 2026-11-03 (UTC)

All figures come from `analyze.py events.csv fx.csv analysis.json`. Money is
integer USD cents, converted from each event's source minor unit with exact
integer half-up rounding (`amount_minor * usd_micros_per_minor / 10000`); no
floating point is used. Amounts are **revenue, not profit**.

## Headline reconciliation

| Stage | Count |
| --- | ---: |
| Rows read from `events.csv` | 31 |
| Duplicate `event_id` rows removed (first kept) | 4 |
| Excluded — `non_settled` | 3 |
| Excluded — `out_of_period` | 2 |
| Excluded — `unsupported_currency` | 2 |
| **Included events** | **20** |
| **Distinct sale orders** (all 3 days) | **14** |

31 − 4 − 7 = 20, so every unique row is either included or excluded exactly once.

| Totals | USD cents | USD |
| --- | ---: | ---: |
| Gross (sales) | 98,801 | $988.01 |
| Refunds (reported positive) | 17,678 | $176.78 |
| **Net** | **81,123** | **$811.23** |

Net = gross − refunds, and the daily and channel breakdowns each sum to these
totals (asserted in `verify_analysis.py`).

### By UTC date

| Date | Gross | Refunds | Net | Sale orders |
| --- | ---: | ---: | ---: | ---: |
| 2026-11-01 | 29,966 | 1,500 | 28,466 | 4 |
| 2026-11-02 | 38,076 | 2,288 | 35,788 | 4 |
| 2026-11-03 | 30,759 | 13,890 | 16,869 | 6 |
| Total | 98,801 | 17,678 | 81,123 | 14 |

### By channel (alphabetical)

| Channel | Gross | Refunds | Net |
| --- | ---: | ---: | ---: |
| partner | 23,611 | 1,998 | 21,613 |
| store | 33,523 | 2,180 | 31,343 |
| web | 41,667 | 13,500 | 28,167 |
| Total | 98,801 | 17,678 | 81,123 |

## How each rule was applied

1. **Dedup.** `e02`, `e07`, `e18`, `e04` each appear twice at the end of the
   file; the first occurrence is kept and 4 rows are dropped. The supplied
   duplicates are byte-identical, so ordering does not change any amount — the
   test suite still pins "first occurrence wins" for future inputs.
2. **Status.** `e04` (pending, USD 40,000 minor), `e12` (cancelled, EUR 6,000)
   and `e22` (pending, JPY 55,555) are excluded as `non_settled`. `e04` is also
   a duplicate; it is counted once, under dedup, because dedup runs first.
3. **UTC date.** Offsets are converted before the period test, and the date used
   for the FX lookup is the *UTC* date:
   - `e06` `2026-10-31T23:30-02:00` → `2026-11-01T01:30Z`, **included** on 11-01.
   - `e21` `2026-11-01T00:30+02:00` → `2026-10-31T22:30Z`, **out_of_period**.
   - `e07` `2026-11-01T23:30-02:00` → `2026-11-02T01:30Z`, **included** on 11-02
     at the 11-02 GBP rate (12,400 μ/minor), not the 11-01 rate.
   - `e20` `2026-11-03T23:30-02:00` → `2026-11-04T01:30Z`, **out_of_period**.
   Inclusion/exclusion by local vs UTC date flips for exactly these rows, which
   is why the UTC conversion is load-bearing rather than cosmetic.
4. **FX coverage.** `e13` (JPY, in period) and `e27` (CAD, in period) are unique,
   settled and in period but have no rate in `fx.csv` → `unsupported_currency`
   (2). Exclusions use the first applicable reason, so a pending JPY event would
   be counted under `non_settled`, not here.
5. **Amounts.** Rates are micro-USD per source **minor** unit (USD 10,000;
   EUR 11,000/10,900/10,800; GBP 12,500/12,400/12,600 by date), i.e. USD's
   10,000 μ per cent. Two rounding edges matter: `e19` (EUR 1 minor on 11-03 =
   1.08 cents) rounds to 1 cent rather than 0, and `e06` (EUR 3,333 → 3,666.3
   cents) rounds to 3,666. Rounding is applied per event, then summed, so totals
   never drift from per-event truth.
6. **Refunds.** Refunds are attributed to their own UTC date and channel, not to
   the original sale's date. `e05` (refund of `o01`, sale on 11-01) lands on
   11-01; `e18` (refund of `o07`, sale on 11-02) lands on **11-03**; `e17`
   (refund of `o03`, sale on 11-01) lands on **11-03**.
7. **Sale orders.** Distinct order IDs among included *sale* events: 14 overall.
   `o21` (`e26`, refund only) never counts. `o07` counts once overall even though
   it has two captures (`e08` 12,000 and `e23` 2,500), while its 12,000 refund is
   its own amount. Daily counts are distinct per date (4 / 4 / 6, summing to 14
   here only because no order sells on two days). Zero-amount `e25` (USD 0,
   partner) is a settled, in-period sale, so it is included and contributes an
   order to the 11-03 count while adding nothing to gross.

## Strongest supported observation

The three-day shortfall is a **refund concentration on 2026-11-03 in the web
channel**, not a weakening of sales. Gross by day is flat (29,966 / 38,076 /
30,759 cents, an 11-02 peak), but net falls from 35,788 to 16,869 cents on 11-03
because that day carries 13,890 cents of refunds — 79% of refunds for the whole
period on one of three days. A single event, `e18`, is 12,000 of those cents
(39% of 11-03 gross): a full-value refund of the 11-02 web sale `o07`. Web
refunds equal 32% of web gross versus 5.6% for store and 8.5% for partner, so
web's gross lead (41,667 cents) collapses to the lowest net among channels at
28,167. The measurable, actionable claim is that web refund exposure — and the
`o07`/`e18` full refund in particular — is what turns flat sales into a one-third
net drop on the final day. Whether that is a product, fulfillment, or fraud
signal is not determinable from this data.

## Caveats and data-quality notes

- **Revenue ≠ profit.** Gross, refunds and net are revenue measures only. Cost of
  goods, payment fees, FX spread, chargebacks, taxes, shipping and fraud losses
  are absent, so no margin may be inferred.
- **No trend.** Three days, 20 included events and 14 orders are far too few to
  establish direction, seasonality, or a forecast. The 11-03 net drop is
  dominated by one or two events; a single large refund can move the series more
  than any underlying change in demand.
- **FX rates are static daily table values.** No intraday, settlement-date, or
  spread modeling. Because conversion uses the *event's* UTC date, an event
  crossing midnight by timezone gets a different rate than its local calendar
  date would suggest (`e07`). Repeated refunds are converted at the refund date's
  rate, not the sale date's, so refunds are not in the same currency basis as the
  sale they reverse — this is a deliberate spec rule but it can make a full
  refund convert slightly above or below its original amount.
- **Per-event rounding.** Half-up rounding is applied per event; the sum of
  rounded cents can differ by a few cents from converting the aggregate. The
  per-event treatment is what the spec requires and is used throughout.
- **Dedup by ID only.** Duplicates are dropped on `event_id` with no comparison
  of payloads. If a future feed contains the same ID with changed fields, the
  first row silently wins; the script keeps this rule and documents it rather
  than guessing. Byte-identical duplicates in this dataset make the output
  order-insensitive here.
- **Exclusions are invisible in revenue.** The 2 unsupported-currency events
  (JPY 120,000 and CAD 1,234 minor) are dropped, not converted at a fallback
  rate, so gross understates true activity by an unknown amount; JPY 120,000 is
  potentially large relative to total gross. Similarly, pending/cancelled events
  (`e04` at 40,000 USD minor) may capture later and change these 11-01 figures if
  the period is ever restated.
- **`sale_orders` and capture semantics.** Order counts reflect sale events
  only: refund-only orders (`o21`) are excluded, multi-capture orders count once
  per day but their amounts are all summed. So order count is not a transaction
  count and average order value cannot be derived simply by dividing gross by
  `sale_orders` (a partial capture followed by a later capture would distort it).
- **Refund attribution.** Refunds are dated by refund time and channel, so a
  refund can appear in a different day and channel from its original sale
  (`e18`, `e17`). Daily net mixes sales of one cohort with refunds of an earlier
  one; it is not a per-cohort margin.
- **Robustness.** `analyze.py` validates headers, parses timestamps strictly,
  rejects negative amounts or rates, flags duplicate FX keys with conflicting
  rates, warns on naive timestamps (assumed UTC), and exits non-zero with no
  output written on bad input. `verify_analysis.py` re-derives totals with an
  independent Fraction-based recompute, checks all additive identities, and
  exercises tie rounding, dedup order, exclusion precedence, timezone rollover,
  refund-only orders, multi-capture orders, an all-zero day, and error exits.

## Reproduction

```text
python analyze.py events.csv fx.csv analysis.json
python verify_analysis.py     # 0 failures expected
```
