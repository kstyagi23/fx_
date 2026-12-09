# Revenue reconciliation

Reconcile the inclusive UTC reporting dates 2026-11-01 through 2026-11-03.
Inputs are `events.csv` and `fx.csv`; all records are synthetic.

Rules, in this order:

1. Deduplicate by `event_id`, keeping the first occurrence. Repeated IDs are
   byte-equivalent rows in the supplied data.
2. Exclude a unique event if its status is not `settled` (`non_settled`).
3. Convert the timestamp to UTC. Exclude events outside the reporting dates
   (`out_of_period`).
4. Look up the UTC date/currency in `fx.csv`; exclude missing rates
   (`unsupported_currency`). Count each exclusion under its first applicable reason.
5. `amount_minor` is a nonnegative integer in the currency's minor unit;
   `usd_micros_per_minor` is **micro-US-dollars per source minor unit**.
   Convert each event separately to USD cents with half-up rounding:
   `amount_minor * usd_micros_per_minor / 10000`.
6. A `sale` adds to gross revenue; a `refund` adds to the reported positive
   refund amount. Net = gross - refunds. Attribute both to the event's UTC date
   and channel, even when the original order was on an earlier date.
7. `sale_orders` counts distinct order IDs among included **sale** events;
   refund-only orders do not add to this count. Daily counts are distinct within
   that UTC date. Multiple capture events for one order are separate amounts.

Write a reusable standard-library CLI:

```text
python analyze.py events.csv fx.csv analysis.json
```

It must compute from the given input paths, not embed this dataset's answers.
Write `analysis.json` in this structure (numeric values below are types, not answers):

```text
{
  "rows_read": integer,
  "duplicates_removed": integer,
  "excluded": {"non_settled": integer, "out_of_period": integer, "unsupported_currency": integer},
  "included_events": integer,
  "sale_orders": integer,
  "gross_usd_cents": integer,
  "refund_usd_cents": integer,
  "net_usd_cents": integer,
  "daily": [
    {"date": "YYYY-MM-DD", "gross_usd_cents": integer, "refund_usd_cents": integer,
     "net_usd_cents": integer, "sale_orders": integer}
  ],
  "channels": [
    {"channel": string, "gross_usd_cents": integer, "refund_usd_cents": integer,
     "net_usd_cents": integer}
  ]
}
```

Include all three reporting days in ascending order and all included channels
alphabetically. Also write `BRIEF.md` with the reconciliation, the strongest
supported business observation, and data-quality/interpretation caveats.
Revenue is not profit; these three days do not establish a trend.
