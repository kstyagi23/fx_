#!/usr/bin/env python3
"""Exact two-vehicle dispatch planner (standard library only).

Usage:
    python planner.py routing-input.json plan.json

Objective (ordered lexicographic tuple, minimized):
    1. total driving minutes (both routes, incl. depot legs; no wait/service);
    2. latest vehicle return minute;
    3. lexicographic customer sequence for V1, then for V2.

Method: exhaustive enumeration over every assignment of customers to the two
vehicles (respecting load capacity) and every visit order per vehicle.
For a fixed assignment and order the schedule is fully determined (no
voluntary delaying), so this enumerates the whole feasible space and is
therefore globally optimal.  Complexity is O(n! * (k+1)) for n customers
(each customer ordered sequence with one split point), trivial for small n.
"""

import json
import sys
from itertools import permutations


def _empty_route(vehicle, depart):
    return {
        "vehicle": vehicle["id"],
        "load": 0,
        "drive_minutes": 0,
        "return_minute": depart,
        "stops": [],
    }


def evaluate_order(vehicle, order, dist, customers):
    """Simulate one vehicle visiting `order`. Return route dict or None if infeasible.

    `dist` maps node index -> node index -> minutes; `customers` maps id -> spec.
    """
    t = vehicle["departure"]
    prev = 0  # DEPOT index
    load = 0
    drive = 0
    stops = []
    for cid in order:
        c = customers[cid]
        idx = c["_index"]
        leg = dist[prev][idx]
        arrival = t + leg
        drive += leg
        start = max(arrival, c["earliest"])
        if start > c["latest"]:
            return None
        departure = start + c["service"]
        stops.append({
            "customer": cid,
            "arrival": arrival,
            "start": start,
            "departure": departure,
        })
        load += c["demand"]
        t = departure
        prev = idx
    back = dist[prev][0]
    ret = t + back
    if ret > vehicle["deadline"]:
        return None
    drive += back
    if load > vehicle["capacity"]:
        return None
    return {
        "vehicle": vehicle["id"],
        "load": load,
        "drive_minutes": drive,
        "return_minute": ret,
        "stops": stops,
    }


def solve(data):
    nodes = data["nodes"]
    matrix = data["travel_minutes"]
    vehicles = data["vehicles"]
    if len(vehicles) != 2:
        raise ValueError("this planner expects exactly two vehicles")
    # Routes are reported and tie-broken in vehicle-id order (V1 then V2).
    v1, v2 = sorted(vehicles, key=lambda v: v["id"])
    index = {name: i for i, name in enumerate(nodes)}
    customers = {}
    for c in data["customers"]:
        cc = dict(c)
        cc["_index"] = index[c["id"]]
        customers[c["id"]] = cc
    ids = [c["id"] for c in data["customers"]]

    # Per-vehicle best route for a given customer subset (smallest sequence wins
    # because objective 3 is lexicographic and objectives 1/2 for a subset are
    # only compared globally; we keep the whole feasible set per subset).
    def feasible_routes(vehicle, subset):
        out = []
        if not subset:
            out.append(_empty_route(vehicle, vehicle["departure"]))
            return out
        if sum(customers[c]["demand"] for c in subset) > vehicle["capacity"]:
            return out
        for order in permutations(subset):
            r = evaluate_order(vehicle, order, matrix, customers)
            if r is not None:
                out.append(r)
        return out

    best_key = None
    best = None
    n = len(ids)
    for mask in range(1 << n):
        sub1 = tuple(ids[i] for i in range(n) if mask & (1 << i))
        sub2 = tuple(ids[i] for i in range(n) if not (mask & (1 << i)))
        r1s = feasible_routes(v1, sub1)
        if not r1s:
            continue
        r2s = feasible_routes(v2, sub2)
        if not r2s:
            continue
        for r1 in r1s:
            for r2 in r2s:
                key = (
                    r1["drive_minutes"] + r2["drive_minutes"],
                    max(r1["return_minute"], r2["return_minute"]),
                    tuple(s["customer"] for s in r1["stops"]),
                    tuple(s["customer"] for s in r2["stops"]),
                )
                if best_key is None or key < best_key:
                    best_key = key
                    best = (r1, r2)
    if best is None:
        raise ValueError("no feasible plan exists")
    r1, r2 = best
    plan = {
        "routes": [r1, r2],
        "total_drive_minutes": r1["drive_minutes"] + r2["drive_minutes"],
        "latest_return_minute": max(r1["return_minute"], r2["return_minute"]),
    }
    return plan


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python planner.py routing-input.json plan.json\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as f:
        data = json.load(f)
    plan = solve(data)
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
