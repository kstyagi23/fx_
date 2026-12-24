"""Independent cross-check of analysis.json using Decimal half-up and a different traversal."""
import csv, json
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone

WIN = {"2026-11-01", "2026-11-02", "2026-11-03"}

fx = {}
for r in csv.DictReader(open("fx.csv", newline="", encoding="utf-8")):
    fx[(r["date"], r["currency"])] = Decimal(r["usd_micros_per_minor"])

rows = list(csv.DictReader(open("events.csv", newline="", encoding="utf-8")))
print("rows_read", len(rows))

first = {}
for r in rows:
    first.setdefault(r["event_id"], r)
print("dup_removed", len(rows) - len(first), "unique", len(first))

excl = {"non_settled": [], "out_of_period": [], "unsupported_currency": []}
inc = []
for eid, r in first.items():
    if r["status"] != "settled":
        excl["non_settled"].append(eid); continue
    ts = r["occurred_at"].replace("Z", "+00:00")
    utc = datetime.fromisoformat(ts).astimezone(timezone.utc)
    day = utc.strftime("%Y-%m-%d")
    if day not in WIN:
        excl["out_of_period"].append((eid, utc.isoformat())); continue
    rate = fx.get((day, r["currency"]))
    if rate is None:
        excl["unsupported_currency"].append((eid, day, r["currency"])); continue
    cents = int((Decimal(r["amount_minor"]) * rate / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    inc.append((eid, day, r["kind"], r["channel"], r["order_id"], r["currency"], int(r["amount_minor"]), str(rate), cents))

for k, v in excl.items():
    print(k, len(v), v)
print("included", len(inc))

day_tot = {d: [0, 0, set()] for d in sorted(WIN)}
chan_tot = {}
for eid, day, kind, chan, oid, cur, amt, rate, cents in inc:
    c = chan_tot.setdefault(chan, [0, 0])
    if kind == "sale":
        day_tot[day][0] += cents; c[0] += cents; day_tot[day][2].add(oid)
    else:
        day_tot[day][1] += cents; c[1] += cents
    print(f"  {eid} {day} {kind:6} {chan:8} {cur} {amt:>7} x {rate:>6} -> {cents:>6}")

allorders = set()
for d in sorted(day_tot):
    g, rf, os_ = day_tot[d]
    allorders |= os_
    print("daily", d, g, rf, g - rf, len(os_))
G = sum(v[0] for v in day_tot.values()); R = sum(v[1] for v in day_tot.values())
print("totals", G, R, G - R, "sale_orders", len(allorders))
for ch in sorted(chan_tot):
    g, rf = chan_tot[ch]
    print("chan", ch, g, rf, g - rf)

out = json.load(open("analysis.json", encoding="utf-8"))
exp = {
    "rows_read": len(rows), "duplicates_removed": len(rows) - len(first),
    "excluded": {k: len(v) for k, v in excl.items()}, "included_events": len(inc),
    "sale_orders": len(allorders), "gross_usd_cents": G, "refund_usd_cents": R, "net_usd_cents": G - R,
}
ok = all(out[k] == v for k, v in exp.items())
for d in sorted(day_tot):
    g, rf, os_ = day_tot[d]
    row = next(x for x in out["daily"] if x["date"] == d)
    ok &= row == {"date": d, "gross_usd_cents": g, "refund_usd_cents": rf, "net_usd_cents": g - rf, "sale_orders": len(os_)}
ok &= [r["date"] for r in out["daily"]] == sorted(WIN)
chans = [{"channel": c, "gross_usd_cents": chan_tot[c][0], "refund_usd_cents": chan_tot[c][1],
          "net_usd_cents": chan_tot[c][0] - chan_tot[c][1]} for c in sorted(chan_tot)]
ok &= out["channels"] == chans
ok &= sum(x["gross_usd_cents"] for x in out["daily"]) == out["gross_usd_cents"]
ok &= sum(x["refund_usd_cents"] for x in out["daily"]) == out["refund_usd_cents"]
ok &= sum(x["net_usd_cents"] for x in out["daily"]) == out["net_usd_cents"]
print("CROSSCHECK_MATCH", ok)
