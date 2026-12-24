import itertools, json, sys
sys.path.insert(0, ".")
import planner as P

with open("routing-input.json", "r", encoding="utf-8") as f:
    data = json.load(f)
nodes = data["nodes"]; dist = data["travel_minutes"]
v1, v2 = sorted(data["vehicles"], key=lambda v: v["id"])
customers = {}
for c in data["customers"]:
    cc = dict(c); cc["_index"] = nodes.index(c["id"]); customers[c["id"]] = cc
ids = [c["id"] for c in data["customers"]]
cap = {v["id"]: v["capacity"] for v in data["vehicles"]}

def best(subset, veh):
    if not subset:
        return (0, veh["departure"], ())
    bb = None
    for perm in itertools.permutations(sorted(subset)):
        r = P.evaluate_order(veh, perm, dist, customers)
        if r is not None:
            key = (r["drive_minutes"], r["return_minute"], perm)
            if bb is None or key < bb: bb = key
    return bb

rows = []
for mask in range(1 << len(ids)):
    s1 = [ids[i] for i in range(len(ids)) if mask & (1 << i)]
    s2 = [ids[i] for i in range(len(ids)) if not mask & (1 << i)]
    if sum(customers[c]["demand"] for c in s1) > v1["capacity"]: continue
    if sum(customers[c]["demand"] for c in s2) > v2["capacity"]: continue
    b1 = best(s1, v1); b2 = best(s2, v2)
    if b1 and b2:
        rows.append((b1[0] + b2[0], max(b1[1], b2[1]), "".join(b1[2]), "".join(b2[2])))
rows.sort()
for r in rows:
    print(r)
