#!/usr/bin/env python3
"""Reconcile settled revenue events into USD cents for a fixed UTC reporting window.

Usage:
    python analyze.py events.csv fx.csv analysis.json

Standard library only. All money math is exact integer arithmetic:
each event converts as

    cents = amount_minor * usd_micros_per_minor / 10000

rounded half-up (ties away from zero), applied per event. amount_minor is a
nonnegative integer, so the numerator is nonnegative and integer floor division
of (numerator + 5000) by 10000 implements half-up exactly.

Rule order (first applicable exclusion reason wins):
    1. dedupe by event_id, keeping the first occurrence
    2. status != settled            -> non_settled
    3. UTC date outside the window  -> out_of_period
    4. missing fx rate for (UTC date, currency) -> unsupported_currency
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timezone

REPORT_START = "2026-11-01"
REPORT_END = "2026-11-03"
REPORT_DATES = ("2026-11-01", "2026-11-02", "2026-11-03")

MICROS_PER_CENT = 10000


def parse_utc(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp with offset or Z and normalize to UTC."""
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        # A naive timestamp carries no offset; the spec supplies only offset-bearing
        # values, so treat a naive value as UTC rather than guessing a zone.
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def to_cents(amount_minor: int, usd_micros_per_minor: int) -> int:
    """Convert a minor-unit amount to USD cents with half-up rounding."""
    if amount_minor < 0 or usd_micros_per_minor < 0:
        raise ValueError("negative money inputs are not supported")
    return (amount_minor * usd_micros_per_minor + MICROS_PER_CENT // 2) // MICROS_PER_CENT


def load_fx(path: str) -> dict[tuple[str, str], int]:
    rates: dict[tuple[str, str], int] = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["date"].strip(), row["currency"].strip())
            rates[key] = int(row["usd_micros_per_minor"])
    return rates


def analyze(events_path: str, fx_path: str) -> dict:
    rates = load_fx(fx_path)

    rows_read = 0
    duplicates_removed = 0
    excluded = {"non_settled": 0, "out_of_period": 0, "unsupported_currency": 0}
    seen_ids: set[str] = set()
    included_events = 0

    daily = {
        d: {"date": d, "gross_usd_cents": 0, "refund_usd_cents": 0, "sale_orders": set()}
        for d in REPORT_DATES
    }
    channels: dict[str, dict[str, int]] = {}

    with open(events_path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows_read += 1
            event_id = row["event_id"].strip()

            # Rule 1: deduplicate by event_id, keep first occurrence.
            if event_id in seen_ids:
                duplicates_removed += 1
                continue
            seen_ids.add(event_id)

            # Rule 2: status must be settled.
            if row["status"].strip() != "settled":
                excluded["non_settled"] += 1
                continue

            # Rule 3: timestamp must fall inside the inclusive UTC window.
            utc_day = parse_utc(row["occurred_at"]).date().isoformat()
            if utc_day < REPORT_START or utc_day > REPORT_END:
                excluded["out_of_period"] += 1
                continue

            # Rule 4: fx rate must exist for (UTC date, currency).
            currency = row["currency"].strip()
            rate = rates.get((utc_day, currency))
            if rate is None:
                excluded["unsupported_currency"] += 1
                continue

            # Rules 5-6: convert and attribute to the event's own UTC date/channel.
            cents = to_cents(int(row["amount_minor"]), rate)
            kind = row["kind"].strip()
            channel = row["channel"].strip()
            included_events += 1

            bucket = daily[utc_day]
            chan = channels.setdefault(
                channel, {"gross_usd_cents": 0, "refund_usd_cents": 0}
            )
            if kind == "sale":
                bucket["gross_usd_cents"] += cents
                chan["gross_usd_cents"] += cents
                bucket["sale_orders"].add(row["order_id"].strip())
            elif kind == "refund":
                bucket["refund_usd_cents"] += cents
                chan["refund_usd_cents"] += cents
            else:
                raise ValueError(f"unknown event kind {kind!r} for {event_id}")

    # Rule 7: distinct order IDs among included sale events.
    sale_orders: set[str] = set()
    daily_rows = []
    for d in REPORT_DATES:
        bucket = daily[d]
        sale_orders |= bucket["sale_orders"]
        daily_rows.append(
            {
                "date": d,
                "gross_usd_cents": bucket["gross_usd_cents"],
                "refund_usd_cents": bucket["refund_usd_cents"],
                "net_usd_cents": bucket["gross_usd_cents"] - bucket["refund_usd_cents"],
                "sale_orders": len(bucket["sale_orders"]),
            }
        )

    gross = sum(d["gross_usd_cents"] for d in daily_rows)
    refund = sum(d["refund_usd_cents"] for d in daily_rows)

    channel_rows = [
        {
            "channel": name,
            "gross_usd_cents": channels[name]["gross_usd_cents"],
            "refund_usd_cents": channels[name]["refund_usd_cents"],
            "net_usd_cents": channels[name]["gross_usd_cents"]
            - channels[name]["refund_usd_cents"],
        }
        for name in sorted(channels)
    ]

    return {
        "rows_read": rows_read,
        "duplicates_removed": duplicates_removed,
        "excluded": excluded,
        "included_events": included_events,
        "sale_orders": len(sale_orders),
        "gross_usd_cents": gross,
        "refund_usd_cents": refund,
        "net_usd_cents": gross - refund,
        "daily": daily_rows,
        "channels": channel_rows,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: python analyze.py events.csv fx.csv analysis.json", file=sys.stderr)
        return 2
    result = analyze(argv[1], argv[2])
    with open(argv[3], "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
