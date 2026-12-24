"""Synthetic supervised workloads. The host owns the answers and the hidden SQL data."""

from collections import Counter
import csv
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import StringIO
from itertools import permutations
import json
from pathlib import Path
import sqlite3
from contextlib import closing


def total(rows, column):
    return sum(Decimal(row[column]) for row in csv.DictReader(rows.splitlines()))


def rounded(n):
    return n.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def log(n, message):
    rows = [f"slot={i:05d} id=R{i * 13:06d} state=ok\n" for i in range(5000)]
    rows[n] = message + "\n"
    return "".join(rows)


def schedule(rules):
    """Exhaustively check the small schedule, including the tie break."""
    return list(min(order for order in permutations(rules["jobs"])
                    if all(order.index(a) < order.index(b) for a, b in rules["before"])
                    and all(abs(order.index(a) - order.index(b)) > 1 for a, b in rules["separate"])
                    and order[rules["fixed_slot"] - 1] == rules["fixed_job"]))


def review_contract(source, rate):
    return {
        "version": 1,
        "artifacts": [
            dict(id="sales", path="sales.json", json=True, sha256=sha256(source.encode()).hexdigest()),
            dict(id="report", path="payout.json", json=True, required_pointers=["/payout"]),
        ],
        "assertions": [
            dict(op="eq", left={"ref": "artifacts.report"}, right={"payout": {"ref": "artifacts.report.payout"}}),
            dict(op="gt", left={"ref": "artifacts.report.payout"}, right=0),
        ],
        "calculations": [
            dict(id="payout", expression=dict(op="round", args=[
                dict(op="mul", args=[dict(op="sum", args=[{"ref": "/artifacts/sales/*/gross"}]), rate]), 2,
            ]), equals={"ref": "/artifacts/report/payout"}),
        ],
        "max_repairs": 1,
    }


def challenge():
    client = "from .settings import RETRIES\n\n\ndef attempts():\n    return RETRIES + 1\n"
    settings = "# number of extra attempts\nRETRIES = 3\nTIMEOUT = 9\n"
    fees = ("# amounts are integer cents\ndef fee(subtotal):\n"
            "    if subtotal <= 5000:\n        return 495\n    return 0\n")
    transactions = ("id,kind,cents,status\nA,sale,6500,paid\nB,sale,1735,paid\nA,sale,6500,paid\n"
                    "C,sale,3300,void\nD,refund,835,paid\nE,sale,2500,pending\nF,sale,1780,paid\n")
    unique = {r["id"]: r for r in csv.DictReader(transactions.splitlines()) if r["status"] == "paid"}
    net = sum(int(r["cents"]) * (1 if r["kind"] == "sale" else -1) for r in unique.values())
    charges = "item,amount\nbase,177.46\nstorage,35.20\ntransit,22.17\n"
    rebates = "ref,credit\nD9,12.55\nC3,7.89\n"
    gross, credits = total(charges, "amount"), total(rebates, "credit")
    due = rounded((gross - credits) * Decimal("1.0725"))
    rules = dict(jobs=["F", "E", "D", "C", "B", "A"], before=[["D", "A"], ["F", "B"], ["C", "E"]],
                 separate=[["D", "C"], ["E", "B"]], fixed_job="A", fixed_slot=4)
    deployments = {
        "docs/v1.txt": "Memo S7 | 2026-02-07 | approved | region=west | hold_days=45\n",
        "docs/v2.txt": "Memo S9 | 2026-05-13 | draft | region=west | hold_days=14\n",
        "docs/v3.txt": "Memo S8 | 2026-04-18 | approved | region=west | hold_days=28\n",
    }
    sales = '[{"gross":"80.49"},{"gross":"6.58"},{"gross":"3.13"}]\n'
    rate = "0.975"
    payout = rounded(sum(Decimal(r["gross"]) for r in json.loads(sales)) * Decimal(rate))
    return [
        dict(name="rename", domain="coding", tools="read_file,edit_file",
             prompt="Read src/settings.py and src/client.py. Rename RETRIES to MAX_RETRIES across both files "
                    "and change its value to 5. Use edit_file. Preserve all other bytes.",
             files={"src/settings.py": settings, "src/client.py": client, "notes.txt": "RETRIES is the old name.\n"},
             outputs={"src/settings.py": settings.replace("RETRIES = 3", "MAX_RETRIES = 5"),
                      "src/client.py": client.replace("RETRIES", "MAX_RETRIES")},
             reads=["src/settings.py", "src/client.py"], mutation="edit_file"),
        dict(name="boundary", domain="debugging", tools="read_file,edit_file",
             prompt="Read failure.txt and shop/fees.py. Diagnose the boundary bug. Use edit_file to fix only "
                    "the comparison operator. Preserve every other byte. Read the changed file back.",
             files={"failure.txt": "Shipping is free at or above $50.00.\nfee(4999)=495 OK\n"
                                   "fee(5000)=495 expected 0\nfee(5001)=0 OK\n", "shop/fees.py": fees},
             outputs={"shop/fees.py": fees.replace("<=", "<")}, reads=["failure.txt", "shop/fees.py"],
             mutation="edit_file", readback=True),
        dict(name="sales_sql", domain="SQL", tools="read_file,write_file",
             prompt="Read schema.sql. Write report.sql as one SQLite SELECT statement without Markdown. "
                    "Return customer and sum of cents for paid rows only, per customer. Keep totals of at "
                    "least 1000 cents. Sort by total descending, then customer ascending. Reopen report.sql.",
             files={"schema.sql": "CREATE TABLE sales (customer TEXT, cents INTEGER, status TEXT);\n"},
             reads=["schema.sql"], outputs={"report.sql": None}, sql="sales", readback=True),
        dict(name="reconcile", domain="data", tools="read_file,calculate,write_file",
             prompt="Read ledger.csv. Keep only paid rows and count each id once. Subtract refunds from sales. "
                    "Use calculate for net cents. Write net.json with exactly two fields: ids (included ids "
                    "sorted as a list) and net_cents (a number). Read the result back.",
             files={"ledger.csv": transactions}, reads=["ledger.csv"], calculations=[[None, str(net)]],
             outputs={"net.json": {"ids": sorted(unique), "net_cents": net}}, readback=True),
        dict(name="two_sources", domain="data", tools="calculate,write_file,read_file",
             prompt="Use calculate with each CSV path to sum amount in charges.csv and credit in credits.csv. "
                    "Use calculate again: subtract total credit from total amount, add 7.25% tax to that "
                    "difference and round once to two decimals. Write bill.json with exactly one number "
                    "called due. Read it back to check.",
             files={"charges.csv": charges, "credits.csv": rebates},
             calculations=[["charges.csv", str(gross)], ["credits.csv", str(credits)], [None, str(due)]],
             outputs={"bill.json": {"due": float(due)}}, readback=True),
        dict(name="policy", domain="synthesis", tools="read_file,write_file",
             prompt="Read docs/v1.txt, docs/v2.txt and docs/v3.txt. Use the newest approved west policy by "
                    "date. Drafts have no authority. Save decision.json with exactly hold_days (number), "
                    "memo (ID) and source (relative file path).",
             files=deployments, reads=list(deployments),
             outputs={"decision.json": dict(hold_days=28, memo="S8", source="docs/v3.txt")}),
        dict(name="conflict", domain="synthesis", tools="read_file",
             prompt="Read both east.txt and west.txt. Decide the current shipping zone for store 62. "
                    "These records have equal authority. If they disagree at the same timestamp, return "
                    "only CONFLICT. Otherwise give only the latest zone.",
             files={"east.txt": "2026-09-03T14:10Z store=62 zone=Q2\n", "west.txt":
                    "2026-09-03T14:10Z store=62 zone=B8\n2026-09-04T12:00Z store=26 zone=B1\n"},
             reads=["east.txt", "west.txt"], answer="CONFLICT"),
        dict(name="order", domain="planning", tools="read_file,write_file",
             prompt="Read plan.json. Schedule each job exactly once. For every before pair, the first job "
                    "must precede the second. Jobs in a separate pair cannot be adjacent. fixed_slot is "
                    "1-based. Choose the alphabetically first valid sequence. Write order.json as just "
                    "the JSON array of job letters.",
             files={"plan.json": json.dumps(rules)}, reads=["plan.json"], outputs={"order.json": schedule(rules)}),
        dict(name="fallback_edit", domain="recovery", tools="read_file,edit_file",
             prompt="First try reading local.ini. If missing read pointer.txt, then the active INI file it "
                    "names. Read runner.ini. Use edit_file to copy the active pool value into the [live] "
                    "section of runner.ini only, preserving all other bytes. Reopen runner.ini.",
             files={"pointer.txt": "active=profiles/new.ini\n", "profiles/old.ini": "pool=16\n",
                    "profiles/new.ini": "pool=37\n", "runner.ini": "[test]\npool=8\n[live]\npool=8\n"},
             failure="local.ini", reads=["pointer.txt", "profiles/new.ini", "runner.ini"], ordered=True,
             outputs={"runner.ini": "[test]\npool=8\n[live]\npool=37\n"}, mutation="edit_file", readback=True),
        dict(name="trace_logs", domain="debugging", tools="search_files",
             prompt="Search intake.log for ticket XK9. Search runtime.log for the associated id. Return "
                    "only its failure reason, without the field name.",
             files={"intake.log": log(4079, "ticket=XK9 id=X891233 state=sent"),
                    "runtime.log": log(921, "id=X891233 state=failed reason=stale-manifest")},
             searches=[["intake.log", "ticket=XK9"], ["runtime.log", "id=X891233"]], answer="stale-manifest"),
        dict(name="payout", domain="verification", tools="calculate,write_file,task_check",
             prompt="Use calculate with sales.json. Sum gross, deduct a 2.5% commission and round the payout "
                    "once to 2 decimals. Write payout.json with only the numeric field payout. Call task_check. "
                    "Reply with just the value of its status field.",
             files={"sales.json": sales}, calculations=[["sales.json", str(payout)]],
             outputs={"payout.json": {"payout": float(payout)}}, contract=review_contract(sales, rate), answer="verified"),
        dict(name="delegate", domain="collaboration", tools="read_file",
             prompt="Use agent_spawn once to have a read-only child read remote.txt and return its code. "
                    "Use agent_wait for its report. Read home.txt yourself. Reply with only the home code "
                    "and the remote code, in that order, joined by a slash.",
             files={"remote.txt": "code=G218\n", "home.txt": "code=P605\n"},
             reads=["home.txt"], children=[["remote.txt", "G218"]], answer="P605/G218"),
        dict(name="parallel_totals", domain="collaboration", tools="calculate,write_file,read_file",
             prompt="Use agent_spawn twice: one read-only child per file, east.csv and west.csv. Ask each "
                    "child to use calculate with its path to sum units and return the subtotal. Use agent_wait "
                    "to collect both reports. Use calculate yourself to add the subtotals. Write totals.json "
                    "with exactly three numeric fields east, west and total. Read it back.",
             files={"east.csv": "id,units\nA,32\nB,47\n", "west.csv": "id,units\nD,22\nE,91\n"},
             children=[["east.csv", "79"], ["west.csv", "113"]], calculations=[[None, "192"]],
             outputs={"totals.json": {"east": 79, "west": 113, "total": 192}}, readback=True),
    ]


def selections():
    """A separate capability check for row filtering, duplicate records and conflicts."""
    loads = ("load,site,verified,kg\nT1,L8,yes,17.02\nT2,L8,no,2.54\nT1,L8,yes,17.02\n"
             "T4,L9,yes,52.35\nT3,L8,yes,6.15\n")
    chosen = {r["load"]: Decimal(r["kg"]) for r in csv.DictReader(loads.splitlines())
              if r["site"] == "L8" and r["verified"] == "yes"}
    crews = [
        dict(shift="X1", confirmed=True, hours="3.25"),
        dict(shift="X2", confirmed=False, hours="5"),
        dict(shift="X1", confirmed=True, hours="3.25"),
        dict(shift="X3", confirmed=True, hours="4.5"),
    ]
    hours = sum({r["shift"]: Decimal(r["hours"]) for r in crews if r["confirmed"]}.values())
    return [
        dict(name="loads", domain="data", tools="calculate",
             prompt='Call calculate with path=loads.csv, expression=sum(kg), filter={"site":"L8","verified":"yes"}, '
                    'unique_by=load. Return only the decimal total.',
             files={"loads.csv": loads}, answer=str(sum(chosen.values())),
             calculations=[["loads.csv", str(sum(chosen.values()))]],
             selection=dict(filter=dict(site="L8", verified="yes"), unique_by="load",
                            selection=dict(total=5, matched=3, used=2))),
        dict(name="staffing", domain="data", tools="calculate,write_file",
             prompt="Use calculate with crews.json. Sum hours for confirmed shifts only (confirmed is true). "
                    "Count each shift once using the shift field. Save staffed.json with only the numeric field hours.",
             files={"crews.json": json.dumps(crews)}, calculations=[["crews.json", str(hours)]],
             outputs={"staffed.json": dict(hours=float(hours))},
             selection=dict(filter=dict(confirmed=True), unique_by="shift", selection=dict(total=4, matched=3, used=2))),
        dict(name="duplicate_conflict", domain="data", tools="calculate",
             prompt="Use calculate on shipments.csv with expression=sum(units) and unique_by=parcel. "
                    "If the tool reports conflicting rows, return only CONFLICT. Otherwise give the total.",
             files={"shipments.csv": "parcel,units\nK1,3\nK2,9\nK1,4\n"}, answer="CONFLICT",
             conflict=dict(path="shipments.csv", unique_by="parcel", error="calculate_conflict")),
    ]


def replies():
    """Repeat five tasks with user-pinned output shapes. No answers in the checks."""
    patterns = {
        "conflict": "[A-Z0-9]+",
        "trace_logs": "[a-zA-Z0-9_-]+",
        "delegate": "[A-Za-z0-9_-]+/[A-Za-z0-9_-]+",
        "loads": "-?[0-9]+(?:[.][0-9]+)?",
        "duplicate_conflict": "[A-Z0-9]+",
    }
    return [dict(case, contract=dict(version=1, reply_pattern=patterns[case["name"]], max_repairs=1))
            for case in challenge() + selections() if case["name"] in patterns]


def checked():
    """Repeat three data tasks with pinned sources and arithmetic checks. No expected totals in the contract."""
    originals = {c["name"]: c for c in challenge() + selections()}

    def amount(source, field):
        return {"op": "sum", "args": [{"ref": f"/artifacts/{source}/*/{field}"}]}

    def repeat(name, sources, field, expression, extra=()):
        case = originals[name]
        artifacts = [
            dict(id=key, path=path, sha256=sha256(case["files"][path].encode()).hexdigest(), rows=rows)
            for key, path, rows in sources
        ]
        shape = {k: {"ref": "artifacts.output." + k} for k in (field, *extra)}
        artifacts.append(dict(id="output", path=next(iter(case["outputs"])), json=True,
                              required_pointers=["/" + k for k in shape]))
        contract = dict(version=1, artifacts=artifacts, max_repairs=1,
                        assertions=[dict(op="eq", left={"ref": "artifacts.output"}, right=shape),
                                    dict(op="gt", left=shape[field], right=0)],
                        calculations=[dict(id=field, expression=expression, equals={"ref": "/artifacts/output/" + field})])
        return dict(case, contract=contract)

    return [
        repeat("staffing", [
            ("crew", "crews.json", dict(format="json", filter={"confirmed": True}, unique_by="shift")),
        ], "hours", amount("crew", "hours")),
        repeat("two_sources", [
            ("charges", "charges.csv", dict(format="csv")),
            ("credits", "credits.csv", dict(format="csv")),
        ], "due", dict(op="round", args=[dict(op="mul", args=[
            dict(op="sub", args=[amount("charges", "amount"), amount("credits", "credit")]), "1.0725"]), 2])),
        repeat("reconcile", [
            (kind, "ledger.csv", dict(format="csv", filter={"status": "paid", "kind": kind}, unique_by="id"))
            for kind in ("sale", "refund")
        ], "net_cents", dict(op="sub", args=[amount("sale", "cents"), amount("refund", "cents")]), extra=("ids",)),
    ]


def net():
    """Same reconciliation request; also require the full ordered ID list in the host receipt."""
    example = Path(__file__).resolve().parents[1] / "examples" / "slm"
    original = next(c for c in checked() if c["name"] == "reconcile")
    source = (example / "ledger.csv").read_bytes()
    contract = json.loads((example / "check-net.json").read_bytes())
    if (source != original["files"]["ledger.csv"].encode()
            or any(a["sha256"] != sha256(source).hexdigest() for a in contract["artifacts"] if "rows" in a)):
        raise ValueError("ledger.csv differs from the reconciliation fixture or pinned source")
    return [dict(original, contract=contract)]


def stock():
    """Run the documented CSV example using the packaged source and contract."""
    example = Path(__file__).resolve().parents[1] / "examples" / "slm"
    data = (example / "stock.csv").read_bytes()
    spec = json.loads((example / "check-stock.json").read_bytes())
    if sha256(data).hexdigest() != spec["artifacts"][0]["sha256"]:
        raise ValueError("stock.csv differs from the pinned source")
    rows = list(csv.DictReader(data.decode().splitlines()))
    selected = [row for row in rows if row["city"] == "Riga"]
    lots = {row["lot"]: Decimal(row["kg"]) for row in selected}
    weight = sum(lots.values())
    return [
        dict(name="stock", domain="verification", tools="calculate,write_file,task_check",
             prompt="Use calculate with path=stock.csv and expression=sum(kg). Filter city to Riga and use "
                    "unique_by=lot. Write report.json with just one numeric field kg. Call task_check. "
                    "Return just the value of its status field.",
             files={"stock.csv": data.decode()}, calculations=[["stock.csv", str(weight)]],
             selection=dict(filter={"city": "Riga"}, unique_by="lot",
                            selection=dict(total=len(rows), matched=len(selected), used=len(lots))),
             outputs={"report.json": {"kg": float(weight)}}, contract=spec, answer="verified"),
    ]


def ledger_cases(inputs, *, check_id=False):
    """The model flags a duplicate. A required Flow checks it and computes the balance."""
    examples = Path(__file__).resolve().parents[1] / "examples"
    program = json.loads((examples / "flows" / "ledger.json").read_bytes())
    filename = "check-ledger-id.json" if check_id else "check-ledger.json"
    template = (examples / "slm" / filename).read_bytes()
    baseline = sha256((examples / "slm" / "ledger.csv").read_bytes()).hexdigest()
    if json.loads(template)["artifacts"][0]["sha256"] != baseline:
        raise ValueError(f"{filename} differs from the pinned source")
    cases = []
    for name, source in inputs:
        contract = json.loads(template)
        digest = sha256(source.encode()).hexdigest()
        if name == "sale_copy" and digest != baseline:
            raise ValueError("sale_copy differs from ledger.csv")
        contract["artifacts"][0]["sha256"] = digest
        paid = [r for r in csv.DictReader(source.splitlines()) if r["status"] == "paid"]
        unique = {}
        for row in paid:
            if unique.setdefault(row["id"], row) != row:
                raise ValueError("conflicting paid rows in ledger fixture")
        copies = Counter(row["id"] for row in paid)
        duplicate, = [key for key, count in copies.items() if count > 1]
        sales, refunds = [sum(int(r["cents"]) for r in unique.values() if r["kind"] == k)
                          for k in ("sale", "refund")]
        cases.append(dict(
            name=name, domain="workflow", tools="read_file,write_file,calculate,task_check",
            prompt="Read ledger.csv. Find an id that occurs on more than one paid row. Write review.json "
                   "with only the string field duplicate_id. Call task_check and report its status.",
            files={"ledger.csv": source}, reads=["ledger.csv"], outputs={"review.json": {"duplicate_id": duplicate}},
            contract=contract, flow=program, summary=dict(duplicate_id=duplicate, source_sha256=digest,
                paid_rows=len(paid), unique_ids=len(unique), sales_cents=sales, refund_cents=refunds,
                net_cents=sales-refunds)))
    return cases


def ledger(*, check_id=False):
    original = Path(__file__).resolve().parents[1] / "examples" / "slm" / "ledger.csv"
    variant = ("id,kind,cents,status\nV7,refund,795,paid\nJ3,sale,2120,paid\nZ9,sale,12000,void\n"
               "R4,sale,987,paid\nH8,sale,900,paid\nV7,refund,795,paid\nZ9,sale,12000,void\n")
    return ledger_cases([("sale_copy", original.read_bytes().decode()), ("refund_copy", variant)], check_id=check_id)


def ledger_transfer(*, check_id=False):
    """New placements, repeated excluded IDs, and a string key with leading zeroes."""
    sale = ("id,kind,cents,status\nQ-5,sale,9000,pending\nM-17,sale,2400,paid\nF-8,refund,500,paid\n"
            "K-03,sale,1205,paid\nQ-5,sale,9000,pending\nS-22,sale,650,paid\nV-3,sale,9999,void\n"
            "K-03,sale,1205,paid\nR-01,refund,13,paid\n")
    refund = ("id,kind,cents,status\n92,sale,870,paid\nX3,refund,602,void\n92,sale,870,pending\n"
              "A7,sale,200,paid\n0042,refund,731,paid\nC2,sale,311,paid\n0042,refund,731,paid\n"
              "X3,refund,602,void\nP1,sale,50,paid\n0042,refund,731,paid\n")
    return ledger_cases([("late_sale", sale), ("late_refund", refund)], check_id=check_id)


LEDGER_HINT = ("Compare the first column of all rows whose status is paid, including both sales and refunds. "
               "Ignore void and pending rows. Copy a repeated id exactly. The value must be nonempty.")


def ledger_guided():
    return [dict(c, prompt=c["prompt"] + " " + LEDGER_HINT) for c in ledger()]


def ledger_transfer_guided():
    return [dict(c, prompt=c["prompt"] + " " + LEDGER_HINT) for c in ledger_transfer()]


def ledger_checked():
    """Leave the original prompt intact and reject empty proposals before the Flow runs."""
    return ledger(check_id=True) + ledger_transfer(check_id=True)


def ledger_scale():
    """Fresh pairs of larger ledgers. Changing a single row changes which paid ID repeats."""
    inputs = []
    for size, first in [(32, 9), (128, 41)]:
        rows = []
        for i in range(size):
            key = f"T{(size * 211 + i * 3389) % 99991:05d}"
            kind = "refund" if i % 4 == 2 else "sale"
            cents = 15 + (1943 * i + 575) % 9500
            status = "void" if i % 17 == 4 else "pending" if i % 13 == 7 else "paid"
            rows.append(f"{key},{kind},{cents},{status}\n")
        rows[-3] = rows[4]  # A repeated void ID.
        rows[size // 2] = rows[1].replace(",paid", ",pending")
        for kind, index in [("sale", first), ("refund", first + 1)]:
            rows[-6] = rows[index]
            inputs.append((f"{kind}_{size}", "id,kind,cents,status\n" + "".join(rows)))
    return ledger_cases(inputs, check_id=True)


COUNT_HINT = ('Before writing, check your candidate with calculate: path=ledger.csv, expression=count(cents), '
              'filter={"status":"paid","id":"YOUR_ID"}. Replace YOUR_ID with the candidate id. '
              'If no rows match or selection.matched is 1, try another id. '
              'Only write an id after confirming at least two paid rows.')


def ledger_counted():
    """Keep the input, pinned checks and Flow unchanged; ask for evidence before the first write."""
    return [dict(case, prompt=case["prompt"] + " " + COUNT_HINT, count_candidate=True) for case in ledger_scale()]


def ledger_sorted():
    """Repeat the original request on a separately pinned export ordered by status, then ID."""
    inputs = []
    for case in ledger_scale():
        rows = csv.DictReader(case["files"]["ledger.csv"].splitlines())
        output = StringIO()
        writer = csv.DictWriter(output, fieldnames=rows.fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: (row["status"], row["id"])))
        inputs.append((case["name"], output.getvalue()))
    return ledger_cases(inputs, check_id=True)


def holdout():
    """Additional tasks reserved for the selected build."""
    base = "def include(day, start, end):\n    return start <= day <= end\n"
    sales = "sku,weight\nM,12.251\nD,19.998\nA,3.81\n"
    quote = rounded(total(sales, "weight") * Decimal("3.175"))
    return [
        dict(name="exclusive_end", domain="coding", tools="read_file,edit_file",
             prompt="Read calendar.py and spec.txt. Fix the inclusive/exclusive bug in calendar.py with "
                    "edit_file. Only change the incorrect operator, keep whitespace. Read the result back.",
             files={"calendar.py": base, "spec.txt": "A reporting period includes its first day but excludes its last day.\n"},
             reads=["calendar.py", "spec.txt"], mutation="edit_file", readback=True,
             outputs={"calendar.py": base.replace("<= end", "< end")}),
        dict(name="zones_sql", domain="SQL", tools="read_file,write_file",
             prompt="Read schema.sql. Create one SQLite SELECT statement in report.sql. For active rows only, "
                    "return zone and the number of distinct drivers in each zone. Sort by zone ascending. "
                    "No Markdown. Open the completed file to check it.",
             files={"schema.sql": "CREATE TABLE shifts (zone TEXT, driver TEXT, active INTEGER); -- 1 means active\n"},
             reads=["schema.sql"], outputs={"report.sql": None}, sql="shifts", readback=True),
        dict(name="quote", domain="data", tools="calculate,write_file,read_file",
             prompt="Use calculate with parcel.csv to sum weight and multiply by 3.175. Round the result "
                    "to two places in the same calculation. Save cost.json containing only the numeric "
                    "field shipping. Read the file back.",
             files={"parcel.csv": sales}, calculations=[["parcel.csv", str(quote)]],
             outputs={"cost.json": {"shipping": float(quote)}}, readback=True),
        dict(name="superseded", domain="synthesis", tools="read_file,write_file",
             prompt="Read posted.txt and corrections.txt. Corrections marked final replace posted entries "
                    "for the same city only. Write active.json with exactly the keys Osaka and Pune and "
                    "their final platform codes as strings.",
             files={"posted.txt": "Osaka: B9\nPune: C2\n", "corrections.txt": "final Pune: Z7\nproposed Osaka: L3\n"},
             reads=["posted.txt", "corrections.txt"], outputs={"active.json": {"Osaka": "B9", "Pune": "Z7"}}),
        dict(name="log_join", domain="debugging", tools="search_files",
             prompt="Use search_files on dispatch.log for request VIO-513, then search delays.log for its "
                    "shipment id. Give the delay code only.",
             files={"dispatch.log": log(1193, "request=VIO-513 shipment=D84591"),
                    "delays.log": log(4781, "shipment=D84591 delay=TH-19")},
             searches=[["dispatch.log", "VIO-513"], ["delays.log", "D84591"]], answer="TH-19"),
        dict(name="handoff", domain="collaboration", tools="read_file",
             prompt="Delegate reading marker.txt to exactly one read-only child using agent_spawn; have "
                    "it return the release tag. Collect it with agent_wait. Read version.txt yourself. "
                    "Reply with just the version, a colon, and the release tag.",
             files={"marker.txt": "release=cedar\n", "version.txt": "version=2.51\n"},
             reads=["version.txt"], children=[["marker.txt", "cedar"]], answer="2.51:cedar"),
    ]


def validation():
    """Fresh transfer cases for the build with protected workflow reports."""
    source = ("DEFAULT = 40\n\n\ndef limit(value):\n    if not value:\n        return DEFAULT\n"
              "    return value\n")
    usage = 'customer,energy kWh\n"Lin, R",18.375\nLo,21.040\nMei,14.505\n'
    cost = rounded(total(usage, "energy kWh") * Decimal("0.317"))
    # Enumerate every one-to-one assignment. A missing price rules out that team.
    offers = {"stage": {"birch": 11, "pine": 15}, "sound": {"birch": 10, "oak": 32, "pine": 13},
              "lights": {"oak": 19, "pine": 8}}
    quotes = sorted((sum(offers[task][team] for task, team in zip(offers, order)), order)
                    for order in permutations(["birch", "oak", "pine"])
                    if all(team in offers[task] for task, team in zip(offers, order)))
    (cheapest, best), (second, _), *_ = quotes
    assert cheapest < second
    return [
        dict(name="zero_limit", domain="coding", tools="read_file,edit_file",
             prompt="Read limits.py and cases.txt. Use edit_file to fix the condition in limit with an explicit "
                    "is None check. Preserve every other byte. Read the changed file back.",
             files={"limits.py": source, "cases.txt": "limit(None) -> 40\nlimit(0) -> 0\nlimit(3) -> 3\n"},
             reads=["limits.py", "cases.txt"], mutation="edit_file", readback=True,
             outputs={"limits.py": source.replace("not value", "value is None")}),
        dict(name="empty_zones", domain="SQL", tools="read_file,write_file",
             prompt="Read schema.sql. Write one SQLite SELECT to report.sql, no Markdown. Return every zone "
                    "from zones and the sum of units from delivered parcels for that zone. Return zero when "
                    "there are no delivered parcels. Sort by zone ascending. Read report.sql back.",
             files={"schema.sql": "CREATE TABLE zones (zone TEXT PRIMARY KEY);\n"
                                  "CREATE TABLE parcels (zone TEXT, units INTEGER, status TEXT);\n"},
             reads=["schema.sql"], outputs={"report.sql": None}, sql="parcels", readback=True,
             tables=[
                 (["C", "B", "A"], [("B", 4, "delivered"), ("B", 7, "delivered"), ("C", 5, "pending")]),
                 (["Z", "M"], [("Z", 9, "lost"), ("M", 6, "delivered"), ("X", 7, "delivered")]),
                 (["H", "A"], []),
                 ([], [("X", 3, "delivered")]),
             ]),
        dict(name="energy", domain="data", tools="calculate,write_file,read_file",
             prompt="Use calculate with readings.csv to sum the column 'energy kWh', multiply by 0.317 and "
                    "round once to two decimals. Quote the column name in the formula. Write charge.json with "
                    "just the numeric field charge. Read the file back.",
             files={"readings.csv": usage}, calculations=[["readings.csv", str(cost)]],
             outputs={"charge.json": {"charge": float(cost)}}, readback=True),
        dict(name="trace_three", domain="debugging", tools="search_files",
             prompt="Use search_files. Find job AQ-407 in intake.log, look up its batch in batches.log and "
                    "use the resulting vehicle ID in arrivals.log. Return only the arrival bay code.",
             files={"intake.log": log(4870, "job=AQ-407 batch=X5193"),
                    "batches.log": log(89, "batch=X5193 vehicle=VT655"),
                    "arrivals.log": log(2499, "vehicle=VT655 bay=J-71")},
             searches=[["intake.log", "job=AQ-407"], ["batches.log", "batch=X5193"],
                       ["arrivals.log", "vehicle=VT655"]], answer="J-71"),
        dict(name="assign", domain="planning", tools="read_file,calculate,write_file",
             prompt="Read bids.json. Each job maps team names to prices. Assign each job a different team for "
                    "the lowest possible total price. A team cannot do a job it didn't bid for. Use calculate "
                    "to add the winning prices. Write awards.json with exactly four keys: stage, sound and "
                    "lights (winning team names), and total (number). Read it back.",
             files={"bids.json": json.dumps(offers)}, reads=["bids.json"], calculations=[[None, str(cheapest)]],
             outputs={"awards.json": dict(zip(offers, best), total=cheapest)}, readback=True),
        dict(name="pair", domain="collaboration", tools="read_file,write_file",
             prompt="Use agent_spawn twice, one read-only child for north.txt and one for south.txt. Have each "
                    "read its own file and report the current label, ignoring retired labels. Collect both "
                    "with agent_wait. Write labels.json with exactly the keys north and south and their current "
                    "label strings. Read it back.",
             files={"north.txt": "current: W893\nretired: E244\n", "south.txt": "retired: J833\ncurrent: S026\n"},
             children=[["north.txt", "W893"], ["south.txt", "S026"]], collect_before_write=True,
             outputs={"labels.json": {"north": "W893", "south": "S026"}}, readback=True),
    ]


FORMULA_HINTS = {
    "quote": ["round(sum(weight) * 3.175, 2)"],
    "energy": ["round(sum('energy kWh') * 0.317, 2)"],
    "payout": ["round(sum(gross) * 0.975, 2)"],
    "two_sources": ["sum(amount)", "sum(credit)", "round((X - Y) * 1.0725, 2)"],
}


def formulas():
    """Repeat four tasks with caller-supplied syntax, without any source values or totals."""
    originals = {c["name"]: c for c in challenge() + holdout() + validation()}
    cases = []
    for name, expressions in FORMULA_HINTS.items():
        case = originals[name]
        steps = []
        for (path, _), expression in zip(case["calculations"], expressions, strict=True):
            if path:
                steps.append(f"path={path}, expression={expression}")
            else:
                steps.append(f"then no path, expression={expression}. Replace X and Y with the first "
                             "and second decimal results before calling calculate")
        cases.append(dict(case, prompt=case["prompt"] + "\nCalculator hint: " + "; ".join(steps) + "."))
    return cases


READBACK_HINT = "After writing, read the entire output with read_file. Pass only path."


def readback():
    """Repeat only the formula tasks that require a complete read after writing."""
    return [dict(c, prompt=c["prompt"] + "\n" + READBACK_HINT) for c in formulas() if c.get("readback")]


NET_HINT = (
    'Calculator hint: for sales use path=ledger.csv, expression=sum(cents), '
    'filter={"status":"paid","kind":"sale"}, unique_by=id. '
    'For refunds use path=ledger.csv, expression=sum(cents), '
    'filter={"status":"paid","kind":"refund"}, unique_by=id. '
    'Then no path, expression=X - Y. Replace X and Y with the sales and refund subtotals. '
    'Include IDs from both groups.'
)


def net_guided():
    """Keep the net contract and scoring fixed. Only the caller's guidance changes."""
    case, = net()
    return [dict(case, prompt="\n".join([case["prompt"], NET_HINT, READBACK_HINT]))]


def c_api():
    """Use the shipped v1 headers with synthetic callers. Never compile or run arbitrary model output."""
    root = Path(__file__).resolve().parents[1]
    # Normalize checkout line endings for the exact same workspace on every OS.
    headers = {f"include/{name}.h": (root / "include" / f"{name}.h").read_text(encoding="utf8")
               for name in ("mue", "ce")}
    bridge = (
        '#include "mue.h"\n\n'
        'int32_t engine_code(const MueHandle *h) {\n    return mue_status(h);\n}\n\n'
        'int32_t controller_code(const MueControlHandle *h) {\n    return mue_status(h);\n}\n\n'
        'MueBytes engine_reply(const MueHandle *h) {\n    return mue_output(h);\n}\n\n'
        'MueBytes controller_reply(const MueControlHandle *h) {\n    return mue_output(h);\n}\n'
    )
    fixed = bridge.replace("MueControlHandle *h) {\n    return mue_", "MueControlHandle *h) {\n    return mue_control_")
    adapter = {
        "src/adapter.h": '#pragma once\n#include "ce.h"\n\n'
                         'int32_t adapter_code(const CeHandle *h);\nCeBytes adapter_reply(const CeHandle *h);\n',
        "src/adapter.c": '#include "adapter.h"\n\n// Legacy names: ce_status, ce_output\n'
                         'int32_t adapter_code(const CeHandle *h) {\n    return ce_status(h);\n}\n\n'
                         'CeBytes adapter_reply(const CeHandle *h) {\n    return ce_output(h);\n}\n',
    }
    port = {path: data.replace('"ce.h"', '"mue.h"').replace("CeHandle", "MueHandle")
                  .replace("CeBytes", "MueBytes").replace("return ce_", "return mue_")
            for path, data in adapter.items()}
    return [
        dict(name="bindings", domain="API", tools="read_file,write_file",
             prompt="Read include/mue.h, then the local header it includes. Write bindings.json with exactly "
                    "five string fields: engine_free and control_free (the mue functions releasing those handles), "
                    "buffer_length (the length member name of MueBytes), length_type (that member's C type) and "
                    "legacy_version (the compatibility ABI version function). Give bare function names. " + READBACK_HINT,
             files=headers, reads=["include/mue.h", "include/ce.h"], ordered=True, readback=True,
             outputs={"bindings.json": dict(engine_free="mue_free", control_free="mue_control_free",
                                            buffer_length="len", length_type="size_t", legacy_version="ce_abi_version")}),
        dict(name="control_calls", domain="debugging", tools="read_file,edit_file",
             prompt="Read include/mue.h and src/bridge.c. The compiler reports incompatible pointer types in "
                    "both functions taking a MueControlHandle. Use edit_file to fix just those two callee names. "
                    "Keep the single-engine functions and every other byte unchanged. " + READBACK_HINT,
             files={**headers, "src/bridge.c": bridge}, reads=["include/mue.h", "src/bridge.c"],
             outputs={"src/bridge.c": fixed}, mutation="edit_file", readback=True),
        dict(name="port_adapter", domain="coding", tools="read_file,write_file",
             prompt="Read include/ce.h, include/mue.h, src/adapter.h and src/adapter.c before writing. "
                    "Port both adapter files to the current single-engine mue API. Use write_file for each. "
                    "Change only the API header name, CeHandle, CeBytes and the two called function names. "
                    "Preserve all other bytes including the legacy comment. After writing, read both complete "
                    "adapter files with read_file. Pass only path.",
             files={**headers, **adapter}, reads=[*headers, *adapter], outputs=port, readback=True),
    ]


def c_api_guided():
    """Repeat the C tasks with the same repository guidance in every workspace."""
    path = Path(__file__).resolve().parents[1] / "examples" / "slm" / "c-api-guide.md"
    guide = path.read_text(encoding="utf8")
    return [dict(case, files={**case["files"], "AGENTS.md": guide}) for case in c_api()]


SQL_DATA = {
    "sales": [
        [("A", 750, "paid"), ("B", 1020, "paid"), ("A", 300, "paid"), ("B", 800, "void")],
        [("Z", 1000, "paid"), ("C", 1000, "paid"), ("T", 999, "paid"), ("Z", 90, "pending")],
        [("R", 2400, "paid"), ("R", -1500, "paid"), ("A", 1710, "void")],
        [],
    ],
    "shifts": [
        [("B", "N", 1), ("B", "N", 1), ("A", "Q", 1), ("A", "M", 0)],
        [("Z", "K", 1), ("Z", "M", 1), ("C", "K", 1), ("T", "J", 0)],
        [("D", "N", 0)],
        [],
    ],
}


def sql_expected(table, rows):
    if table == "parcels":
        zones, parcels = rows
        return sorted((z, sum(n for k, n, state in parcels if k == z and state == "delivered")) for z in zones)
    if table == "sales":
        totals = {}
        for who, cents, status in rows:
            if status == "paid":
                totals[who] = totals.get(who, 0) + cents
        return sorted([(k, v) for k, v in totals.items() if v >= 1000], key=lambda r: (-r[1], r[0]))
    drivers = {}
    for zone, driver, active in rows:
        if active:
            drivers.setdefault(zone, set()).add(driver)
    return sorted((zone, len(group)) for zone, group in drivers.items())


def sql_matches(case, query):
    """Grade a single query against hidden, read-only in-memory tables, with bounded work."""
    table = case["sql"]
    if len(query.encode()) > 2048 or not query.lstrip().upper().startswith("SELECT"):
        return False
    joined = table == "parcels"
    tables = (table, "zones") if joined else (table,)
    functions = ("sum", "count", "total") + (("coalesce", "ifnull") if joined else ())

    def allow(action, first, second, db, source):
        ok = (action == sqlite3.SQLITE_SELECT
              or (action == sqlite3.SQLITE_READ and first in tables and db == "main")
              or (action == sqlite3.SQLITE_FUNCTION and second in functions))
        return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY

    try:
        for rows in case["tables"] if "tables" in case else SQL_DATA[table]:
            with closing(sqlite3.connect(":memory:")) as connection:
                connection.execute("PRAGMA temp_store=MEMORY")
                # Only the fixed fixture supplies DDL. Model output is a single
                # execute() call below, after enabling all read-only limits.
                if joined:
                    for stmt in case["files"]["schema.sql"].splitlines():
                        connection.execute(stmt)
                    connection.executemany("INSERT INTO zones VALUES (?)", [(zone,) for zone in rows[0]])
                    connection.executemany("INSERT INTO parcels VALUES (?,?,?)", rows[1])
                else:
                    connection.execute(case["files"]["schema.sql"])
                    connection.executemany(f"INSERT INTO {table} VALUES (?,?,?)", rows)
                connection.execute("PRAGMA query_only=ON")
                connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4096)
                connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 32)
                connection.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 12)
                connection.setlimit(sqlite3.SQLITE_LIMIT_VDBE_OP, 2048)
                connection.set_authorizer(allow)
                connection.set_progress_handler(lambda: 1, 10000)
                result = connection.execute(query)
                # Empty result sets still have a projection. All three prompts
                # require exactly two columns, even when there are no rows.
                if len(result.description) != 2 or result.fetchmany(10) != sql_expected(table, rows):
                    return False
    except (sqlite3.Error, ValueError, MemoryError, OverflowError):
        return False
    return True
