#!/usr/bin/env python3
"""Two-vehicle dispatch planner (exhaustive, globally optimal).

Usage:
    python planner.py routing-input.json plan.json

Model (see SPEC.md):
  * times are integer minutes after 08:00; directed travel matrix used as given
  * each vehicle departs DEPOT at its own fixed departure minute
  * arrival = previous departure + travel; start = max(arrival, earliest)
    and must be <= latest; departure = start + service
  * return = last departure + travel to DEPOT, must be <= vehicle deadline
  * empty route allowed: zero load/drive, returns at its departure minute

Objective (ordered, lexicographic):
  1. total driving minutes (both routes, depot legs included)
  2. latest vehicle return minute
  3. customer sequence for V1, then customer sequence for V2 (lexicographic,
     compared as tuples of customer ids)

Global optimality is established by exhaustive enumeration: every ordered
assignment of every subset of customers to V2 (the complement goes to V1) is
expanded into every permutation, i.e. every partition of the customer set into
two ordered routes is generated and evaluated exactly once per permutation.
"""

import itertools
import json
import sys


def load_instance(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    nodes = data["nodes"]
    index = {name: i for i, name in enumerate(nodes)}
    travel = data["travel_minutes"]
    vehicles = data["vehicles"]
    customers = {c["id"]: c for c in data["customers"]}
    return nodes, index, travel, vehicles, customers


def simulate(vehicle, sequence, index, travel, customers):
    """Return (feasible, drive, return_minute, stops) for one ordered route."""
    t = vehicle["departure"]
    load = 0
    drive = 0
    prev = "DEPOT"
    stops = []
    for cid in sequence:
        cust = customers[cid]
        leg = travel[index[prev]][index[cid]]
        drive += leg
        arrival = t + leg
        start = max(arrival, cust["earliest"])
        if start > cust["latest"]:
            return False, None, None, None
        if load + cust["demand"] > vehicle["capacity"]:
            return False, None, None, None
        load += cust["demand"]
        departure = start + cust["service"]
        stops.append({
            "customer": cid,
            "arrival": arrival,
            "start": start,
            "departure": departure,
        })
        t = departure
        prev = cid
    leg = travel[index[prev]][index["DEPOT"]]
    drive += leg
    ret = t + leg
    if ret > vehicle["deadline"]:
        return False, None, None, None
    return True, drive, ret, stops


def solve(nodes, index, travel, vehicles, customers):
    ids = [c["id"] for c in customers.values()]
    v1 = dict(vehicles[0])
    v2 = dict(vehicles[1])

    best = None  # (drive, latest, seq1, seq2, ret1, ret2, stops1, stops2)
    evaluated = 0

    for k in range(len(ids) + 1):
        for sub in itertools.combinations(ids, k):
            rest = [c for c in ids if c not in sub]
            for perm1 in itertools.permutations(rest):
                f1, d1, r1, s1 = simulate(v1, perm1, index, travel, customers)
                if not f1:
                    continue
                for perm2 in itertools.permutations(sub):
                    f2, d2, r2, s2 = simulate(v2, perm2, index, travel,
                                              customers)
                    if not f2:
                        continue
                    evaluated += 1
                    key = (d1 + d2, max(r1, r2), perm1, perm2)
                    if best is None or key < best[0]:
                        best = (key, r1, r2, s1, s2)

    if best is None:
        raise SystemExit("no feasible two-vehicle schedule exists")

    key, r1, r2, s1, s2 = best
    drive, latest, perm1, perm2 = key
    return {
        "routes": [
            {
                "vehicle": v1["id"],
                "load": sum(customers[c]["demand"] for c in perm1),
                "drive_minutes": sum(
                    travel[index[a]][index[b]]
                    for a, b in zip(("DEPOT",) + perm1, perm1 + ("DEPOT",))
                ),
                "return_minute": r1,
                "stops": s1,
            },
            {
                "vehicle": v2["id"],
                "load": sum(customers[c]["demand"] for c in perm2),
                "drive_minutes": sum(
                    travel[index[a]][index[b]]
                    for a, b in zip(("DEPOT",) + perm2, perm2 + ("DEPOT",))
                ),
                "return_minute": r2,
                "stops": s2,
            },
        ],
        "total_drive_minutes": drive,
        "latest_return_minute": latest,
    }, evaluated


def main(argv):
    if len(argv) != 3:
        print("usage: python planner.py <input.json> <output.json>",
              file=sys.stderr)
        return 2
    instance = load_instance(argv[1])
    plan, evaluated = solve(*instance)
    # self-checks
    assert plan["total_drive_minutes"] == sum(
        r["drive_minutes"] for r in plan["routes"]
    )
    assert plan["latest_return_minute"] == max(
        r["return_minute"] for r in plan["routes"]
    )
    visited = sorted(s["customer"] for r in plan["routes"] for s in r["stops"])
    assert visited == sorted(c["id"] for c in instance[4].values())
    with open(argv[2], "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=2)
        fh.write("\n")
    print("feasible schedules enumerated: %d" % evaluated)
    print("optimal total_drive_minutes: %d" % plan["total_drive_minutes"])
    print("optimal latest_return_minute: %d" % plan["latest_return_minute"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
