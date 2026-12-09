"""Independent cross-check of plan.json: full brute force, no pruning, plus
report of all optimal ties.  Not a deliverable."""
import itertools, json, sys

raw = json.load(open("routing-input.json", encoding="utf-8"))
nodes, mat = raw["nodes"], raw["travel_minutes"]
ix = {n: i for i, n in enumerate(nodes)}
dep = ix["DEPOT"]
veh = raw["vehicles"]
cust = {c["id"]: c for c in raw["customers"]}
ids = [c["id"] for c in raw["customers"]]


def route(v, seq):
    t = v["departure"]; here = dep; drive = 0; out = []
    load = sum(cust[c]["demand"] for c in seq)
    if load > v["capacity"]:
        return None
    for c in seq:
        leg = mat[here][ix[c]]
        drive += leg
        arr = t + leg
        st = max(arr, cust[c]["earliest"])
        if st > cust[c]["latest"]:
            return None
        dp = st + cust[c]["service"]
        out.append((c, arr, st, dp))
        t = dp; here = ix[c]
    back = mat[here][dep] if seq else 0
    drive += back; ret = t + back
    if ret > v["deadline"]:
        return None
    return {"v": v["id"], "load": load, "drive": drive, "ret": ret, "stops": out}


feasible = 0
allplans = []
for k in range(7):
    for s1 in itertools.combinations(ids, k):
        rest = [c for c in ids if c not in s1]
        for p1 in itertools.permutations(s1):
            r1 = route(veh[0], p1)
            if r1 is None:
                continue
            for p2 in itertools.permutations(rest):
                r2 = route(veh[1], p2)
                if r2 is None:
                    continue
                feasible += 1
                allplans.append(((r1["drive"] + r2["drive"], max(r1["ret"], r2["ret"]),
                                  tuple(p1), tuple(p2)), r1, r2))

allplans.sort(key=lambda x: x[0])
print("total feasible ordered partitions:", feasible)
print("best tuple:", allplans[0][0])
best_t = allplans[0][0]
ties = [p for p in allplans if p[0] == best_t]
print("plans achieving identical best tuple:", len(ties))
print("plans tied on (drive, latest_return):",
      sum(1 for p in allplans if p[0][:2] == best_t[:2]))
for t in ties:
    print("  ", t[0])
r1, r2 = ties[0][1], ties[0][2]
plan = json.load(open("plan.json", encoding="utf-8"))
got = ((plan["total_drive_minutes"], plan["latest_return_minute"],
        tuple(s["customer"] for s in plan["routes"][0]["stops"]),
        tuple(s["customer"] for s in plan["routes"][1]["stops"])))
print("plan.json tuple:", got, "MATCH" if got == best_t else "MISMATCH")

# also: what does the second-best distinct (drive, ret) pair look like?
distinct = sorted({p[0][:2] for p in allplans})
print("distinct (drive, latest_return) frontier, first 5:", distinct[:5])
