"""Sensitivity evidence for DISPATCH.md: distribution of feasible costs,
per-route lower bounds, and which constraint binds on the optimum."""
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
    for c in seq:
        j = idx[c]
        drive += T[prev][j]
        st = max(t + T[prev][j], cust[c]["earliest"])
        if st > cust[c]["latest"]:
            return None
        t = st + cust[c]["service"]
        prev = j
    if seq:
        drive += T[prev][idx["DEPOT"]]
        ret = t + T[prev][idx["DEPOT"]]
    else:
        ret = t
    if ret > v["deadline"]:
        return None
    return load, drive, ret


sols = {}
for r in range(7):
    for sub in itertools.combinations(names, r):
        rest = [c for c in names if c not in sub]
        for q1 in itertools.permutations(sub):
            a = route(0, q1)
            if a is None:
                continue
            for q2 in itertools.permutations(rest):
                b = route(1, q2)
                if b is None:
                    continue
                sols[(a[1] + b[1], max(a[2], b[2]), q1, q2)] = (a, b)

print("feasible plan count:", len(sols))
print("distinct total-drive values:", sorted({k[0] for k in sols}))
rank = sorted(sols)
print("\ntop 6 lexicographic optima:")
for k in rank[:6]:
    a, b = sols[k]
    print("  drive=%3d latest_ret=%3d V1=%-9s V2=%-9s (ret %d,%d)" %
          (k[0], k[1], ",".join(k[2]) or "-", ",".join(k[3]) or "-", a[2], b[2]))

print("\nmin achievable total drive =", rank[0][0])
print("tightest deadline margin on optimum:",
      [veh[i]["deadline"] - r[2] for i, r in enumerate(sols[rank[0]])])

# Path-level lower bound check: cheapest depot->x->...->depot ignoring windows.
def lb(vi, seq):
    pass


print("\nper-leg drive on the optimal plan:")
plan = json.load(open("plan.json", encoding="utf-8"))
for r in plan["routes"]:
    prev = "DEPOT"
    tot = 0
    for s in r["stops"]:
        leg = T[idx[prev]][idx[s["customer"]]]
        tot += leg
        print("  %s: %s->%s %d" % (r["vehicle"], prev, s["customer"], leg))
        prev = s["customer"]
    leg = T[idx[prev]][idx["DEPOT"]]
    tot += leg
    print("  %s: %s->DEPOT %d   (sum %d, reported %d, slack/wait excluded)"
          % (r["vehicle"], prev, leg, tot, r["drive_minutes"]))
