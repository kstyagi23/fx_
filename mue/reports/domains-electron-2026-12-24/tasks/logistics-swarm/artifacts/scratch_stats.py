import json
import sys
sys.path.insert(0, ".")
import planner

data = json.load(open("routing-input.json", encoding="utf-8"))
nodes = data["nodes"]; matrix = data["travel_minutes"]; v1, v2 = data["vehicles"]
index = {n: i for i, n in enumerate(nodes)}
cust = {}
for c in data["customers"]:
    cc = dict(c); cc["_index"] = index[c["id"]]; cust[c["id"]] = cc
ids = [c["id"] for c in data["customers"]]
from itertools import permutations
sols = []
for mask in range(1 << len(ids)):
    s1 = tuple(ids[i] for i in range(len(ids)) if mask & (1 << i))
    s2 = tuple(ids[i] for i in range(len(ids)) if not (mask & (1 << i)))
    for o1 in (permutations(s1) if s1 else [()]):
        r1 = planner.evaluate_order(v1, o1, matrix, cust) if o1 else planner._empty_route(v1, v1["departure"])
        if r1 is None: continue
        for o2 in (permutations(s2) if s2 else [()]):
            r2 = planner.evaluate_order(v2, o2, matrix, cust) if o2 else planner._empty_route(v2, v2["departure"])
            if r2 is None: continue
            sols.append(((r1["drive_minutes"] + r2["drive_minutes"], max(r1["return_minute"], r2["return_minute"]), o1, o2), r1["drive_minutes"], r2["drive_minutes"], r1["return_minute"], r2["return_minute"]))
sols.sort()
print("total feasible (assignment,order) pairs:", len(sols))
print("distinct (drive,latest_return) values:", len(set((s[0][0], s[0][1]) for s in sols)))
print("top 8:")
for s in sols[:8]:
    print(s)
