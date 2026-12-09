#!/usr/bin/env python3
"""Exact two-vehicle dispatch planner (standard library only).

Usage:
    python planner.py routing-input.json plan.json

Model (see SPEC.md):
  * Integer minutes after 08:00.
  * Directed travel matrix used verbatim.
  * Each customer visited exactly once by exactly one vehicle.
  * Each vehicle departs DEPOT at its own fixed departure minute (never delayed).
  * Route load = sum of assigned demand, must be <= capacity.
  * arrival  = previous departure + directed travel time
    start    = max(arrival, earliest)          (must be <= latest)
    departure= start + service
  * return   = last departure + travel to DEPOT  (must be <= deadline)
  * Empty routes allowed: zero load, zero drive, "return" at departure.

Objective, lexicographic (ordered):
  1. total driving minutes (both routes, depot legs included; no wait/service)
  2. latest vehicle return minute
  3. lexicographic customer sequence V1, then customer sequence V2

Global optimality is established by complete enumeration of the search space:
every assignment of each customer to one of the two vehicles combined with
every visit order on each vehicle (i.e. every ordered pair of disjoint
sequences whose union is all customers) is scored. Vehicle route cost is
separable given a fixed sequence, so each candidate is evaluated exactly.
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

    # Validate the matrix shape so a malformed file fails loudly instead of
    # silently producing a different problem.
    n = len(nodes)
    if len(travel) != n or any(len(row) != n for row in travel):
        raise ValueError("travel_minutes must be %dx%d" % (n, n))

    depot = index["DEPOT"]

    vehicles = []
    for v in data["vehicles"]:
        vehicles.append(
            {
                "id": v["id"],
                "capacity": v["capacity"],
                "departure": v["departure"],
                "deadline": v["deadline"],
            }
        )
    if len(vehicles) != 2:
        raise ValueError("this planner supports exactly two vehicles")

    customers = {}
    for c in data["customers"]:
        customers[c["id"]] = {
            "id": c["id"],
            "node": index[c["id"]],
            "demand": c["demand"],
            "earliest": c["earliest"],
            "latest": c["latest"],
            "service": c["service"],
        }
    if depot != 0:
        raise ValueError("DEPOT must be node 0 for this instance layout")

    return {
        "nodes": nodes,
        "travel": travel,
        "depot": depot,
        "vehicles": vehicles,
        "customers": customers,
    }


def evaluate_route(inst, vehicle, sequence):
    """Return (feasible, drive, return_minute, load, stops) for one route."""
    travel = inst["travel"]
    depot = inst["depot"]
    cust = inst["customers"]

    load = sum(cust[c]["demand"] for c in sequence)
    if load > vehicle["capacity"]:
        return False, 0, 0, load, []

    drive = 0
    clock = vehicle["departure"]
    prev = depot
    stops = []
    for name in sequence:
        node = cust[name]["node"]
        leg = travel[prev][node]
        drive += leg
        arrival = clock + leg
        start = max(arrival, cust[name]["earliest"])
        if start > cust[name]["latest"]:
            return False, drive, 0, load, []
        departure = start + cust[name]["service"]
        stops.append(
            {
                "customer": name,
                "arrival": arrival,
                "start": start,
                "departure": departure,
            }
        )
        clock = departure
        prev = node

    if sequence:
        back = travel[prev][depot]
        drive += back
        ret = clock + back
    else:
        # Empty route: zero load/drive and "return at departure".
        ret = vehicle["departure"]

    if ret > vehicle["deadline"]:
        return False, drive, ret, load, []

    return True, drive, ret, load, stops


def score(inst, seqs):
    """Score an ordered pair of sequences; None if infeasible."""
    results = []
    for vehicle, seq in zip(inst["vehicles"], seqs):
        ok, drive, ret, load, stops = evaluate_route(inst, vehicle, seq)
        if not ok:
            return None
        results.append(
            {
                "vehicle": vehicle["id"],
                "load": load,
                "drive_minutes": drive,
                "return_minute": ret,
                "stops": stops,
            }
        )
    total_drive = sum(r["drive_minutes"] for r in results)
    latest_return = max(r["return_minute"] for r in results)
    key = (total_drive, latest_return, tuple(seqs[0]), tuple(seqs[1]))
    return key, results, total_drive, latest_return


def solve(inst):
    names = [c for c in inst["customers"]]
    names_sorted = sorted(names)

    best = None
    evaluated = 0
    feasible = 0

    # Enumerate every ordered pair (seq1, seq2) of disjoint sequences covering
    # all customers. Done by generating all permutations of a shuffled token set
    # where the first block belongs to V1 and the rest to V2 -- simpler and
    # provably complete: iterate over subsets assigned to V1 and every ordering
    # inside each vehicle.
    for r in range(len(names_sorted) + 1):
        for v1_set in itertools.combinations(names_sorted, r):
            v1_names = list(v1_set)
            v2_names = [c for c in names_sorted if c not in v1_set]
            for perm1 in itertools.permutations(v1_names):
                # Prune: capacity check before ordering V2.
                if not prefeasible_capacity(inst, 0, perm1):
                    continue
                for perm2 in itertools.permutations(v2_names):
                    evaluated += 1
                    if not prefeasible_capacity(inst, 1, perm2):
                        continue
                    res = score(inst, (perm1, perm2))
                    if res is None:
                        continue
                    feasible += 1
                    key = res[0]
                    if best is None or key < best[0]:
                        best = (key, res)

    if best is None:
        raise RuntimeError("no feasible plan exists for this instance")

    key, res = best
    routes = res[1]
    return {
        "routes": routes,
        "total_drive_minutes": res[2],
        "latest_return_minute": res[3],
    }, {"evaluated": evaluated, "feasible": feasible}


def prefeasible_capacity(inst, vehicle_index, seq):
    capacity = inst["vehicles"][vehicle_index]["capacity"]
    cust = inst["customers"]
    return sum(cust[c]["demand"] for c in seq) <= capacity


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python planner.py INPUT.json OUTPUT.json\n")
        return 2
    inst = load_instance(argv[1])
    plan, stats = solve(inst)
    with open(argv[2], "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=2)
        fh.write("\n")
    sys.stderr.write(
        "enumerated %d ordered plans, %d feasible\n"
        % (stats["evaluated"], stats["feasible"])
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
