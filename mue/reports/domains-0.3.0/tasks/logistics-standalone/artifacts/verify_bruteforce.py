import json, itertools

d = json.load(open("routing-input.json"))
nodes = d["nodes"]; ix = {n: i for i, n in enumerate(nodes)}
T = d["travel_minutes"]
V = d["vehicles"]
C = {c["id"]: c for c in d["customers"]}
ids = list(C)


def route(v, seq):
    """Return (feasible, drive, ret, starts) recomputed independently."""
    cur = "DEPOT"; clock = v["departure"]; drive = 0; load = 0; rec = []
    for c in seq:
        drive += T[ix[cur]][ix[c]]
        arr = clock + T[ix[cur]][ix[c]]
        s = arr if arr > C[c]["earliest"] else C[c]["earliest"]
        if s > C[c]["latest"]:
            return (False,)
        load += C[c]["demand"]
        if load > v["capacity"]:
            return (False,)
        clock = s + C[c]["service"]
        rec.append((c, arr, s, clock))
        cur = c
    drive += T[ix[cur]][ix["DEPOT"]]
    ret = clock + T[ix[cur]][ix["DEPOT"]]
    if ret > v["deadline"]:
        return (False,)
    return (True, drive, ret, load, rec)


rows = []
for k in range(len(ids) + 1):
    for sub in itertools.combinations(ids, k):
        other = tuple(c for c in ids if c not in sub)
        for p1 in itertools.permutations(other):
            r1 = route(V[0], p1)
            if not r1[0]:
                continue
            for p2 in itertools.permutations(sub):
                r2 = route(V[1], p2)
                if not r2[0]:
                    continue
                rows.append(((r1[1] + r2[1], max(r1[2], r2[2]), p1, p2), r1, r2))

rows.sort(key=lambda x: x[0])
best = rows[0]
print("feasible schedules:", len(rows))
print("all distinct customer orders covered:", len(rows) == len(
    {(k[:1] + (k[2], k[3])) for k in [r[0] for r in rows]}))
print("best key:", best[0])
bestd = best[0][0]; bestl = best[0][1]
d99 = [r for r in rows if r[0][0] == bestd]
print("min drive:", bestd, "count schedules with min drive:", len(d99))
print("min latest over min-drive:", min(r[0][1] for r in d99))
print("count with (drive,latest) optimal:", len([r for r in d99 if r[0][1] == bestl]))
print("runner-up drive values:", sorted({r[0][0] for r in rows})[:6])
print("optimal route detail:", json.dumps({"V1": [best[1][1], best[1][2], best[1][3], best[1][4]],
                                           "V2": [best[2][1], best[2][2], best[2][3], best[2][4]]}))
print("V2 departure empty check unused; V1 dep", V[0]["departure"], "V2 dep", V[1]["departure"])
# capacity/feasibility sanity for optimal
print("sum demand:", sum(c["demand"] for c in C.values()),
      "capacities:", V[0]["capacity"], V[1]["capacity"])
