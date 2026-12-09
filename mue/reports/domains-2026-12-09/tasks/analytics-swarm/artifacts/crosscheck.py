"""Independent cross-check of analysis.json using a different code path.

Recomputes from scratch with separate parsing (manual offset handling, Fraction
arithmetic for the half-up rounding) so a shared bug in analyze.py is less
likely to hide. Also exercises the spec's full half-up boundary at .5 cents.
"""

import csv
import json
from datetime import datetime, timedelta, timezone
from fractions import Fraction

NEG = Fraction(1, 2)


def to_utc(ts):
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        raise ValueError("naive")
    return dt.astimezone(timezone.utc)


def half_up_cents(amount_minor, micros):
    exact = Fraction(amount_minor * micros, 10000)
    # half-up (amounts are nonnegative): floor(x + 1/2)
    return int((exact + NEG).__floor__()) if False else (int(exact) if exact.denominator == 1
              else int(exact + Fraction(1, 2)))


def main():
    rates = {}
    with open("fx.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rates[(r["date"], r["currency"])] = int(r["usd_micros_per_minor"])

    rows = list(csv.DictReader(open("events.csv", newline="", encoding="utf-8")))
    seen, dup = set(), 0
    exc = {"non_settled": 0, "out_of_period": 0, "unsupported_currency": 0}
    inc = 0
    gross = refund = 0
    orders_all = set()
    by_day = {}
    days = ["2026-11-01", "2026-11-02", "2026-11-03"]
    for d in days:
        by_day[d] = {"gross": 0, "refund": 0, "orders": set()}
    chans = {}
    for r in rows:
        eid = r["event_id"]
        if eid in seen:
            dup += 1
            continue
        seen.add(eid)
        if r["status"] != "settled":
            exc["non_settled"] += 1
            continue
        day = to_utc(r["occurred_at"]).date().isoformat()
        if day not in by_day:
            exc["out_of_period"] += 1
            continue
        key = (day, r["currency"])
        if key not in rates:
            exc["unsupported_currency"] += 1
            continue
        inc += 1
        c = half_up_cents(int(r["amount_minor"]), rates[key])
        b = by_day[day]
        ch = chans.setdefault(r["channel"], {"gross": 0, "refund": 0})
        if r["kind"] == "sale":
            gross += c; b["gross"] += c; ch["gross"] += c
            orders_all.add(r["order_id"]); b["orders"].add(r["order_id"])
        elif r["kind"] == "refund":
            refund += c; b["refund"] += c; ch["refund"] += c
        else:
            raise SystemExit("unknown kind " + r["kind"])

    report = {
        "rows_read": len(rows),
        "duplicates_removed": dup,
        "excluded": exc,
        "included_events": inc,
        "sale_orders": len(orders_all),
        "gross_usd_cents": gross,
        "refund_usd_cents": refund,
        "net_usd_cents": gross - refund,
        "daily": [
            {"date": d, "gross_usd_cents": by_day[d]["gross"],
             "refund_usd_cents": by_day[d]["refund"],
             "net_usd_cents": by_day[d]["gross"] - by_day[d]["refund"],
             "sale_orders": len(by_day[d]["orders"])}
            for d in days
        ],
        "channels": [
            {"channel": k, "gross_usd_cents": v["gross"], "refund_usd_cents": v["refund"],
             "net_usd_cents": v["gross"] - v["refund"]}
            for k, v in sorted(chans.items())
        ],
    }
    delivered = json.load(open("analysis.json", encoding="utf-8"))
    print("independent == delivered:", report == delivered)
    if report != delivered:
        for k in report:
            if report[k] != delivered.get(k):
                print("  MISMATCH", k, report[k], delivered.get(k))

    # Half-up boundary behaviour of the delivered conversion formula.
    import analyze
    cases = [
        (1, 5000, 1),      # exactly 0.5 cent -> up to 1
        (1, 4999, 0),      # just below half -> 0
        (1, 10000, 1),
        (1, 15000, 2),     # 1.5 -> 2
        (0, 12600, 0),
        (3, 15000, 5),     # 4.5 -> 5
        (3333, 11000, 3666),  # 3666.3 -> 3666
    ]
    ok = True
    for amt, rate, want in cases:
        got = analyze.convert_to_usd_cents(amt, rate)
        alt = half_up_cents(amt, rate)
        flag = "ok" if got == want == alt else "FAIL"
        if flag == "FAIL":
            ok = False
        print(f"  convert({amt},{rate}) = {got} (Fraction {alt}) want {want} {flag}")
    print("rounding checks:", "PASS" if ok else "FAIL")

    # Row e19 (EUR 1 minor) and e26 (EUR 99) rounding in situ.
    print("e19 ->", analyze.convert_to_usd_cents(1, 10800),
          "e26 ->", analyze.convert_to_usd_cents(99, 10900),
          "e24 ->", analyze.convert_to_usd_cents(125, 12600),
          "e06 ->", analyze.convert_to_usd_cents(3333, 11000),
          "e07 ->", analyze.convert_to_usd_cents(4101, 12500),
          "e09 ->", analyze.convert_to_usd_cents(9001, 10900))


main()
