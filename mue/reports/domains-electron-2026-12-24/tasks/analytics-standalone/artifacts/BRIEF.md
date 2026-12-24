# Revenue reconciliation brief — 2026-11-01..2026-11-03 (UTC)

All figures are computed by `analyze.py` from `events.csv` and `fx.csv`; every
number below is reproducible with
`python analyze.py events.csv fx.csv analysis.json`. Money is USD cents, exact
integer arithmetic, converted per event with half-up rounding. Source hashes:
`events.csv` sha256 `df826671…f942f`, `fx.csv` sha256 `40447795…62e7`,
`SPEC.md` sha256 `59f01ec7…caf5` (all match the pinned contract).

## Headline

| Measure | USD cents | USD |
|---|---:|---:|
| Gross revenue | 98,801 | $988.01 |
| Refunds (reported positive) | 17,678 | $176.78 |
| Net revenue | 81,123 | $811.23 |
| Refunds as % of gross | — | 17.89% |

- `rows_read` 31; `duplicates_removed` 4; 27 unique events.
- `included_events` 20 (15 sales, 5 refunds); `sale_orders` 14 distinct orders.
- Both `daily` and `channels` sum exactly to the totals above (grids are
  independent cross-foot holds, not restatements).

## Reconciliation walk (31 rows → 20 included events)

| Step | Rule | Count | Events |
|---|---|---:|---|
| Rows read | header excluded | 31 | — |
| Dedupe by `event_id`, keep first | 1 | −4 | `e02`, `e04`, `e07`, `e18` |
| Status ≠ `settled` | 2 | −3 | `e04` pending, `e12` cancelled, `e22` pending |
| Outside UTC window | 3 | −2 | `e21` → 2026-10-31T22:30Z; `e20` → 2026-11-04T01:30Z |
| No fx rate for (UTC date, currency) | 4 | −2 | `e13` JPY 2026-11-02; `e27` CAD 2026-11-01 |
| **Included** | | **20** | |

Exclusions are counted once, under the first applicable reason: `e22` is both
pending *and* dated 2026-11-04, so it is booked as `non_settled`, not
`out_of_period`. `e04`, `e02`, `e07`, `e18` appear twice as byte-equivalent rows
and are counted once each; deduplication precedes status, so the duplicated
pending row `e04` is removed as a duplicate rather than as `non_settled`.

Offset handling changed which day two events belong to and which two were
dropped: `e06` (2026-10-31T23:30−02:00) is 2026-11-01T01:30Z and is included on
11-01; `e07` (2026-11-01T23:30−02:00) is 2026-11-02T01:30Z and lands on 11-02;
`e21` (2026-11-01T00:30+02:00) is 2026-10-31T22:30Z and drops out; `e20` moves
to 11-04 and drops out. A naive reading of the local date strings would
misplace three of these four.

## Daily (all three UTC dates, ascending)

| Date | Gross | Refunds | Net | Sale orders |
|---|---:|---:|---:|---:|
| 2026-11-01 | 29,966 | 1,500 | 28,466 | 4 |
| 2026-11-02 | 38,076 | 2,288 | 35,788 | 4 |
| 2026-11-03 | 30,759 | 13,890 | 16,869 | 6 |

## Channels (alphabetical)

| Channel | Gross | Refunds | Net | Refunds / gross |
|---|---:|---:|---:|---:|
| partner | 23,611 | 1,998 | 21,613 | 8.46% |
| store | 33,523 | 2,180 | 31,343 | 6.50% |
| web | 41,667 | 13,500 | 28,167 | 32.40% |

## Strongest supported observation

**Refund timing, not sales volume, drives this window, and it flips the channel
ranking.** Web books the largest gross (41,667 of 98,801 = 42.17%) but only
28,167 net, because 12,000 of its 13,500 refund cents is a single event: `e18`
refunds the full value of order `o07` (sale `e08`, 12,000 cents on 11-02) on
11-03. That one refund is 86.39% of all 11-03 refunds, which is why 11-03 shows
the highest order count (6) alongside the lowest net (16,869, down 18,919 cents
from 11-02). On net, store (31,343) outranks web (28,167) — a 3,176-cent
reversal of the gross ordering. Order `o07` illustrates the attribution rule:
its 11-02 captures (`e08` 12,000 + `e23` 2,500) are separate amounts counted
once toward `sale_orders`, and the refund is attributed to 11-03 and web, where
the refund event sits — not back to the original sale date.

## Reproducing and verifying these numbers

- `python analyze.py events.csv fx.csv analysis.json` regenerates `analysis.json`
  (stdlib only; reads whatever input paths it is given, no embedded answers).
- `python crosscheck.py` is an independent second implementation (Decimal
  `ROUND_HALF_UP`, different traversal) that recomputes every exclusion, daily
  and channel line; it prints `CROSSCHECK_MATCH True` and matches
  `analysis.json` field for field.
- `python gen_test.py` perturbs the inputs (drops events, empties the file) to
  confirm the CLI recomputes rather than replaying constants, and re-checks the
  cross-foot identities on the perturbed results.
- `task_check` returned `verified`: the pinned contract's pointers
  (`/excluded`, `/included_events`, `/sale_orders`, `/daily`, `/channels`) and
  its arithmetic assertions (daily and channel sums equal the top-level totals;
  gross − refunds = net) all hold, and the three source hashes match.

## Caveats

- **Not profit.** These are gross/refund/net revenue figures. No COGS, fees,
  fulfilment, tax, or chargeback costs are in the inputs. Revenue ≠ profit.
- **No trend.** Three days, 20 included events, synthetic data. Day-to-day moves
  here are single-event artifacts (one $120.00 refund explains most of the 11-03
  swing); nothing here supports a growth or decline claim.
- **Refund attribution is event-dated.** Net per day and per channel is a cash
  flow view, not a cohort view. `e18` reverses an 11-02 sale on 11-03; `e05`
  and `e17`/`e11` likewise belong to orders captured on earlier dates or the
  same date. Daily net is therefore not "sales of that day less goodwill on
  those sales."
- **Two currencies are unrecoverable from these inputs.** `e13` (JPY 120,000,
  partner, 11-02) and `e27` (CAD 1,234, store, 11-01) have no rate on any date
  in `fx.csv`. They are excluded as `unsupported_currency`; the reported totals
  are therefore a floor for settled activity, not a complete count. Their USD
  value is unknown and no counterfactual is estimated here.
- **Rounding.** Conversion is per event, half-up, so totals carry sub-cent
  rounding drift: gross rounds to 98,801 against an exact 98,801.21 (−0.21),
  refunds to 17,678 against 17,677.91 (+0.09), net 81,123 against an exact
  81,123.30. Six events were adjusted: `e06` 3666.3→3666, `e07` 5085.24→5085,
  `e09` 9811.09→9811, `e19` 1.08→1, `e24` 157.5→158, `e26` 107.91→108. The
  drift is immaterial but means rounded line items will not reproduce exact
  decimal conversions.
- **Near-zero events inflate counts.** `e25` is a 0-cent sale (USD 0, partner,
  order `o20`) and `e19` converts EUR 0.01 to 1 cent. Both count in
  `included_events`, and `e25` adds order `o20` to `sale_orders` (and to
  11-03's count of 6) with no revenue behind it. `sale_orders` counts orders,
  not profitable orders.
- **Refund-only orders do not count as sales.** `e26` (order `o21`, EUR 99,
  partner, 11-02) is a refund with no sale in the window, so `o21` is in neither
  the gross nor the `sale_orders` count but does reduce net.
- **Fx is date- and currency-specific.** EUR/GBP move across the three days
  (EUR 11000→10900→10800; GBP 12500→12400→12600), so the same local amount on
  a different UTC date converts differently; `e06` converted at 11000 on 11-01
  because that is its UTC date, not its local 10-31 date.
- **Deduplication assumes byte-equivalent repeats.** The spec's dedupe is by
  `event_id` keeping the first occurrence. That is safe here because the
  repeated rows are identical; with divergent duplicates the rule would
  silently keep the first value.
- **`net_usd_cents` is a signed arithmetic residual.** Nothing in the inputs
  reconciles to a bank settlement, so refunds are treated as fully accepted at
  reported value with no timing lag beyond the event date.
