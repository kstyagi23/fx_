# Revenue reconciliation brief — 2026-11-01..2026-11-03 (UTC)

All figures are synthetic benchmark data, computed by `analyze.py` into
`analysis.json` with exact integer/decimal arithmetic (no floats).

## Method

`python analyze.py events.csv fx.csv analysis.json` applies the SPEC rules in order:

1. **Deduplicate** by `event_id`, keeping the first occurrence: 31 rows read → 4 duplicates removed → 27 unique events.
2. **Status**: exclude anything whose status is not `settled` → 3 `non_settled`.
3. **Timestamp → UTC**, then bound to the inclusive dates 2026-11-01..2026-11-03 → 2 `out_of_period`.
4. **FX lookup** on the *converted* UTC date and currency → 2 `unsupported_currency`.
5. **Convert per event**: `amount_minor * usd_micros_per_minor / 10000` USD cents, half-up rounding (exact `Decimal`).
6. Attribute sales to gross and refunds to a positive refund amount at the *event's* UTC date/channel.
7. `sale_orders` = distinct order IDs among included **sale** events (all-period and per day).

Balance check: 27 unique = 20 included + 7 excluded (3 + 2 + 2), and 31 = 20 + 7 + 4 duplicates.

## Headline result (USD cents)

| Metric | Amount |
|---|---|
| Gross | 98,801 |
| Refunds (positive) | 17,678 |
| **Net** | **81,123** |
| Included events | 20 (15 sales, 5 refunds) |
| Distinct sale orders | 14 |

Daily (gross / refund / net / sale orders):

- 2026-11-01: 29,966 / 1,500 / 28,466 / 4
- 2026-11-02: 38,076 / 2,288 / 35,788 / 4
- 2026-11-03: 30,759 / 13,890 / 16,869 / 6

Channels (gross / refund / net / sale orders):

- partner: 23,611 / 1,998 / 21,613 / 4
- store: 33,523 / 2,180 / 31,343 / 5
- web: 41,667 / 13,500 / 28,167 / 5

Daily and channel rows sum exactly to the totals (the CLI asserts this, and the
acceptance contract re-verifies each sum and `gross - refund = net`).

## Reconciliation notes (the tricky rows)

- **Duplicates** `e02`, `e07`, `e18`, `e04` are byte-identical repeats and are dropped before classification, so `e04` (pending) is counted as a duplicate, not as `non_settled`.
- **`e06`** `2026-10-31T23:30-02:00` is **2026-11-01 01:30Z** — inside the window though its local date is October. `e20` `2026-11-03T23:30-02:00` is **2026-11-04 01:30Z** — outside the window though its local date is inside. `e21` `2026-11-01T00:30+02:00` is **2026-10-31 22:30Z** — outside. Conversions must precede the period filter; the reverse order would swap two events in and out of scope.
- **`e07`** `2026-11-01T23:30-02:00` = 2026-11-02 01:30Z, so it lands on day 2, not day 1.
- **`e13`** (JPY) and **`e27`** (CAD) fall inside the window but have no FX row → `unsupported_currency`; they are *not* excluded as out-of-period.
- **`e22`** (JPY, pending, 2026-11-04) is excluded as `non_settled` — the first applicable reason — even though it is also out of period and unsupported.
- **`e12`** is `cancelled` → `non_settled`; **`e04`** is `pending` but was already removed as a duplicate.
- **Refunds cross periods**: `e17` (order `o03`, sold 11-01 on store) and `e18` (order `o07`, sold 11-02) are charged to 11-03; `e11` (order `o02`, sold 11-01) to 11-02; `e26` (refund-only order `o21`) to 11-02 with no sale.
- **Order `o07`** has two captures (`e08` 12,000 on 11-02 and `e23` 2,500 on 11-02). Both amounts count; the order counts once, and only on 11-02. `o07`'s 12,000 refund on 11-03 is in that day's refunds even though its sales were on 11-02.
- **Distinct-order counts**: 15 sale events over 14 orders (`o07` twice), split 4 + 4 + 6 by day (no order sells on two different days), so the daily count sums to the all-period count here. That is a property of this data, not a general rule.
- **Refund-only order `o21`** (`26`, EUR 99) contributes refunds but no sale order.
- **Zero / tiny amounts**: `e25` is a 0-cent sale that still counts as an order (partner); `e24` GBP 125 = 158 cents and `e19` EUR 1 = 1 cent are real, small contributions. Rounding, e.g. `e06` 3,333 × 11,000 / 10,000 = 3,666.3 → 3,666, is applied per event, so many small events can drift a few cents from a single end-of-run rounding.

## Strongest supported observation

The web channel carries the largest gross (41,667 cents, 42% of gross) but the
smallest net (28,167) among the three channels, because a single 12,000-cent
refund on order `o07` (`e18`, 2026-11-03) plus `e05` (1,500) drives web refunds
to 13,500 — 76% of all refunds. On 2026-11-03 refunds reach 13,890 against
30,759 gross (45% of that day's gross; 11-01 and 11-02 were ~5% and ~6%). Net on
11-03 is therefore below both earlier days. Store is the most refund-efficient
channel (2,180 refunds on 33,523 gross).

## Caveats

- These are refunds *recorded* in the window attributed to the event date, not to
  the original sale date. The 11-03 refund spike is concentrated in two
  event-dated refunds of orders sold on 11-02 and 11-01; it is not evidence of a
  worsening refund rate. Refund-to-sale ratios here mix cohorts of different sale dates.
- 3-day window, tiny volumes (15 sales, 14 orders): no trend, seasonality, or
  statistical inference can be drawn. Daily gross varies 29,966–38,076 cents on
  4–6 orders per day.
- Revenue is not profit: no COGS, fees, shipping, tax, FX transaction costs, or
  chargeback costs are modelled. "Net" here is gross minus refunds only.
- Four unique events are excluded (3 pending/cancelled, 2 out-of-period, 2
  unsupported currency). JPY 120,000 (`e13`) and CAD 1,234 (`e27`) are real
  in-window activity that simply has no rate row; adding rates would raise gross.
  The pending `e04` (USD 400,000 minor = 40,000 cents) would materially change the
  totals if it later settles.
- FX is applied at the event's UTC date rate (a fixed daily snapshot), not at
  capture/settlement time; EUR/GBP rates move daily in `fx.csv` (e.g. EUR
  11,000 → 10,800 micros), so date assignment affects converted amounts.
- Deduplication keeps the first occurrence and assumes repeats are byte-identical
  (true here); conflicting duplicate IDs would need a separate resolution rule.
- Channel labels are used as supplied; no mapping/alias normalisation is applied.
- `analysis.json` includes a few additive fields beyond SPEC's required shape
  (`period`, `included_sales`, `included_refunds`, per-channel `sale_orders`,
  `currency`); all required pointers are present and unchanged in meaning.
