# Revenue reconciliation — 2026-11-01 to 2026-11-03 (UTC)

All figures below were produced by `python analyze.py events.csv fx.csv analysis.json`
and are USD **cents**. Inputs are synthetic. Every number is an exact integer
computed with integer/`Fraction` arithmetic (no floats).

## Headline

| Metric | USD cents | USD |
| --- | ---: | ---: |
| Gross revenue | 98,801 | 988.01 |
| Refunds (positive) | 17,678 | 176.78 |
| Net revenue | 81,123 | 811.23 |
| Distinct sale orders | 14 | — |

Gross-to-refund ratio: 17,678 / 98,801 = 17.89 %. Revenue is **not** profit;
there is no cost, fee, tax or chargeback data here.

## Funnel (every input row accounted for)

| Row set | Count |
| --- | ---: |
| Rows read | 31 |
| Duplicates removed (first occurrence kept) | 4 |
| Excluded — `non_settled` | 3 |
| Excluded — `out_of_period` | 2 |
| Excluded — `unsupported_currency` | 2 |
| **Included events** | **20** |

Check: 31 − 4 − 3 − 2 − 2 = 20, and 20 included = 16 sales + 4 refunds.

- **Duplicates:** `e02`, `e07`, `e18`, `e04` each appear twice as byte-identical
  rows; the second copy of each is dropped (4 removals, no amount changes).
- **`non_settled` (3):** `e04` (pending, USD 400.00), `e12` (cancelled, EUR),
  `e22` (pending, JPY). Excluded before any date/currency test.
- **`out_of_period` (2):** `e21` (`2026-11-01T00:30+02:00` → 2026-10-31T22:30Z) and
  `e20` (`2026-11-03T23:30-02:00` → 2026-11-04T01:30Z). Note that `e06`,
  whose local date is Oct 31, is *inside* the period once converted to UTC and is
  included — see the offset table below.
- **`unsupported_currency` (2):** `e13` (JPY on 2026-11-02) and `e27` (CAD on
  2026-11-01) are settled and in period, but `fx.csv` has no rate for them.

## Local-offset timestamps (the main reconciliation trap)

Three rows carry non-UTC offsets; each is converted to UTC *before* the date
test and the FX lookup:

| Event | Local value | UTC date | Outcome |
| --- | --- | --- | --- |
| `e06` | 2026-10-31T23:30-02:00 | 2026-11-01 01:30 | included (Nov 1, EUR @11,000 → 3,667 cents) |
| `e21` | 2026-11-01T00:30+02:00 | 2026-10-31 22:30 | `out_of_period` |
| `e20` | 2026-11-03T23:30-02:00 | 2026-11-04 01:30 | `out_of_period` |

The FX rate is looked up on the **UTC** date, not the local date.

## Daily (UTC, ascending; all three days present)

| Date | Gross | Refunds | Net | Sale orders |
| --- | ---: | ---: | ---: | ---: |
| 2026-11-01 | 29,966 | 1,500 | 28,466 | 4 |
| 2026-11-02 | 38,076 | 2,288 | 35,788 | 4 |
| 2026-11-03 | 30,759 | 13,890 | 16,869 | 6 |
| **Total** | **98,801** | **17,678** | **81,123** | — |

Daily sale-order counts are distinct order IDs with an included sale on that
date: Nov 1 `o01,o02,o03,o05`; Nov 2 `o07,o08,o09,o11`; Nov 3 `o12,o13,o14,o15,o19,o20`.
The Nov 3 refunds for `o03` (Nov 1 sale) and `o07` (Nov 2 sale) stay on Nov 3,
so the daily order counts do not add to the 14 order-level distinct count
(`o01`–`o03`, `o05`–`o09`, `o11`–`o16`, `o19`, `o20`).

## Channels (alphabetical)

| Channel | Gross | Refunds | Net | Refund rate |
| --- | ---: | ---: | ---: | ---: |
| partner | 23,611 | 1,998 | 21,613 | 8.46 % |
| store | 33,523 | 2,180 | 31,343 | 6.50 % |
| web | 41,667 | 13,500 | 28,167 | 32.40 % |
| **Total** | **98,801** | **17,678** | **81,123** | 17.89 % |

## Strongest supported observation

**Web is the largest gross channel (42.2 % of gross) but the weakest on a net
basis.** Web refunds are 13,500 cents — 76.4 % of all refunds — giving a 32.40 %
refund rate versus 6.50 % (store) and 8.46 % (partner). Web net (28,167) trails
store net (31,343) despite 24 % more gross. Two of the web refunds are full-value
reversals: `e18` (12,000 on `o07`) exactly reverses the 12,000 web sale on Nov 2,
and `e05` (1,500) reverses part of the 10,000 web sale on Nov 1. Removing just
`e18` would lift enterprise-wide net by ~14.8 %. Supported by the data; still a
three-day, low-volume signal (see caveats).

## Caveats

1. **Tiny sample.** 20 included events, 16 sales, 14 orders. A single event moves
   channel percentages by several points; nothing here is statistically
   meaningful. Three days do not establish a trend.
2. **Revenue ≠ profit.** No COGS, shipping, payment fees, taxes or chargebacks.
3. **Sale-order date drift.** Refunds are attributed to the refund date, and
   `sale_orders` counts orders whose *sale* fell on that date, so daily order
   counts and refund-heavy days are not a per-day conversion or AOV measure.
   Order `o07` illustrates this: a Nov 2 sale, a Nov 2 add-on capture (`e23`,
   2,500) and a Nov 3 full refund (`e18`).
4. **Multiple captures.** `e08`/`e18` (12,000) and `e23` (2,500) are separate
   captures on `o07`; each counts as its own amount, so gross for `o07` is 14,500
   while only one order is counted. Amounts are not deduplicated by order.
5. **Excluded revenue is real but uncounted.** `e13` (JPY 120,000 partner) and
   `e27` (CAD store) are settled and in period; with rates they would raise
   partner/store totals. Their absence is not evidence of no revenue. Similarly
   the pending `e04` (USD 400.00) and `e22` are not yet revenue.
6. **Half-up rounding, not banker's.** Several conversions are exact ties and
   round up, e.g. `e07` 41.01 × 1.24 = 50.85 c → **51 c**, `e26` 0.99 × 1.09 =
   1.0791 c → **1 c**, `e24` 125 × 1.26 / 100 = 1.575 c → **2 c**. `e19` (1 EUR
   cent @ 1.08) rounds to **0 c** and is still counted as an included sale and an
   order. Rounding per event before aggregation (as required) can differ by a
   cent from rounding aggregates.
7. **Duplicate assumption.** Deduplication keeps the first occurrence and assumes
   repeated IDs are identical (true for the supplied rows). A repeated ID with
   differing content would silently keep the first.
8. **FX is a single daily rate** per date/currency; no intraday or settlement-date
   rate variance is modeled. `e18` reverses an amount converted at the Nov 2 EUR
   rate regime but is refunded in USD, so the refund does not inherit the sale's
   FX basis.
9. **Channel taxonomy is not validated.** Channels come from the event rows;
   "web"/"store"/"partner" are taken as given and other values would appear as
   new channels.
