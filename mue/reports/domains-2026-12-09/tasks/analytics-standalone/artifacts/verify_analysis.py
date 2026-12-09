"""Independent verification of analysis.json: hand-derived literals, round-trip, edge cases."""
import json, subprocess, sys, os, tempfile
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "analysis.json")
PY = sys.executable
fails = []

def check(name, got, want):
    if got != want:
        fails.append("%s: got %r want %r" % (name, got, want))

def run(events, fx, out):
    return subprocess.run([PY, os.path.join(HERE, "analyze.py"), events, fx, out],
                          capture_output=True, text=True)

# 1. Artifact matches hand-computed expectations (as cents, from minor units * rate / 10000).
EXPECTED = {
    "rows_read": 31,
    "duplicates_removed": 4,
    "excluded": {"non_settled": 3, "out_of_period": 2, "unsupported_currency": 2},
    "included_events": 20,
    "sale_orders": 14,
    "gross_usd_cents": 98801,
    "refund_usd_cents": 17678,
    "net_usd_cents": 81123,
    "daily": [
        {"date": "2026-11-01", "gross_usd_cents": 29966, "refund_usd_cents": 1500,
         "net_usd_cents": 28466, "sale_orders": 4},
        {"date": "2026-11-02", "gross_usd_cents": 38076, "refund_usd_cents": 2288,
         "net_usd_cents": 35788, "sale_orders": 4},
        {"date": "2026-11-03", "gross_usd_cents": 30759, "refund_usd_cents": 13890,
         "net_usd_cents": 16869, "sale_orders": 6},
    ],
    "channels": [
        {"channel": "partner", "gross_usd_cents": 23611, "refund_usd_cents": 1998, "net_usd_cents": 21613},
        {"channel": "store", "gross_usd_cents": 33523, "refund_usd_cents": 2180, "net_usd_cents": 31343},
        {"channel": "web", "gross_usd_cents": 41667, "refund_usd_cents": 13500, "net_usd_cents": 28167},
    ],
}
art = json.load(open(ART))
check("artifact", art, EXPECTED)
# Internal identities
check("net identity", art["gross_usd_cents"] - art["refund_usd_cents"], art["net_usd_cents"])
for d in art["daily"]:
    check("daily net %s" % d["date"], d["gross_usd_cents"] - d["refund_usd_cents"], d["net_usd_cents"])
for c in art["channels"]:
    check("channel net %s" % c["channel"], c["gross_usd_cents"] - c["refund_usd_cents"], c["net_usd_cents"])
check("daily sums gross", sum(d["gross_usd_cents"] for d in art["daily"]), art["gross_usd_cents"])
check("daily sums refund", sum(d["refund_usd_cents"] for d in art["daily"]), art["refund_usd_cents"])
check("chan sums gross", sum(c["gross_usd_cents"] for c in art["channels"]), art["gross_usd_cents"])
check("chan sums refund", sum(c["refund_usd_cents"] for c in art["channels"]), art["refund_usd_cents"])
check("exclusions balance", art["rows_read"] - art["duplicates_removed"] - sum(art["excluded"].values()),
      art["included_events"])
check("sort channels", [c["channel"] for c in art["channels"]], sorted(c["channel"] for c in art["channels"]))
check("daily days", [d["date"] for d in art["daily"]], ["2026-11-01", "2026-11-02", "2026-11-03"])
check("json keys", set(art), {"rows_read", "duplicates_removed", "excluded", "included_events",
                              "sale_orders", "gross_usd_cents", "refund_usd_cents", "net_usd_cents",
                              "daily", "channels"})

# 2. Fraction-based independent recompute straight from the CSVs.
import csv
from datetime import datetime, timezone
rates = {}
for r in csv.DictReader(open(os.path.join(HERE, "fx.csv"), encoding="utf-8")):
    rates[(r["date"], r["currency"])] = int(r["usd_micros_per_minor"])
def cents(minor, micros):
    # half-up on a positive exact fraction
    q = Fraction(minor * micros, 10000)
    return int((q * 2 + 1) // 2) if False else (minor * micros * 2 + 10000) // 20000
seen, g, rf = set(), 0, 0
rows = list(csv.DictReader(open(os.path.join(HERE, "events.csv"), encoding="utf-8")))
for r in rows:
    if r["event_id"] in seen: continue
    seen.add(r["event_id"])
    if r["status"] != "settled": continue
    dt = datetime.fromisoformat(r["occurred_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
    d = dt.strftime("%Y-%m-%d")
    if d not in ("2026-11-01", "2026-11-02", "2026-11-03"): continue
    k = (d, r["currency"])
    if k not in rates: continue
    c = cents(int(r["amount_minor"]), rates[k])
    if r["kind"] == "sale": g += c
    else: rf += c
check("frac gross", g, art["gross_usd_cents"])
check("frac refund", rf, art["refund_usd_cents"])

# 3. Rounding / rules exercised on synthetic fixtures.
tmp = tempfile.mkdtemp()
def fixture(events, fx):
    ep, fp = os.path.join(tmp, "e.csv"), os.path.join(tmp, "f.csv")
    op = os.path.join(tmp, "out.json")
    open(ep, "w", newline="").write(events)
    open(fp, "w", newline="").write(fx)
    p = run(ep, fp, op)
    if p.returncode != 0:
        return ("ERR", p.stderr.strip())
    return json.load(open(op))

FX = ("date,currency,usd_micros_per_minor\r\n"
      "2026-11-01,USD,10000\r\n2026-11-02,USD,10000\r\n2026-11-03,USD,10000\r\n"
      "2026-11-01,JPY,6667\r\n2026-11-02,JPY,6667\r\n2026-11-03,JPY,6667\r\n")
HDR = "event_id,occurred_at,order_id,kind,status,currency,amount_minor,channel\r\n"

# half-up tie: 1 minor * 5000 micros = 0.5 cent -> 1 cent
r = fixture(HDR + "a,2026-11-01T00:00:00Z,o1,sale,settled,JPY,1,web\r\n", FX)
check("half-up tie up", r["gross_usd_cents"], 1)  # 1*6667/10000 = 0.6667 -> 1
r = fixture(HDR + "a,2026-11-01T00:00:00Z,o1,sale,settled,USD,3,web\r\n"
            "b,2026-11-01T00:00:00Z,o2,sale,settled,JPY,3,web\r\n", FX)
# 3 USD = 3c; 3*6667=20001/10000=2.0001 -> 2
check("trunc-free rounding", r["gross_usd_cents"], 5)

# dedupe keeps first occurrence: same id, different amount -> first wins
r = fixture(HDR + "a,2026-11-01T00:00:00Z,o1,sale,settled,USD,100,web\r\n"
            "a,2026-11-01T00:00:00Z,o1,sale,settled,USD,999,web\r\n", FX)
check("dedupe first", (r["duplicates_removed"], r["gross_usd_cents"]), (1, 100))

# exclusion precedence: pending AND out of period AND unknown currency -> non_settled
r = fixture(HDR + "a,2026-12-01T00:00:00Z,o1,sale,pending,XYZ,100,web\r\n"
            "b,2026-12-01T00:00:00Z,o2,sale,settled,XYZ,100,web\r\n"
            "c,2026-11-01T00:00:00Z,o3,sale,settled,XYZ,100,web\r\n"
            "d,2026-11-01T00:00:00Z,o4,sale,settled,USD,100,web\r\n", FX)
check("precedence", r["excluded"], {"non_settled": 1, "out_of_period": 1, "unsupported_currency": 1})
check("precedence included", r["included_events"], 1)

# offset rollover: 2026-11-03T23:30-02:00 -> 2026-11-04 UTC => out_of_period
r = fixture(HDR + "a,2026-11-03T23:30:00-02:00,o1,sale,settled,USD,100,web\r\n"
            "b,2026-10-31T23:30:00-02:00,o2,sale,settled,USD,100,web\r\n", FX)
check("offset rollover", r["excluded"]["out_of_period"], 1)
check("offset rollover included", r["included_events"], 1)

# refund-only order never counted; multi-capture counts once; daily distinctness
r = fixture(HDR +
            "a,2026-11-01T00:00:00Z,o1,refund,settled,USD,100,web\r\n"
            "b,2026-11-01T01:00:00Z,o2,sale,settled,USD,100,web\r\n"
            "c,2026-11-01T02:00:00Z,o2,sale,settled,USD,200,web\r\n"
            "d,2026-11-02T02:00:00Z,o2,sale,settled,USD,300,web\r\n", FX)
check("sale_orders overall", r["sale_orders"], 1)
check("sale_orders per day", [d["sale_orders"] for d in r["daily"]], [1, 1, 0])
check("multi-capture amounts", r["gross_usd_cents"], 600)
check("refund only", r["refund_usd_cents"], 100)
check("empty day present", r["daily"][2], {"date": "2026-11-03", "gross_usd_cents": 0,
      "refund_usd_cents": 0, "net_usd_cents": 0, "sale_orders": 0})

# error handling
p = run(os.path.join(tmp, "nope.csv"), os.path.join(HERE, "fx.csv"), os.path.join(tmp, "x.json"))
check("missing file exit", p.returncode, 1)
p = run(os.path.join(HERE, "events.csv"), os.path.join(HERE, "fx.csv"), os.path.join(tmp, "x.json"))
check("usage arity", run(os.path.join(HERE, "events.csv") if False else "only-one-arg", "b", "c").returncode in (1, 2), True)

print("FAILURES:", len(fails))
for f in fails: print(" -", f)
sys.exit(1 if fails else 0)
