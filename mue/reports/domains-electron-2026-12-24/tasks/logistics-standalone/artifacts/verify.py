#!/usr/bin/env python3
"""Independent verification: re-check plan.json against SPEC rules and re-solve
exhaustively via a different enumeration (all 6! permutations x 7 split points)."""

import itertools
import json
import sys

data = json.load(open("routing-input.json"))
plan = json.load(open("plan.json"))

nodes = data["nodes"]
idx = {n: i for i, n in enumerate(nodes)}
T = data["travel_minutes"]
cust = {c["id"]: c for c in data["customers"]}
v1, v2 = data["vehicles"]


def check_route(veh, route):
    assert route["vehicle"] == veh["id"]
    t = veh["departure"]
    prev = idx["DEPOT"]
    load = 0
    drive = 0
    for s in route["stops"]:
        c = cust[s["customer"]]
        j = idx[s["customer"]]
        leg = T[prev][j]
        drive += leg
        arr = t + leg
        start = max(arr, c["earliest"])
        assert s["arrival"] == arr, (s, arr)
        assert s["start"] == start, (s, start)
        assert start <= c["latest"], ("late", s)
        dep = start + c["service"]
        assert s["departure"] == dep
        load += c["demand"]
        t = dep
        prev = j
    if route["stops"]:
        leg = T[prev][idx["DEPOT"]]
        drive += leg
        ret = t + leg
    else:
        ret = veh["departure"]
    assert route["load"] == load, (route["load"], load)
    assert load <= veh["capacity"], ("capacity", load)
    assert route["drive_minutes"] == drive, (route["drive_minutes"], drive)
    assert route["return_minute"] == ret, (route["return_minute"], ret)
    assert ret <= veh["deadline"], ("deadline", ret)
    return [s["customer"] for s in route["stops"]]


seq1 = check_route(v1, plan["routes"][0])
seq2 = check_route(v2, plan["routes"][1])
visited = sorted(seq1 + seq2)
assert visited == sorted(cust), visited
assert plan["total_drive_minutes"] == plan["routes"][0]["drive_minutes"] + plan["routes"][1]["drive_minutes"]
assert plan["latest_return_minute"] == max(plan["routes"][0]["return_minute"], plan["routes"][1]["return_minute"])
print("plan.json constraint re-check: OK", seq1, seq2)


def eval_route(veh, order):
    t = veh["departure"]
    prev = idx["DEPOT"]
    load = 0
    drive = 0
    for cid in order:
        c = cust[cid]
        j = idx[cid]
        load += c["demand"]
        if load > veh["capacity"]:
            return None
        leg = T[prev][j]
        drive += leg
        arr = t + leg
        start = max(arr, c["earliest"])
        if start > c["latest"]:
            return None
        t = start + c["service"]
        prev = j
    if order:
        leg = T[prev][idx["DEPOT"]]
        drive += leg
        ret = t + leg
    else:
        ret = veh["departure"]
    if ret > veh["deadline"]:
        return None
    return (drive, ret)


ids = [c["id"] for c in data["customers"]]
sol = []
for perm in itertools.permutations(ids):
    for k in range(len(ids) + 1):
        o1, o2 = perm[:k], perm[k:]
        r1 = eval_route(v1, o1)
        if r1 is None:
            continue
        r2 = eval_route(v2, o2)
        if r2 is None:
            continue
        sol.append(((r1[0] + r2[0], max(r1[1], r2[1]), o1, o2), (r1, r2)))

sol.sort(key=lambda x: x[0])
print("total feasible ordered route pairs:", len(sol))
best = sol[0][0]
print("optimal objective:", best)
print("number of pairs achieving min (drive, latest_return):", sum(1 for s in sol if s[0][:2] == best[:2]))
for key, val in sol[:5]:
    print(" cand:", key, "drive/ret V1/V2:", val)
# check plan objective equals best
plan_key = (plan["total_drive_minutes"], plan["latest_return_minute"], tuple(seq1), tuple(seq2))
print("plan key:", plan_key)
assert plan_key == best, (plan_key, best)
print("independent exhaustive optimum matches plan.json")
