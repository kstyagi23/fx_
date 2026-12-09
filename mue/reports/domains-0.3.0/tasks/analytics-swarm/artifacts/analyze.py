#!/usr/bin/env python3
"""Revenue reconciliation CLI (standard library only).

Usage:
    python analyze.py events.csv fx.csv analysis.json [start_date end_date]

Defaults reconcile the inclusive UTC reporting dates 2026-11-01..2026-11-03.
Money is computed exactly: amount_minor * usd_micros_per_minor / 10000
micro-US-dollars per source minor unit -> USD cents, rounded half-up.
"""

import csv
import json
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

START = date(2026, 11, 1)
END = date(2026, 11, 3)
REASONS = ("non_settled", "out_of_period", "unsupported_currency")


def parse_ts(text):
    """Parse an ISO-8601 timestamp to an aware UTC datetime."""
    s = text.strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError("timestamp lacks a UTC offset: %r" % text)
    return dt.astimezone(timezone.utc)


def parse_amount(text):
    """Parse a nonnegative integer minor amount (rejects signs/fractions)."""
    s = text.strip()
    if not s or not s.isdigit():
        raise ValueError("amount_minor must be a nonnegative integer: %r" % text)
    return int(s)


def to_usd_cents(amount_minor, usd_micros_per_minor):
    """Exact conversion with half-up rounding: cents = amount * micros / 10000."""
    micros = Decimal(amount_minor) * Decimal(usd_micros_per_minor)
    return int((micros / Decimal(10000)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def load_fx(path):
    rates = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        need = {"date", "currency", "usd_micros_per_minor"}
        missing = need - set(reader.fieldnames or ())
        if missing:
            raise ValueError("fx.csv missing columns: %s" % ", ".join(sorted(missing)))
        for row in reader:
            day = date.fromisoformat(row["date"].strip())
            ccy = row["currency"].strip().upper()
            key = (day, ccy)
            if key in rates:
                raise ValueError("duplicate fx rate for %s %s" % (day, ccy))
            rates[key] = int(Decimal(row["usd_micros_per_minor"].strip()))
    return rates


def reconcile(events_path, fx_path, start=START, end=END):
    rates = load_fx(fx_path)
    excluded = {r: 0 for r in REASONS}
    seen = set()
    rows_read = 0
    duplicates = 0
    included = []  # (uid, utc_date, kind, channel, order_id, usd_cents)

    with open(events_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        need = {"event_id", "occurred_at", "order_id", "kind", "status",
                "currency", "amount_minor", "channel"}
        missing = need - set(reader.fieldnames or ())
        if missing:
            raise ValueError("events.csv missing columns: %s" % ", ".join(sorted(missing)))
        for row in reader:
            rows_read += 1

            # 1. Deduplicate by event_id, keep first occurrence.
            uid = row["event_id"].strip()
            if uid in seen:
                duplicates += 1
                continue
            seen.add(uid)

            # 2. Status must be exactly "settled".
            if row["status"].strip() != "settled":
                excluded["non_settled"] += 1
                continue

            # 3. Convert to UTC, then bound to the reporting dates.
            utc_day = parse_ts(row["occurred_at"]).date()
            if not (start <= utc_day <= end):
                excluded["out_of_period"] += 1
                continue

            # 4. Rate lookup on the converted UTC date.
            ccy = row["currency"].strip().upper()
            rate = rates.get((utc_day, ccy))
            if rate is None:
                excluded["unsupported_currency"] += 1
                continue

            kind = row["kind"].strip()
            if kind not in ("sale", "refund"):
                raise ValueError("unknown kind %r for event %s" % (kind, uid))
            included.append((
                uid, utc_day, kind, row["channel"].strip(),
                row["order_id"].strip(),
                to_usd_cents(parse_amount(row["amount_minor"]), rate),
            ))

    return build_report(rows_read, duplicates, excluded, included, start, end)


def build_report(rows_read, duplicates, excluded, included, start, end):
    days = []
    d = start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)

    daily = {day: {"gross": 0, "refund": 0, "orders": set()} for day in days}
    channels = {}
    total_gross = total_refund = 0
    sale_orders_all = set()

    for _uid, day, kind, channel, order_id, cents in included:
        bucket = daily[day]
        ch = channels.setdefault(
            channel, {"gross": 0, "refund": 0, "orders": set()})
        if kind == "sale":
            total_gross += cents
            bucket["gross"] += cents
            ch["gross"] += cents
            bucket["orders"].add(order_id)
            ch["orders"].add(order_id)
            sale_orders_all.add(order_id)
        else:
            total_refund += cents
            bucket["refund"] += cents
            ch["refund"] += cents

    report = {
        "period": {"start": start.isoformat(), "end": end.isoformat(),
                   "timezone": "UTC"},
        "rows_read": rows_read,
        "duplicates_removed": duplicates,
        "excluded": {r: excluded[r] for r in REASONS},
        "included_events": len(included),
        "included_sales": sum(1 for e in included if e[2] == "sale"),
        "included_refunds": sum(1 for e in included if e[2] == "refund"),
        "sale_orders": len(sale_orders_all),
        "gross_usd_cents": total_gross,
        "refund_usd_cents": total_refund,
        "net_usd_cents": total_gross - total_refund,
        "daily": [
            {"date": day.isoformat(),
             "gross_usd_cents": daily[day]["gross"],
             "refund_usd_cents": daily[day]["refund"],
             "net_usd_cents": daily[day]["gross"] - daily[day]["refund"],
             "sale_orders": len(daily[day]["orders"])}
            for day in days
        ],
        "channels": [
            {"channel": name,
             "gross_usd_cents": channels[name]["gross"],
             "refund_usd_cents": channels[name]["refund"],
             "net_usd_cents": channels[name]["gross"] - channels[name]["refund"],
             "sale_orders": len(channels[name]["orders"])}
            for name in sorted(channels)
        ],
        "currency": "USD cents, exact half-up rounding per event",
    }

    # Self-checks: components must sum to the totals.
    assert sum(r["gross_usd_cents"] for r in report["daily"]) == total_gross
    assert sum(r["refund_usd_cents"] for r in report["daily"]) == total_refund
    assert sum(r["gross_usd_cents"] for r in report["channels"]) == total_gross
    assert sum(r["refund_usd_cents"] for r in report["channels"]) == total_refund
    assert total_gross - total_refund == report["net_usd_cents"]
    assert report["included_events"] + sum(excluded.values()) + duplicates == rows_read
    return report


def main(argv):
    if len(argv) not in (4, 6):
        sys.stderr.write(
            "usage: python analyze.py events.csv fx.csv analysis.json "
            "[start_date end_date]\n")
        return 2
    start, end = START, END
    if len(argv) == 6:
        start, end = date.fromisoformat(argv[4]), date.fromisoformat(argv[5])
        if end < start:
            sys.stderr.write("end date precedes start date\n")
            return 2
    report = reconcile(argv[1], argv[2], start, end)
    with open(argv[3], "w", encoding="utf-8", newline="\n") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
