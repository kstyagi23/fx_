"""Edge-case behaviour checks for analyze.py (malformed/awkward inputs)."""

import io
import json
import subprocess
import sys
from pathlib import Path

import analyze

tmp = Path("_edge")
tmp.mkdir(exist_ok=True)
EV = "event_id,occurred_at,order_id,kind,status,currency,amount_minor,channel\n"
FX = "date,currency,usd_micros_per_minor\n2026-11-01,USD,10000\n"
results = []


def run(name, events_text, fx_text, expect_ok):
    (tmp / "e.csv").write_text(events_text, encoding="utf-8")
    (tmp / "f.csv").write_text(fx_text, encoding="utf-8")
    out = tmp / "o.json"
    if out.exists():
        out.unlink()
    p = subprocess.run(
        [sys.executable, "analyze.py", str(tmp / "e.csv"), str(tmp / "f.csv"), str(out)],
        capture_output=True, text=True, encoding="utf-8",
    )
    ok = (p.returncode == 0) == expect_ok
    results.append((name, ok, p.returncode, (p.stderr or "").strip()[:110]))
    return json.loads(out.read_text()) if out.exists() and p.returncode == 0 else None


# Empty events file (header only) must still emit all three days.
r = run("header-only events", EV, FX, True)
results[-1] = (results[-1][0], results[-1][1] and r["daily"] and len(r["daily"]) == 3, r and r["net_usd_cents"], "")

# BOM + CRLF + blank trailing line.
r = run("BOM+CRLF", "\ufeff" + EV + "a1,2026-11-01T01:00:00Z,o1,sale,settled,USD,100,web\r\n\r\n",
        "\ufeff" + FX.replace("\n", "\r\n"), True)
results[-1] = (results[-1][0], results[-1][1] and r["gross_usd_cents"] == 100, r["gross_usd_cents"], "")

# Naive timestamp must be rejected, not silently treated as UTC.
run("naive timestamp", EV + "a1,2026-11-01T01:00:00,o1,sale,settled,USD,100,web\n", FX, False)
run("bad timestamp", EV + "a1,not-a-date,o1,sale,settled,USD,100,web\n", FX, False)
run("negative amount", EV + "a1,2026-11-01T01:00:00Z,o1,sale,settled,USD,-5,web\n", FX, False)
run("fractional amount", EV + "a1,2026-11-01T01:00:00Z,o1,sale,settled,USD,1.5,web\n", FX, False)
run("missing column", "event_id,occurred_at\nx,y\n", FX, False)
run("missing fx file", EV, "", True)  # empty fx = header-less -> error expected below
results[-1] = ("empty fx file (expect error)", results[-1][2] == 2, results[-1][2], results[-1][3])
run("duplicate fx rate",
    EV + "a1,2026-11-01T01:00:00Z,o1,sale,settled,USD,100,web\n",
    FX + "2026-11-01,USD,10000\n", False)
run("unknown kind",
    EV + "a1,2026-11-01T01:00:00Z,o1,chargeback,settled,USD,100,web\n", FX, False)

# Offset-only day boundary: 23:30-02:00 = next UTC day; refund across days.
r = run("offset rollover",
        EV + "a1,2026-11-01T23:30:00-02:00,o1,sale,settled,USD,100,web\n"
             "a2,2026-11-03T02:00:00Z,o1,refund,settled,USD,100,web\n", FX, True)
results[-1] = (results[-1][0], results[-1][1] and [d["net_usd_cents"] for d in r["daily"]] == [0, 0, 0]
               and [d["sale_orders"] for d in r["daily"]] == [0, 1, 0], r["daily"], "")

# Repeating one order across days counts once globally, once per day.
r = run("multi-capture order",
        EV + "a1,2026-11-01T01:00:00Z,o1,sale,settled,USD,100,web\n"
             "a2,2026-11-02T01:00:00Z,o1,sale,settled,USD,100,web\n"
             "a3,2026-11-02T02:00:00Z,o1,refund,settled,USD,50,web\n", FX, True)
results[-1] = (results[-1][0], results[-1][1] and r["sale_orders"] == 1
               and sum(d["sale_orders"] for d in r["daily"]) == 2
               and r["net_usd_cents"] == 150, (r["sale_orders"], r["net_usd_cents"]), "")

# Rate earlier than the event date is not used (no rate for 11-02 in FX).
r = run("no rate for date",
        EV + "a1,2026-11-02T01:00:00Z,o1,sale,settled,USD,100,web\n", FX, True)
results[-1] = (results[-1][0], results[-1][1] and r["excluded"]["unsupported_currency"] == 1, r["excluded"], "")

width = max(len(n) for n, *_ in results)
for name, ok, ret, detail in results:
    print(f"{name:<{width}}  {'PASS' if ok else 'FAIL'}  rc={ret}  {detail}")
print("ALL PASS" if all(ok for _, ok, _, _ in results) else "SOME FAILED")
