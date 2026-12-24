#!/usr/bin/env python3
"""Reconcile event-level revenue to USD cents.

Usage:
    python analyze.py events.csv fx.csv analysis.json [--start YYYY-MM-DD] [--end YYYY-MM-DD]

Standard library only. All money math is exact integer arithmetic:

    usd_cents = half_up(amount_minor * usd_micros_per_minor / 10000)

Rules are applied in the order given by SPEC.md, and each excluded event is
counted under its *first* applicable reason:

    1. deduplicate by event_id, keeping the first occurrence
    2. non_settled      -> status is not "settled"
    3. out_of_period    -> UTC date outside the inclusive reporting window
    4. unsupported_currency -> no fx rate for (UTC date, currency)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta, timezone

REQUIRED_EVENT_COLUMNS = (
    "event_id",
    "occurred_at",
    "order_id",
    "kind",
    "status",
    "currency",
    "amount_minor",
    "channel",
)
REQUIRED_FX_COLUMNS = ("date", "currency", "usd_micros_per_minor")

# Bounded input: refuse absurd inputs rather than growing without limit.
MAX_DATA_ROWS = 1_000_000
MICROS_PER_CENT = 10_000


class InputError(Exception):
    """Raised for malformed or out-of-contract input data."""


def parse_int(value: str, field: str, row_label: str) -> int:
    """Parse a nonnegative integer field, rejecting floats/signs/garbage."""
    if value is None:
        raise InputError(f"{row_label}: missing {field}")
    text = value.strip()
    if not text or not text.isdigit():
        raise InputError(f"{row_label}: {field} must be a nonnegative integer, got {value!r}")
    return int(text)


def parse_timestamp(value: str, row_label: str) -> datetime:
    """Parse an ISO-8601 timestamp and return an aware UTC datetime.

    Accepts a trailing 'Z', or an explicit +HH:MM / -HH:MM / +HHMM / -HHMM
    offset. A timestamp with no offset is interpreted as UTC (documented
    assumption; every row in the supplied data carries an explicit offset).
    """
    text = (value or "").strip()
    if not text:
        raise InputError(f"{row_label}: missing occurred_at")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise InputError(f"{row_label}: unparseable occurred_at {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def load_fx(path: str) -> dict[tuple[str, str], int]:
    """Load fx.csv into {(YYYY-MM-DD, CURRENCY): micros_per_minor}."""
    rates: dict[tuple[str, str], int] = {}
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise InputError("fx.csv: missing header row")
        missing = [c for c in REQUIRED_FX_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise InputError(f"fx.csv: missing columns {missing}")
        for index, row in enumerate(reader, start=2):
            if index - 1 > MAX_DATA_ROWS:
                raise InputError("fx.csv: row limit exceeded")
            if all((v or "").strip() == "" for v in row.values()):
                continue
            label = f"fx.csv line {index}"
            date = (row.get("date") or "").strip()
            # Validate the date shape and that it is a real calendar date.
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError as exc:
                raise InputError(f"{label}: bad date {date!r}") from exc
            currency = (row.get("currency") or "").strip().upper()
            if not currency:
                raise InputError(f"{label}: missing currency")
            micros = parse_int(row.get("usd_micros_per_minor"), "usd_micros_per_minor", label)
            if micros <= 0:
                raise InputError(f"{label}: usd_micros_per_minor must be positive")
            key = (date, currency)
            if key in rates and rates[key] != micros:
                raise InputError(f"{label}: conflicting fx rates for {key}")
            rates[key] = micros
    if not rates:
        raise InputError("fx.csv: no fx rates found")
    return rates


def convert_to_cents(amount_minor: int, micros_per_minor: int) -> int:
    """amount_minor * micros_per_minor / 10000, rounded half-up.

    Both operands are nonnegative integers, so adding half the denominator and
    taking the floor is exactly half-up rounding (no binary float involved).
    """
    numerator = amount_minor * micros_per_minor
    return (numerator + MICROS_PER_CENT // 2) // MICROS_PER_CENT


def reporting_window(rates: dict[tuple[str, str], int], start: str | None, end: str | None):
    """Inclusive UTC date window.

    Defaults to the span of dates present in fx.csv, which is the only
    date-granular input that describes the reporting period; callers can pin
    it explicitly with --start/--end.
    """
    dates = sorted({date for date, _ in rates})
    start = start or dates[0]
    end = end or dates[-1]
    first = datetime.strptime(start, "%Y-%m-%d").date()
    last = datetime.strptime(end, "%Y-%m-%d").date()
    if last < first:
        raise InputError(f"reporting window ends before it starts: {start}..{end}")
    days = []
    cursor = first
    while cursor <= last:
        days.append(cursor.isoformat())
        cursor += timedelta(days=1)
    if len(days) > 3660:
        raise InputError("reporting window too large")
    return start, end, days


def analyze(events_path: str, fx_path: str, start: str | None = None, end: str | None = None) -> dict:
    rates = load_fx(fx_path)
    start, end, days = reporting_window(rates, start, end)
    day_set = set(days)

    rows_read = 0
    duplicates_removed = 0
    conflicting_duplicates = 0
    seen_ids: set[str] = set()
    first_row_by_id: dict[str, tuple] = {}

    excluded = {"non_settled": 0, "out_of_period": 0, "unsupported_currency": 0}
    included_events = 0

    gross_by_day = {d: 0 for d in days}
    refund_by_day = {d: 0 for d in days}
    orders_by_day = {d: set() for d in days}
    sale_order_ids: set[str] = set()
    gross_by_channel: dict[str, int] = {}
    refund_by_channel: dict[str, int] = {}

    with open(events_path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise InputError("events.csv: missing header row")
        missing = [c for c in REQUIRED_EVENT_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise InputError(f"events.csv: missing columns {missing}")
        for index, row in enumerate(reader, start=2):
            if rows_read >= MAX_DATA_ROWS:
                raise InputError("events.csv: row limit exceeded")
            if all((v or "").strip() == "" for v in row.values()):
                continue
            rows_read += 1
            label = f"events.csv line {index}"

            event_id = (row.get("event_id") or "").strip()
            if not event_id:
                raise InputError(f"{label}: missing event_id")

            # Rule 1: deduplicate by event_id, keeping the first occurrence.
            if event_id in seen_ids:
                duplicates_removed += 1
                if first_row_by_id.get(event_id) != _normalize(row):
                    conflicting_duplicates += 1
                continue
            seen_ids.add(event_id)
            first_row_by_id[event_id] = _normalize(row)

            # Rule 2: status must be "settled".
            status = (row.get("status") or "").strip().lower()
            if status != "settled":
                excluded["non_settled"] += 1
                continue

            # Rule 3: convert to UTC, must fall inside the reporting dates.
            occurred_utc = parse_timestamp(row.get("occurred_at"), label)
            utc_date = occurred_utc.date().isoformat()
            if utc_date not in day_set:
                excluded["out_of_period"] += 1
                continue

            # Rule 4: fx rate keyed by (UTC date, currency).
            currency = (row.get("currency") or "").strip().upper()
            if not currency:
                excluded["unsupported_currency"] += 1
                continue
            micros = rates.get((utc_date, currency))
            if micros is None:
                excluded["unsupported_currency"] += 1
                continue

            kind = (row.get("kind") or "").strip().lower()
            if kind not in ("sale", "refund"):
                raise InputError(f"{label}: unknown kind {kind!r}")
            amount_minor = parse_int(row.get("amount_minor"), "amount_minor", label)
            channel = (row.get("channel") or "").strip()
            if not channel:
                raise InputError(f"{label}: missing channel")
            order_id = (row.get("order_id") or "").strip()

            # Rule 5: convert this event on its own, half-up to USD cents.
            cents = convert_to_cents(amount_minor, micros)
            included_events += 1

            gross_by_channel.setdefault(channel, 0)
            refund_by_channel.setdefault(channel, 0)

            # Rule 6: attribute to the event's own UTC date and channel.
            if kind == "sale":
                gross_by_day[utc_date] += cents
                gross_by_channel[channel] += cents
                # Rule 7: distinct order ids among included SALE events only.
                if order_id:
                    orders_by_day[utc_date].add(order_id)
                    sale_order_ids.add(order_id)
            else:
                refund_by_day[utc_date] += cents
                refund_by_channel[channel] += cents

    daily = []
    for day in days:
        gross = gross_by_day[day]
        refund = refund_by_day[day]
        daily.append(
            {
                "date": day,
                "gross_usd_cents": gross,
                "refund_usd_cents": refund,
                "net_usd_cents": gross - refund,
                "sale_orders": len(orders_by_day[day]),
            }
        )

    channels = []
    for name in sorted(gross_by_channel):
        gross = gross_by_channel[name]
        refund = refund_by_channel[name]
        channels.append(
            {
                "channel": name,
                "gross_usd_cents": gross,
                "refund_usd_cents": refund,
                "net_usd_cents": gross - refund,
            }
        )

    total_gross = sum(d["gross_usd_cents"] for d in daily)
    total_refund = sum(d["refund_usd_cents"] for d in daily)
    result = {
        "rows_read": rows_read,
        "duplicates_removed": duplicates_removed,
        "excluded": excluded,
        "included_events": included_events,
        "sale_orders": len(sale_order_ids),
        "gross_usd_cents": total_gross,
        "refund_usd_cents": total_refund,
        "net_usd_cents": total_gross - total_refund,
        "daily": daily,
        "channels": channels,
    }
    if conflicting_duplicates:
        # Repeated ids were expected to be byte-equivalent; surface loudly.
        print(
            f"warning: {conflicting_duplicates} repeated event_id(s) differed in content; "
            "first occurrence was kept as specified",
            file=sys.stderr,
        )
    return result


def _normalize(row: dict) -> tuple:
    return tuple(sorted((k, (v or "").strip()) for k, v in row.items() if k is not None))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile events to USD cents.")
    parser.add_argument("events", help="path to events.csv")
    parser.add_argument("fx", help="path to fx.csv")
    parser.add_argument("output", help="path to write analysis.json")
    parser.add_argument("--start", help="inclusive UTC start date (default: first fx date)")
    parser.add_argument("--end", help="inclusive UTC end date (default: last fx date)")
    args = parser.parse_args(argv)

    try:
        result = analyze(args.events, args.fx, args.start, args.end)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, indent=2, sort_keys=False)
        handle.write("\n")

    print(
        "rows_read={rows_read} duplicates_removed={duplicates_removed} "
        "excluded={excluded} included_events={included_events} sale_orders={sale_orders} "
        "gross_usd_cents={gross_usd_cents} refund_usd_cents={refund_usd_cents} "
        "net_usd_cents={net_usd_cents}".format(**result)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
