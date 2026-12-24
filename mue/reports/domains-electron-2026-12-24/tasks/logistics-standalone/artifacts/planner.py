#!/usr/bin/env python3
"""Exhaustive two-vehicle dispatch planner (standard library only).

Usage:
    python planner.py routing-input.json plan.json

Finds the globally optimal feasible schedule under the ordered objectives in
SPEC.md by enumerating every assignment of customers to the two vehicles and
every visit order within each route (for n customers this is n! * 2^(n-1)
route pairs; n=6 -> 5040 pairs).
"""

import itertools
import json
import sys


def build_route(vehicle, order, ctx):
    """Simulate one fixed visit order. Returns (route_dict, drive, return) or None."""
    node_idx = ctx["node_index"]
    travel = ctx["travel"]
    customers = ctx["customers"]
    depot = node_idx["DEPOT"]

    load = 0
    for cid in order:
        load += customers[cid]["demand"]
        if load > vehicle["capacity"]:
            return None

    time = vehicle["departure"]
    prev = depot
    drive = 0
    stops = []
    for cid in order:
        cust = customers[cid]
        j = node_idx[cid]
        leg = travel[prev][j]
        drive += leg
        arrival = time + leg
        start = max(arrival, cust["earliest"])
        if start > cust["latest"]:
            return None
        departure = start + cust["service"]
        stops.append(
            {
                "customer": cid,
                "arrival": arrival,
                "start": start,
                "departure": departure,
            }
        )
        time = departure
        prev = j

    if order:
        back = travel[prev][depot]
        drive += back
        return_minute = time + back
    else:
        return_minute = vehicle["departure"]

    if return_minute > vehicle["deadline"]:
        return None

    route = {
        "vehicle": vehicle["id"],
        "load": load,
        "drive_minutes": drive,
        "return_minute": return_minute,
        "stops": stops,
    }
    return route


def solve(data):
    nodes = data["nodes"]
    node_index = {name: i for i, name in enumerate(nodes)}
    travel = data["travel_minutes"]
    customers = {c["id"]: c for c in data["customers"]}
    vehicles = data["vehicles"]
    if len(vehicles) != 2:
        raise ValueError("planner expects exactly two vehicles")
    v1, v2 = vehicles
    cust_ids = [c["id"] for c in data["customers"]]
    n = len(cust_ids)

    ctx = {
        "node_index": node_index,
        "travel": travel,
        "customers": customers,
    }

    best_key = None
    best_routes = None
    feasible_pairs = 0

    for mask in range(1 << n):
        v1_ids = [cust_ids[i] for i in range(n) if mask & (1 << i)]
        v2_ids = [cust_ids[i] for i in range(n) if not mask & (1 << i)]

        if sum(customers[c]["demand"] for c in v1_ids) > v1["capacity"]:
            continue
        if sum(customers[c]["demand"] for c in v2_ids) > v2["capacity"]:
            continue

        for order1 in itertools.permutations(v1_ids):
            r1 = build_route(v1, order1, ctx)
            if r1 is None:
                continue
            for order2 in itertools.permutations(v2_ids):
                r2 = build_route(v2, order2, ctx)
                if r2 is None:
                    continue
                feasible_pairs += 1
                total_drive = r1["drive_minutes"] + r2["drive_minutes"]
                latest_return = max(r1["return_minute"], r2["return_minute"])
                key = (total_drive, latest_return, order1, order2)
                if best_key is None or key < best_key:
                    best_key = key
                    best_routes = (r1, r2)

    if best_routes is None:
        raise ValueError("no feasible schedule exists")

    r1, r2 = best_routes
    total_drive = r1["drive_minutes"] + r2["drive_minutes"]
    latest_return = max(r1["return_minute"], r2["return_minute"])
    plan = {
        "routes": [r1, r2],
        "total_drive_minutes": total_drive,
        "latest_return_minute": latest_return,
    }
    return plan, feasible_pairs


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python planner.py routing-input.json plan.json\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as f:
        data = json.load(f)
    plan, feasible_pairs = solve(data)
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2)
        f.write("\n")
    sys.stderr.write(
        "optimal plan written to %s (%d feasible route pairs evaluated)\n"
        % (argv[2], feasible_pairs)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
