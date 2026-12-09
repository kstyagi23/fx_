#!/usr/bin/env python3
"""Revenue reconciliation CLI (standard library only).

Usage:
    python analyze.py events.csv fx.csv analysis.json

Rules implemented exactly as specified in SPEC.md. All money math is done with
exact integer/Fraction arithmetic; conversions use half-up rounding on the
nonnegative amount, so no float error can creep in.
"""

import csv
import json
import sys
from datetime import datetime, timezone
from fractions import Fraction

REPORT_DATES = ("2026-11-01", "2026-11-02", "2026-11-03")
EXCLUSION_REASONS = ("non_settled", "out_of_period", "unsupported_currency")


def parse_utc_date(raw):
    """Parse an ISO-8601 timestamp and return its UTC date as 'YYYY-MM-DD'."""
    text = raw.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        # Inputs are specified with explicit offsets; assume UTC if omitted.
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).date().isoformat()


def half_up_cents(amount_minor, usd_micros_per_minor):
    """amount_minor * usd_micros_per_minor / 10000, rounded half-up, exactly."""
    value = Fraction(amount_minor * usd_micros_per_minor, 10000)
    return int((value + Fraction(1, 2)) // 1)


def load_fx(path):
    """Map (utc_date, currency) -> usd_micros_per_minor."""
    rates = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            key = (row["date"].strip(), row["currency"].strip().upper())
            rate = int(row["usd_micros_per_minor"].strip())
            if key in rates and rates[key] != rate:
                raise ValueError("conflicting FX rates for %s %s" % key)
            rates[key] = rate
    return rates


def analyze(events_path, fx_path):
    rates = load_fx(fx_path)

    rows_read = 0
    duplicates_removed = 0
    excluded = {reason: 0 for reason in EXCLUSION_REASONS}
    seen_ids = set()
    included = []

    with open(events_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            rows_read += 1
            event_id = row["event_id"].strip()
            if event_id in seen_ids:
                duplicates_removed += 1
                continue
            seen_ids.add(event_id)

            kind = row["kind"].strip()
            status = row["status"].strip()
            currency = row["currency"].strip().upper()
            channel = row["channel"].strip()

            if status != "settled":
                excluded["non_settled"] += 1
                continue

            utc_date = parse_utc_date(row["occurred_at"])
            if utc_date not in REPORT_DATES:
                excluded["out_of_period"] += 1
                continue

            rate = rates.get((utc_date, currency))
            if rate is None:
                excluded["unsupported_currency"] += 1
                continue

            amount_minor = int(row["amount_minor"].strip())
            if amount_minor < 0:
                raise ValueError("negative amount_minor on %s" % event_id)
            if kind not in ("sale", "refund"):
                raise ValueError("unexpected kind %r on %s" % (kind, event_id))

            included.append(
                {
                    "event_id": event_id,
                    "order_id": row["order_id"].strip(),
                    "kind": kind,
                    "date": utc_date,
                    "channel": channel,
                    "cents": half_up_cents(amount_minor, rate),
                }
            )

    daily = {
        d: {"date": d, "gross_usd_cents": 0, "refund_usd_cents": 0,
            "net_usd_cents": 0, "sale_orders": 0}
        for d in REPORT_DATES
    }
    channels = {}
    sale_order_sets = {d: set() for d in REPORT_DATES}
    all_sale_orders = set()
    gross_total = 0
    refund_total = 0

    for ev in included:
        cents = ev["cents"]
        day = daily[ev["date"]]
        ch = channels.setdefault(
            ev["channel"], {"channel": ev["channel"], "gross_usd_cents": 0,
                            "refund_usd_cents": 0, "net_usd_cents": 0}
        )
        if ev["kind"] == "sale":
            gross_total += cents
            day["gross_usd_cents"] += cents
            ch["gross_usd_cents"] += cents
            sale_order_sets[ev["date"]].add(ev["order_id"])
            all_sale_orders.add(ev["order_id"])
        else:
            refund_total += cents
            day["refund_usd_cents"] += cents
            ch["refund_usd_cents"] += cents

    for d in REPORT_DATES:
        daily[d]["sale_orders"] = len(sale_order_sets[d])
        daily[d]["net_usd_cents"] = (
            daily[d]["gross_usd_cents"] - daily[d]["refund_usd_cents"]
        )
    for ch in channels.values():
        ch["net_usd_cents"] = ch["gross_usd_cents"] - ch["refund_usd_cents"]

    return {
        "rows_read": rows_read,
        "duplicates_removed": duplicates_removed,
        "excluded": excluded,
        "included_events": len(included),
        "sale_orders": len(all_sale_orders),
        "gross_usd_cents": gross_total,
        "refund_usd_cents": refund_total,
        "net_usd_cents": gross_total - refund_total,
        "daily": [daily[d] for d in REPORT_DATES],
        "channels": [channels[k] for k in sorted(channels)],
    }


def main(argv):
    if len(argv) != 4:
        sys.stderr.write("usage: python analyze.py events.csv fx.csv analysis.json\n")
        return 2
    result = analyze(argv[1], argv[2])
    with open(argv[3], "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
