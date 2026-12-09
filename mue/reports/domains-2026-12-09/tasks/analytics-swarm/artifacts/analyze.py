#!/usr/bin/env python3
"""Revenue reconciliation for inclusive UTC reporting dates.

Usage:
    python analyze.py events.csv fx.csv analysis.json

Standard library only. All money arithmetic is exact integer arithmetic; the
only rounding is the specification's per-event half-up conversion to USD cents.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

# Inclusive UTC reporting window.
PERIOD_START = date(2026, 11, 1)
PERIOD_END = date(2026, 11, 3)

# usd_micros_per_minor holds micro-USD per source minor unit. Dividing by
# 10000 moves micro-USD -> cents (1e4 micro-USD per cent), exactly as specified.
MICROS_PER_CENT = 10_000

EVENT_COLUMNS = (
    "event_id",
    "occurred_at",
    "order_id",
    "kind",
    "status",
    "currency",
    "amount_minor",
    "channel",
)
FX_COLUMNS = ("date", "currency", "usd_micros_per_minor")

KINDS = ("sale", "refund")


class InputError(Exception):
    """Raised for structurally invalid input files."""


def _read_rows(path: Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    """Read a CSV, validating that the header carries the required columns."""
    if not path.is_file():
        raise InputError(f"missing input file: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames
        if header is None:
            raise InputError(f"{path}: empty file, no header row")
        missing = [name for name in required if name not in header]
        if missing:
            raise InputError(f"{path}: missing column(s): {', '.join(missing)}")
        rows = []
        for row in reader:
            # Ignore fully blank trailing lines; keep every real record.
            if not any((value or "").strip() for value in row.values() if isinstance(value, str)):
                continue
            if None in row:
                raise InputError(f"{path}: ragged row with extra fields: {row[None]!r}")
            rows.append({key: (row.get(key) or "").strip() for key in required})
        return rows


def parse_amount_minor(raw: str, where: str) -> int:
    """Parse a nonnegative integer amount in the currency's minor unit."""
    text = raw.strip()
    if not text:
        raise InputError(f"{where}: empty amount_minor")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - defensive
        raise InputError(f"{where}: invalid amount_minor {raw!r}") from exc
    if not value.is_finite() or value != value.to_integral_value():
        raise InputError(f"{where}: amount_minor must be an integer, got {raw!r}")
    amount = int(value)
    if amount < 0:
        raise InputError(f"{where}: amount_minor must be nonnegative, got {raw!r}")
    return amount


def parse_micros(raw: str, where: str) -> int:
    """Parse a positive integer micro-USD-per-minor-unit rate."""
    text = raw.strip()
    if not text:
        raise InputError(f"{where}: empty usd_micros_per_minor")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - defensive
        raise InputError(f"{where}: invalid usd_micros_per_minor {raw!r}") from exc
    if not value.is_finite() or value != value.to_integral_value():
        raise InputError(f"{where}: usd_micros_per_minor must be an integer, got {raw!r}")
    micros = int(value)
    if micros <= 0:
        raise InputError(f"{where}: usd_micros_per_minor must be positive, got {raw!r}")
    return micros


def parse_timestamp(raw: str, where: str) -> datetime:
    """Parse an ISO-8601 timestamp and normalise it to UTC."""
    text = raw.strip()
    if not text:
        raise InputError(f"{where}: empty occurred_at")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise InputError(f"{where}: invalid occurred_at {raw!r}") from exc
    if moment.tzinfo is None:
        # The specification never says naive timestamps mean UTC, so refuse
        # rather than guess and silently shift a day boundary.
        raise InputError(f"{where}: occurred_at {raw!r} has no UTC offset")
    return moment.astimezone(timezone.utc)


def load_fx(path: Path) -> dict[tuple[date, str], int]:
    """Map (UTC date, currency) -> micro-USD per minor unit."""
    rates: dict[tuple[date, str], int] = {}
    for index, row in enumerate(_read_rows(path, FX_COLUMNS), start=2):
        where = f"{path}:line {index}"
        day_text = row["date"]
        try:
            day = date.fromisoformat(day_text)
        except ValueError as exc:
            raise InputError(f"{where}: invalid date {day_text!r}") from exc
        currency = row["currency"].upper()
        if not currency:
            raise InputError(f"{where}: empty currency")
        key = (day, currency)
        if key in rates:
            raise InputError(f"{where}: duplicate FX rate for {day} {currency}")
        rates[key] = parse_micros(row["usd_micros_per_minor"], where)
    return rates


def convert_to_usd_cents(amount_minor: int, usd_micros_per_minor: int) -> int:
    """Exact half-up conversion: amount_minor * usd_micros_per_minor / 10000.

    Both operands are nonnegative integers, so half-up rounding on a positive
    quotient is (2 * numerator + denominator) // (2 * denominator).
    """
    numerator = amount_minor * usd_micros_per_minor
    denominator = MICROS_PER_CENT
    return (2 * numerator + denominator) // (2 * denominator)


def analyze(events_path: Path, fx_path: Path) -> tuple[dict, dict]:
    """Return (report, diagnostics) for the supplied input files."""
    fx = load_fx(fx_path)
    raw_rows = _read_rows(events_path, EVENT_COLUMNS)
    rows_read = len(raw_rows)

    seen_ids: set[str] = set()
    duplicates_removed = 0
    excluded = {"non_settled": 0, "out_of_period": 0, "unsupported_currency": 0}
    included_events = 0

    daily: dict[date, dict[str, int]] = {
        PERIOD_START.replace(day=day): {"gross": 0, "refund": 0, "sale_orders": 0}
        for day in range(PERIOD_START.day, PERIOD_END.day + 1)
    }
    channels: dict[str, dict[str, int]] = {}
    sale_orders_all: set[str] = set()
    sale_orders_by_day: dict[date, set[str]] = {day: set() for day in daily}
    gross_total = 0
    refund_total = 0

    # Reconciliation trail for operators; not part of the required report.
    trail = {
        "duplicates": [],
        "non_settled": [],
        "out_of_period": [],
        "unsupported_currency": [],
    }

    for index, row in enumerate(raw_rows, start=2):
        where = f"{events_path}:line {index}"
        event_id = row["event_id"]
        if not event_id:
            raise InputError(f"{where}: empty event_id")

        # Rule 1: deduplicate by event_id, keeping the first occurrence. Orders
        # are 1-based over all rows read; an index map lets us report the
        # duplicate file rows without re-reading the file.
        if event_id in seen_ids:
            duplicates_removed += 1
            trail["duplicates"].append({"event_id": event_id, "line": index})
            continue
        seen_ids.add(event_id)

        # Rule 2: status must be exactly `settled`. This is checked before the
        # period test, so a non-settled out-of-period row counts here.
        status = row["status"].lower()
        if status != "settled":
            excluded["non_settled"] += 1
            trail["non_settled"].append(
                {"event_id": event_id, "line": index, "status": status}
            )
            continue

        # Rule 3: normalise to UTC, then bound to the inclusive reporting dates.
        occurred = parse_timestamp(row["occurred_at"], where)
        utc_day = occurred.date()
        if not (PERIOD_START <= utc_day <= PERIOD_END):
            excluded["out_of_period"] += 1
            trail["out_of_period"].append(
                {
                    "event_id": event_id,
                    "line": index,
                    "occurred_at": row["occurred_at"],
                    "utc_date": utc_day.isoformat(),
                }
            )
            continue

        # Rule 4: the rate must exist for this UTC date and currency.
        currency = row["currency"].upper()
        rate = fx.get((utc_day, currency))
        if rate is None:
            excluded["unsupported_currency"] += 1
            trail["unsupported_currency"].append(
                {"event_id": event_id, "line": index, "utc_date": utc_day.isoformat(),
                 "currency": currency}
            )
            continue

        kind = row["kind"].lower()
        if kind not in KINDS:
            raise InputError(f"{where}: unknown kind {row['kind']!r}")

        amount_minor = parse_amount_minor(row["amount_minor"], where)
        cents = convert_to_usd_cents(amount_minor, rate)

        included_events += 1
        bucket = daily[utc_day]
        channel = row["channel"]
        if not channel:
            raise InputError(f"{where}: empty channel")
        channel_bucket = channels.setdefault(channel, {"gross": 0, "refund": 0})

        if kind == "sale":
            bucket["gross"] += cents
            channel_bucket["gross"] += cents
            gross_total += cents
            order_id = row["order_id"]
            if not order_id:
                raise InputError(f"{where}: empty order_id on a sale")
            # Rule 7: distinct order IDs among included sale events; several
            # captures for one order stay separate amounts but one order.
            sale_orders_all.add(order_id)
            sale_orders_by_day[utc_day].add(order_id)
        else:
            bucket["refund"] += cents
            channel_bucket["refund"] += cents
            refund_total += cents

    for day, orders in sale_orders_by_day.items():
        daily[day]["sale_orders"] = len(orders)

    report = {
        "rows_read": rows_read,
        "duplicates_removed": duplicates_removed,
        "excluded": excluded,
        "included_events": included_events,
        "sale_orders": len(sale_orders_all),
        "gross_usd_cents": gross_total,
        "refund_usd_cents": refund_total,
        "net_usd_cents": gross_total - refund_total,
        "daily": [
            {
                "date": day.isoformat(),
                "gross_usd_cents": daily[day]["gross"],
                "refund_usd_cents": daily[day]["refund"],
                "net_usd_cents": daily[day]["gross"] - daily[day]["refund"],
                "sale_orders": daily[day]["sale_orders"],
            }
            for day in sorted(daily)
        ],
        "channels": [
            {
                "channel": name,
                "gross_usd_cents": channels[name]["gross"],
                "refund_usd_cents": channels[name]["refund"],
                "net_usd_cents": channels[name]["gross"] - channels[name]["refund"],
            }
            for name in sorted(channels)
        ],
    }
    diagnostics = {"trail": trail}
    return report, diagnostics


def _check(report: dict) -> None:
    """Internal consistency assertions; cheap and fail loudly on regressions."""
    days = report["daily"]
    channels = report["channels"]
    assert report["net_usd_cents"] == report["gross_usd_cents"] - report["refund_usd_cents"]
    assert sum(d["gross_usd_cents"] for d in days) == report["gross_usd_cents"]
    assert sum(d["refund_usd_cents"] for d in days) == report["refund_usd_cents"]
    assert sum(c["gross_usd_cents"] for c in channels) == report["gross_usd_cents"]
    assert sum(c["refund_usd_cents"] for c in channels) == report["refund_usd_cents"]
    assert [d["date"] for d in days] == sorted(d["date"] for d in days)
    assert len(days) == 3, "all three reporting days must be present"
    assert [c["channel"] for c in channels] == sorted(c["channel"] for c in channels)
    assert report["rows_read"] == (
        report["duplicates_removed"] + sum(report["excluded"].values()) + report["included_events"]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile events.csv against fx.csv into analysis.json."
    )
    parser.add_argument("events", type=Path, help="path to events.csv")
    parser.add_argument("fx", type=Path, help="path to fx.csv")
    parser.add_argument("out", type=Path, help="path to write analysis.json")
    parser.add_argument(
        "--diagnostics", type=Path, default=None,
        help="optional path to write a per-exclusion reconciliation trail (JSON)",
    )
    args = parser.parse_args(argv)

    try:
        report, diagnostics = analyze(args.events, args.fx)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    _check(report)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.diagnostics is not None:
        args.diagnostics.write_text(
            json.dumps(diagnostics, indent=2) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
