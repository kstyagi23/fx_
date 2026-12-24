# Revenue reconciliation brief — 2026-11-01 through 2026-11-03 (UTC)

Inputs: `events.csv` (31 data rows, synthetic) and `fx.csv` (daily micro-USD rates
per source minor unit). Output: `analysis.json`, produced by
`python analyze.py events.csv fx.csv analysis.json`.

All amounts below are **USD cents** and are exact integers; the converter uses
integer arithmetic only, so no binary floating point touches the money.

## 1. Row flow: 31 rows → 20 included events

| Step | Count | Running rows |
|---|---|---|
| Data rows read from `events.csv` | 31 | 31 |
| − duplicates removed by `event_id` (keep first) | 4 | 27 |
| unique events | 27 | 27 |
| − `non_settled` (status ≠ `settled`) | 3 | 24 |
| − `out_of_period` (UTC date outside 11-01…11-03) | 2 | 22 |
| − `unsupported_currency` (no fx row for UTC date + currency) | 2 | 20 |
| = **included events** | **20** | 20 |

Check: `rows_read` 31 = 4 duplicates + 7 exclusions + 20 included. Each exclusion
is counted under its **first** applicable reason only.

### Duplicates removed (4)
`e02`, `e04`, `e07`, `e18` each appear twice; the repeated rows are identical in
every field, so keeping the first occurrence is order-independent here.

### Exclusions, by first applicable reason (7)
- **`non_settled` = 3**: `e04` (pending), `e12` (cancelled), `e22` (pending).
  `e22` is also out of period (2026-11-04T00:00Z) *and* has no JPY rate — it is
  counted once, under `non_settled`, because status is evaluated first.
- **`out_of_period` = 2**: `e20` (local 2026-11-03T23:30:00-02:00 → 2026-11-04T01:30Z)
  and `e21` (local 2026-11-01T00:30:00+02:00 → 2026-10-31T22:30Z). Both are
  settled and would otherwise have been included; the UTC conversion moves them
  across the window edge on the *third* and *first* days respectively.
- **`unsupported_currency` = 2**: `e13` (JPY, UTC date 11-02) and `e27` (CAD,
  UTC date 11-01). `fx.csv` supplies only USD/EUR/GBP, so these cannot be
  converted; they are dropped rather than guessed.

Two boundary events move *into* the window and are included: `e06`
(2026-10-31T23:30:00-02:00 → 2026-11-01T01:30Z, attributed to 11-01) and `e07`
(2026-11-01T23:30:00-02:00 → 2026-11-02T01:30Z, attributed to 11-02 and priced at
the **11-02** GBP rate, not the 11-01 one).

## 2. Conversion rule

Each included event is converted on its own, using the rate for its own **UTC**
date and currency:

```
usd_cents = floor((amount_minor * usd_micros_per_minor + 5000) / 10000)
```

Adding half the denominator and flooring is exactly half-up for nonnegative
inputs. Worked cases, with the exact unrounded value:

| Event | UTC date | Currency | amount_minor | micros | Exact cents | Reported |
|---|---|---|---|---|---|---|
| e01 | 11-01 | USD | 10000 | 10000 | 10000.00 | 10000 |
| e06 | 11-01 | EUR | 3333 | 11000 | 3666.30 | 3666 |
| e24 | 11-03 | GBP | 125 | 12600 | 157.50 | **158** (half-up) |
| e19 | 11-03 | EUR | 1 | 10800 | 1.08 | 1 |
| e07 | 11-02 | GBP | 4101 | 12400 | 5085.24 | 5085 |
| e09 | 11-02 | EUR | 9001 | 10900 | 9811.09 | 9811 |
| e26 | 11-02 | EUR | 99 | 10900 | 107.91 | 108 |
| e25 | 11-03 | USD | 0 | 10000 | 0.00 | 0 |

Rates differ by day: EUR is 11000 / 10900 / 10800 and GBP is 12500 / 12400 /
12600 micros per minor unit across 11-01 / 11-02 / 11-03, so attributing an event
to the wrong UTC date would change its USD value, not just its bucket.

## 3. Totals

| Metric | USD cents |
|---|---|
| `gross_usd_cents` | 98,801 |
| `refund_usd_cents` | 17,678 |
| `net_usd_cents` | **81,123** |

Gross − refund = 98,801 − 17,678 = 81,123 = net. ✓

`sale_orders` = **14** distinct order IDs among included **sale** events:
o01, o02, o03, o05, o06, o07, o08, o09, o12, o13, o14, o15, o19, o20.
Notes: `e23` is a second capture for `o07`, so `o07` contributes one order and
two amounts (12000 + 2500). `e25` is a settled zero-amount sale: it adds 0 cents
but still counts `o20` as an order. Refund-only orders (none occur here beyond
orders that also had a sale) would not add to the count, and the refunds for
`o01`, `o02`, `o03`, `o07` do not remove their sale-order credit.

### Daily (all three reporting days, ascending)

| Date | Gross | Refund | Net | Sale orders |
|---|---|---|---|---|
| 2026-11-01 | 29,966 | 1,500 | 28,466 | 4 |
| 2026-11-02 | 38,076 | 2,288 | 35,788 | 4 |
| 2026-11-03 | 30,759 | 13,890 | 16,869 | 6 |
| **Sum** | **98,801** | **17,678** | **81,123** | 14 (distinct overall) |

Daily gross, refund and net each sum exactly to the totals. Daily sale-order
counts (4 + 4 + 6 = 14) also sum to the overall figure **only because no order ID
recurs across two different UTC dates in this dataset**; the overall count is
distinct-across-the-period, so it is not guaranteed to equal the sum of daily
counts in general.

### Channels (alphabetical)

| Channel | Gross | Refund | Net |
|---|---|---|---|
| partner | 23,611 | 1,998 | 21,613 |
| store | 33,523 | 2,180 | 31,343 |
| web | 41,667 | 13,500 | 28,167 |
| **Sum** | **98,801** | **17,678** | **81,123** |

Channel sums reconcile to the same totals. Attribution follows the event's own
UTC date and channel, so `e11` (a 11-02 refund of a 11-01 `o02` sale) lands on
11-02 in `store`, and `e17`/`e18` refunds of earlier sales land on 11-03 in
`partner`/`web` respectively.

## 4. Strongest supported business observation

**Gross revenue is spread fairly evenly across the three days, but refunds are
not: 13,890 of the 17,678 cents refunded (78.6%) fall on 2026-11-03, which
alone turns that day's 30,759 cents of gross into 16,869 cents of net — barely
57% of the 11-02 net of 35,788.** Two USD refunds that day (`e18` for 12,000 on
`o07`, and `e17` for 1,890 on `o03`) drive it, and `o07`'s 12,000-cent sale was
itself on 11-02, so the 11-02/11-03 split flatters 11-02 and penalises 11-03.
By channel, `web` books the highest gross (41,667) but the weakest net (28,167),
because it carries 13,500 cents of refunds — 32.4% of its gross, versus 8.5% for
`partner` and 6.5% for `store`. The defensible takeaway is therefore about
**refund concentration on web in this short window**, and the derived warning
that gross ranking and net ranking disagree (`web` #1 gross, #3 net).

## 5. Caveats

- **Revenue is not profit.** These are gross sales, refunds and net revenue in
  USD cents. No cost of goods, payment fees, chargebacks, taxes, shipping or
  overheads are in the data; net revenue here is not margin, gross profit, or
  cash collected.
- **Three days do not establish a trend.** Three points, 20 included events and
  14 orders are far too few for seasonality, growth or run-rate claims, and the
  day-to-day refund swing above is driven by two individual transactions. The
  synthetic nature of the data means there is no real business to extrapolate to
  anyway.
- **Data is synthetic and small.** 31 rows total; every percentage here is a
  ratio of a handful of events, so no statistical precision should be inferred.
- **Exclusions are material, not noise.** 7 of 27 unique events (26%) were
  dropped: unsettled, out-of-window or unconvertible. Revenue for excluded
  events is simply unknown in USD; a pending capture (`e04`, 400,000 micros =
  40,000 cents if it settles) could change totals substantially in a future
  period. This reconciliation says nothing about what happens to them later.
- **Per-event rounding.** Each event rounds half-up independently to whole
  cents, so a total is not the rounded total of unrounded amounts. The rounding
  residue is small here (largest: e24 +0.5 → 158, e06 +0.30, e26 −0.09), but
  totalling first would give slightly different figures. The half-up rule is a
  convention required by the spec, not an accounting standard.
- **Daily FX lookup.** One rate per (UTC date, currency); no intraday, bid/ask or
  fee spread, and an event at 23:30 local uses the rate of its *UTC* date, which
  can differ from the rate its local date would have given. `fx.csv` covers only
  USD/EUR/GBP, so JPY and CAD events are excluded — their real USD value is not
  zero, and excluding them understates total volume.
- **UTC date attribution.** All bucket assignments use the UTC date, not the
  local date in the timestamp. Two window-edge events move dates because of this
  (`e06`, `e07` in; `e20`, `e21` out). A local-date report would not match this
  one.
- **Duplicate handling.** Duplicate IDs were kept-first per spec and were
  byte-identical here; had a repeat carried different fields the script would
  keep the first and print a warning to stderr rather than merge them.
- **Window default.** The CLI derives the inclusive window from the date span of
  `fx.csv` (2026-11-01…2026-11-03), which matches the spec's reporting dates;
  `--start`/`--end` can pin it explicitly for other datasets.

## 6. Reproduction

```
python analyze.py events.csv fx.csv analysis.json
```

`analyze.py` is standard-library only, reads only the two input paths given on
the command line, embeds no answers from this dataset, validates headers and
integer fields, bounds row counts, and fails with a nonzero exit and a message
on malformed input.
