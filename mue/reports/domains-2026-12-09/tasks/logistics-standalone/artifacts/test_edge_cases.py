"""Edge-case tests for planner.py as a reusable CLI (no external packages).

Builds tiny synthetic instances in a temp dir and checks the planner's
output against hand-computed expectations, including empty routes and a
single-customer instance where one vehicle must stay empty.
"""
import json
import os
import subprocess
import sys
import tempfile

PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
PLANNER = os.path.join(HERE, "planner.py")


def run(inst):
    d = tempfile.mkdtemp()
    ip = os.path.join(d, "in.json")
    op = os.path.join(d, "out.json")
    with open(ip, "w", encoding="utf-8") as fh:
        json.dump(inst, fh)
    p = subprocess.run([PY, PLANNER, ip, op], capture_output=True, text=True)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)
    with open(op, encoding="utf-8") as fh:
        return json.load(fh)


def instance(nodes, rows, vehicles, customers):
    return {
        "nodes": nodes,
        "travel_minutes": rows,
        "vehicles": vehicles,
        "customers": customers,
    }


fails = 0


def check(label, cond, detail=""):
    global fails
    if cond:
        print("  PASS", label)
    else:
        fails += 1
        print("  FAIL", label, detail)


# 1) One customer, one vehicle must take it, the other is empty (zero drive).
nodes = ["DEPOT", "A"]
rows = [[0, 5], [5, 0]]
v = [
    {"id": "V1", "capacity": 5, "departure": 0, "deadline": 100},
    {"id": "V2", "capacity": 5, "departure": 7, "deadline": 100},
]
c = [{"id": "A", "demand": 1, "earliest": 0, "latest": 50, "service": 2}]
out = run(instance(nodes, rows, v, c))
print("case 1: single customer")
check("total drive 10", out["total_drive_minutes"] == 10, out["total_drive_minutes"])
check("V2 empty -> return at departure 7",
      out["routes"][1]["stops"] == [] and out["routes"][1]["return_minute"] == 7,
      out["routes"][1])
check("V1 route A", [s["customer"] for s in out["routes"][0]["stops"]] == ["A"])
# V1 departure 0 -> A arrival 5, return 5+2+5=12 ; latest return max(12,7)=12.

# 2) Two customers, capacity forces a split; window forces ordering.
nodes = ["DEPOT", "A", "B"]
rows = [[0, 3, 9], [4, 0, 6], [5, 7, 0]]
v = [
    {"id": "V1", "capacity": 1, "departure": 0, "deadline": 100},
    {"id": "V2", "capacity": 1, "departure": 0, "deadline": 100},
]
c = [
    {"id": "A", "demand": 1, "earliest": 0, "latest": 100, "service": 1},
    {"id": "B", "demand": 1, "earliest": 0, "latest": 100, "service": 1},
]
out = run(instance(nodes, rows, v, c))
print("case 2: capacity split")
check("split A/B across vehicles",
      sorted(s["customer"] for r in out["routes"] for s in r["stops"]) == ["A", "B"], out)
# cheapest: V1->A->DEPOT (0+3 + 4) =7 vs V1->B->DEPOT (9+5)=14
# so V1 takes A, V2 takes B.
check("V1 takes A", [s["customer"] for s in out["routes"][0]["stops"]] == ["A"], out)
check("V2 takes B", [s["customer"] for s in out["routes"][1]["stops"]] == ["B"], out)
check("drive = 7 + 14 = 21", out["total_drive_minutes"] == 21, out["total_drive_minutes"])

# 3) Infeasibility must be reported, not silently planned.
nodes = ["DEPOT", "A"]
rows = [[0, 5], [5, 0]]
v = [
    {"id": "V1", "capacity": 1, "departure": 0, "deadline": 5},
    {"id": "V2", "capacity": 1, "departure": 0, "deadline": 5},
]
c = [{"id": "A", "demand": 1, "earliest": 0, "latest": 100, "service": 1}]
print("case 3: infeasible instance")
d = tempfile.mkdtemp()
ip, op = os.path.join(d, "in.json"), os.path.join(d, "out.json")
with open(ip, "w", encoding="utf-8") as fh:
    json.dump(instance(nodes, rows, v, c), fh)
p = subprocess.run([PY, PLANNER, ip, op], capture_output=True, text=True)
check("nonzero exit", p.returncode != 0, p.returncode)
check("mentions feasibility", "feasible" in (p.stderr + p.stdout).lower(), p.stderr)

# 4) Bad usage.
print("case 4: usage")
p = subprocess.run([PY, PLANNER], capture_output=True, text=True)
check("nonzero exit on missing args", p.returncode != 0, p.returncode)

print("\nEDGE CASES:", "ALL PASS" if fails == 0 else "%d FAILURE(S)" % fails)
sys.exit(1 if fails else 0)
