"""Independent verifier: full enumeration over all interleavings via a
different decomposition (assign-then-permute over all 3^6-ish token orders),
plus explicit constraint checks on plan.json.

This deliberately does NOT import planner.py's solve loop; only the
instance loading is shared conceptually but re-implemented here.
"""
import itertools
import json

inst = json.load(open("routing-input.json", encoding="utf-8"))
nodes = inst["nodes"]
idx = {n: i for i, n in enumerate(nodes)}
T = inst["travel_minutes"]
cust = {c["id"]: c for c in inst["customers"]}
veh = inst["vehicles"]
names = sorted(cust)


def route(vi, seq):
    v = veh[vi]
    load = sum(cust[c]["demand"] for c in seq)
    if load > v["capacity"]:
        return None
    drive = 0
    t = v["departure"]
    prev = idx["DEPOT"]
    rows = []
    for c in seq:
        j = idx[c]
        drive += T[prev][j]
        arr = t + T[prev][j]
        st = max(arr, cust[c]["earliest"])
        if st > cust[c]["latest"]:
            return None
        dep = st + cust[c]["service"]
        rows.append((c, arr, st, dep))
        t = dep
        prev = j
    if seq:
        drive += T[prev][idx["DEPOT"]]
        ret = t + T[prev][idx["DEPOT"]]
    else:
        ret = t
    if ret > v["deadline"]:
        return None
    return load, drive, ret, rows


best = None
count = 0
feas = 0
# Independent scheme: every permutation of the multiset of tokens
# {A..F} x {1,2} split by vehicle label -> this covers all ordered
# pairs of disjoint sequences.  Enumerate as: choose the V1 sequence
# by walking permutations of names and cutting at each prefix position.
# Equivalent to subset+permutation but written via sorted permutations
# of an interleaved pattern, producing the same full space.
for p in itertools.permutations(names):
    for k in range(len(names) + 1):
        s1, s2 = p[:k], p[k:]
        count += 1
        r1 = route(0, s1)
        if r1 is None:
            continue
        r2 = route(1, s2)
        if r2 is None:
            continue
        feas += 1
        tot = r1[1] + r2[1]
        lr = max(r1[2], r2[2])
        key = (tot, lr, s1, s2)
        if best is None or key < best[0]:
            best = (key, r1, r2)

print("mode-A plans (perm+cut):", count, "feasible:", feas)
print("mode-A best key:", best[0][:2])
print("mode-A V1:", best[1][0], best[1][1], best[1][2], best[1][3])
print("mode-A V2:", best[2][0], best[2][1], best[2][2], best[2][3])

# Mode B: ordered pair of sequences over all subsets (independent loop order).
bestB = None
countB = 0
for r in range(7):
    for sub in itertools.combinations(names, r):
        rest = [c for c in names if c not in sub]
        for q1 in itertools.permutations(sub):
            for q2 in itertools.permutations(rest):
                countB += 1
                a = route(0, q1)
                if a is None:
                    continue
                b = route(1, q2)
                if b is None:
                    continue
                k = (a[1] + b[1], max(a[2], b[2]), q1, q2)
                if bestB is None or k < bestB[0]:
                    bestB = (k, a, b)
print("mode-B plans:", countB)
print("mode-B best key:", bestB[0][:2], bestB[0][2], bestB[0][3])

assert best[0] == bestB[0], "modes disagree!"

# --- verify the produced plan.json -------------------------------------
plan = json.load(open("plan.json", encoding="utf-8"))
assert [r["vehicle"] for r in plan["routes"]] == ["V1", "V2"]
seen = []
tdrive = 0
for ri, r in enumerate(plan["routes"]):
    v = veh[ri]
    assert r["vehicle"] == v["id"]
    load = sum(cust[s["customer"]]["demand"] for s in r["stops"])
    assert load == r["load"], ("load", r["vehicle"])
    assert load <= v["capacity"], ("capacity", r["vehicle"])
    prev = idx["DEPOT"]
    t = v["departure"]
    drive = 0
    for s in r["stops"]:
        c = cust[s["customer"]]
        j = idx[s["customer"]]
        assert s["arrival"] == t + T[prev][j], ("arrival", s)
        drive += T[prev][j]
        assert s["start"] == max(s["arrival"], c["earliest"]), ("start", s)
        assert s["start"] <= c["latest"], ("latest", s, c["latest"])
        assert s["departure"] == s["start"] + c["service"], ("departure", s)
        t = s["departure"]
        prev = j
        seen.append(s["customer"])
    if r["stops"]:
        drive += T[prev][idx["DEPOT"]]
        ret = t + T[prev][idx["DEPOT"]]
    else:
        ret = t
    assert drive == r["drive_minutes"], ("drive", r["vehicle"], drive, r["drive_minutes"])
    assert ret == r["return_minute"], ("return", r["vehicle"], ret, r["return_minute"])
    assert ret <= v["deadline"], ("deadline", r["vehicle"])
    tdrive += drive
assert sorted(seen) == names and len(seen) == len(set(seen)), ("coverage", seen)
assert plan["total_drive_minutes"] == tdrive, ("total", tdrive)
assert plan["latest_return_minute"] == max(r["return_minute"] for r in plan["routes"])
assert (tdrive, plan["latest_return_minute"]) == best[0][:2], "plan.json not optimal!"

# Report runner-up feasible solutions for the DISPATCH discussion.
allsol = {}
for r in range(7):
    for sub in itertools.combinations(names, r):
        rest = [c for c in names if c not in sub]
        for q1 in itertools.permutations(sub):
            for q2 in itertools.permutations(rest):
                a = route(0, q1)
                if a is None:
                    continue
                b = route(1, q2)
                if b is None:
                    continue
                allsol[(a[1] + b[1], max(a[2], b[2]), q1, q2)] = (a, b)
best_total = best[0][0]
with_total = sorted(k for k in allsol if k[0] == best_total)
print("number of feasible plans with minimal total drive", best_total, ":", len(with_total))
for k in with_total[:5]:
    print("  ", k, "returns", allsol[k][0][2], allsol[k][1][2])
print("ALL CHECKS PASSED")
