#!/usr/bin/env python3
"""Reconcile synthetic payment events against daily FX rates.

Usage:
    python analyze.py events.csv fx.csv analysis.json

Standard library only. Money is handled in integer USD cents with exact
half-up rounding (no floating point).
"""

import csv
import json
import sys
from datetime import datetime, timedelta, timezone

REPORT_START_DATE = (2026, 11, 1)
REPORT_END_DATE = (2026, 11, 3)
REPORT_DATES = ["2026-11-01", "2026-11-02", "2026-11-03"]
SETTLED = "settled"
KIND_SALE = "sale"
KIND_REFUND = "refund"
# usd_micros_per_minor is micro-USD per source minor unit; 10000 micro-USD = 1 cent.
MICROS_PER_CENT = 10000


class DataError(Exception):
    """Raised for input that cannot be interpreted safely."""


def parse_utc_timestamp(text, row_number):
    """Parse an ISO-8601 timestamp and return an aware UTC datetime."""
    raw = (text or "").strip()
    if not raw:
        raise DataError("row %d: empty occurred_at" % row_number)
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") or raw.endswith("z") else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise DataError("row %d: unparseable occurred_at %r" % (row_number, text))
    if parsed.tzinfo is None:
        # Spec: timestamps without an offset are taken as UTC; flag via warning list.
        WARNINGS.append("row %d: naive timestamp %r assumed UTC" % (row_number, raw))
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_int(text, field, row_number):
    raw = (text or "").strip()
    if raw == "":
        raise DataError("row %d: empty %s" % (row_number, field))
    try:
        return int(raw)
    except ValueError:
        raise DataError("row %d: non-integer %s %r" % (row_number, field, text))


def convert_to_cents(amount_minor, micros_per_minor, row_number):
    """Exact half-up rounding of amount_minor * micros_per_minor / 10000."""
    if amount_minor < 0:
        raise DataError("row %d: negative amount_minor" % row_number)
    if micros_per_minor < 0:
        raise DataError("row %d: negative fx rate" % row_number)
    numerator = amount_minor * micros_per_minor
    return (numerator + MICROS_PER_CENT // 2) // MICROS_PER_CENT


def load_fx(path):
    rates = {}
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"date", "currency", "usd_micros_per_minor"}
        if reader.fieldnames is None or not required.issubset(
            {name.strip() for name in reader.fieldnames if name}
        ):
            raise DataError("fx.csv: missing required columns %s" % sorted(required))
        for index, row in enumerate(reader, start=2):
            date_text = (row.get("date") or "").strip()
            currency = (row.get("currency") or "").strip().upper()
            if not date_text or not currency:
                continue
            key = (date_text, currency)
            rate = parse_int(row.get("usd_micros_per_minor"), "usd_micros_per_minor", index)
            if key in rates and rates[key] != rate:
                raise DataError(
                    "fx.csv: conflicting rates for %s/%s (%d vs %d)"
                    % (date_text, currency, rates[key], rate)
                )
            rates[key] = rate
    return rates


def load_events(path):
    records = []
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise DataError("events.csv: no header row")
        for index, row in enumerate(reader, start=2):
            if all((value or "").strip() == "" for value in row.values() if isinstance(value, str)):
                continue
            records.append((index, row))
    return records


def reconcile(events_path, fx_path):
    rates = load_fx(fx_path)
    raw_rows = load_events(events_path)
    rows_read = len(raw_rows)

    excluded = {"non_settled": 0, "out_of_period": 0, "unsupported_currency": 0}
    seen_ids = set()
    duplicates_removed = 0
    included = []

    for row_number, row in raw_rows:
        event_id = (row.get("event_id") or "").strip()
        if not event_id:
            raise DataError("row %d: missing event_id" % row_number)
        if event_id in seen_ids:
            duplicates_removed += 1
            continue
        seen_ids.add(event_id)

        status = (row.get("status") or "").strip()
        if status != SETTLED:
            excluded["non_settled"] += 1
            continue

        occurred = parse_utc_timestamp(row.get("occurred_at"), row_number)
        if not (REPORT_START_DATE <= (occurred.year, occurred.month, occurred.day) <= REPORT_END_DATE):
            excluded["out_of_period"] += 1
            continue

        date_text = "%04d-%02d-%02d" % (occurred.year, occurred.month, occurred.day)
        currency = (row.get("currency") or "").strip().upper()
        rate = rates.get((date_text, currency))
        if rate is None:
            excluded["unsupported_currency"] += 1
            continue

        kind = (row.get("kind") or "").strip().lower()
        if kind not in (KIND_SALE, KIND_REFUND):
            raise DataError("row %d: unknown kind %r" % (row_number, row.get("kind")))

        amount_minor = parse_int(row.get("amount_minor"), "amount_minor", row_number)
        cents = convert_to_cents(amount_minor, rate, row_number)
        channel = (row.get("channel") or "").strip()
        if not channel:
            raise DataError("row %d: missing channel" % row_number)

        included.append(
            {
                "event_id": event_id,
                "date": date_text,
                "channel": channel,
                "kind": kind,
                "order_id": (row.get("order_id") or "").strip(),
                "cents": cents,
            }
        )

    daily = {date: {"gross_usd_cents": 0, "refund_usd_cents": 0, "sale_orders": 0,
                    "order_ids": set()} for date in REPORT_DATES}
    channels = {}
    sale_orders_overall = set()

    for event in included:
        day = daily[event["date"]]
        channel = channels.setdefault(
            event["channel"], {"gross_usd_cents": 0, "refund_usd_cents": 0}
        )
        if event["kind"] == KIND_SALE:
            day["gross_usd_cents"] += event["cents"]
            channel["gross_usd_cents"] += event["cents"]
            if event["order_id"]:
                day["order_ids"].add(event["order_id"])
                sale_orders_overall.add(event["order_id"])
        else:
            day["refund_usd_cents"] += event["cents"]
            channel["refund_usd_cents"] += event["cents"]

    daily_out = []
    for date in REPORT_DATES:
        day = daily[date]
        daily_out.append(
            {
                "date": date,
                "gross_usd_cents": day["gross_usd_cents"],
                "refund_usd_cents": day["refund_usd_cents"],
                "net_usd_cents": day["gross_usd_cents"] - day["refund_usd_cents"],
                "sale_orders": len(day["order_ids"]),
            }
        )

    channels_out = []
    for name in sorted(channels):
        totals = channels[name]
        channels_out.append(
            {
                "channel": name,
                "gross_usd_cents": totals["gross_usd_cents"],
                "refund_usd_cents": totals["refund_usd_cents"],
                "net_usd_cents": totals["gross_usd_cents"] - totals["refund_usd_cents"],
            }
        )

    gross_total = sum(item["gross_usd_cents"] for item in daily_out)
    refund_total = sum(item["refund_usd_cents"] for item in daily_out)

    return {
        "rows_read": rows_read,
        "duplicates_removed": duplicates_removed,
        "excluded": excluded,
        "included_events": len(included),
        "sale_orders": len(sale_orders_overall),
        "gross_usd_cents": gross_total,
        "refund_usd_cents": refund_total,
        "net_usd_cents": gross_total - refund_total,
        "daily": daily_out,
        "channels": channels_out,
    }


WARNINGS = []


def main(argv):
    if len(argv) != 4:
        sys.stderr.write("usage: python analyze.py events.csv fx.csv analysis.json\n")
        return 2
    try:
        result = reconcile(argv[1], argv[2])
    except (OSError, DataError) as error:
        sys.stderr.write("error: %s\n" % error)
        return 1
    with open(argv[3], "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    for warning in WARNINGS:
        sys.stderr.write("warning: %s\n" % warning)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
