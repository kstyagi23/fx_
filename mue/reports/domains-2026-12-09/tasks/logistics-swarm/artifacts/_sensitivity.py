import itertools, json

raw = json.load(open("routing-input.json", encoding="utf-8"))
nodes, mat = raw["nodes"], raw["travel_minutes"]
ix = {n: i for i, n in enumerate(nodes)}
dep = ix["DEPOT"]
veh = raw["vehicles"]
cust = {c["id"]: c for c in raw["customers"]}
ids = [c["id"] for c in raw["customers"]]


def route(v, seq):
    t = v["departure"]; here = dep; d = 0; out = []
    if sum(cust[c]["demand"] for c in seq) > v["capacity"]:
        return None
    for c in seq:
        leg = mat[here][ix[c]]; d += leg; arr = t + leg
        st = max(arr, cust[c]["earliest"])
        if st > cust[c]["latest"]:
            return None
        t = st + cust[c]["service"]; out.append((c, arr, st, t)); here = ix[c]
    b = mat[here][dep] if seq else 0; d += b
    if t + b > v["deadline"]:
        return None
    return {"drive": d, "ret": t + b, "load": sum(cust[c]["demand"] for c in seq), "stops": out}


res = []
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
                res.append(((r1["drive"] + r2["drive"], max(r1["ret"], r2["ret"]), p1, p2), r1, r2))
res.sort(key=lambda x: x[0])

print("plans with total drive 99 (any latest_return):")
for t in res:
    if t[0][0] == 99:
        print("  ", t[0], "| V1 ret", t[1]["ret"], "load", t[1]["load"],
              "| V2 ret", t[2]["ret"], "load", t[2]["load"])

print()
print("best 5 tuples:", [t[0] for t in res[:5]])
print("count drive==99:", sum(1 for t in res if t[0][0] == 99))
print("count drive==100:", sum(1 for t in res if t[0][0] == 100))

print()
print("V1-alone feasible routes (drive, ret, seq, load):")
for k in range(7):
    for s in itertools.combinations(ids, k):
        for p in itertools.permutations(s):
            r = route(veh[0], p)
            if r:
                print("  ", r["drive"], r["ret"], p, r["load"])

print()
print("slack report for the optimal plan:")
p = json.load(open("plan.json", encoding="utf-8"))
for r, v in zip(p["routes"], veh):
    print(" ", v["id"], "deadline", v["deadline"], "return", r["return_minute"],
          "slack", v["deadline"] - r["return_minute"], "| cap", v["capacity"], "load", r["load"])
    for s in r["stops"]:
        c = cust[s["customer"]]
        print("    ", s["customer"], "window", (c["earliest"], c["latest"]),
              "start", s["start"], "wait", s["start"] - s["arrival"],
              "latest-slack", c["latest"] - s["start"], "finish", s["departure"])
