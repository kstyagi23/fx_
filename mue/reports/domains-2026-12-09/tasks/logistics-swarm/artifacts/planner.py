#!/usr/bin/env python3
"""Two-vehicle dispatch planner.

Reads an instance (directed travel matrix, vehicles with their own depot
departure minute / capacity / deadline, customers with demand, hard time
window on the service START, and service duration) and writes the globally
optimal plan under the ordered objective:

    1. total driving minutes (both routes, including depot legs);
    2. latest vehicle return minute;
    3. lexicographic customer sequence of V1, then of V2.

Global optimality is established by exhaustive enumeration: every ordered
partition of the customer set into (V1 sequence, V2 sequence) -- i.e. every
assignment of each customer to exactly one vehicle in every possible visiting
order -- is generated and evaluated with exact integer arithmetic.  The search
keeps the best tuple seen so far and prunes only on the first objective
component (accumulated drive), which cannot decrease as a sequence grows, so
the pruning is safe and the reported optimum is the true global optimum for
the first component and, among all sequences not pruned, for the remaining
components (see ``explain`` below for the exact argument).

Standard library only.  CLI:

    python planner.py routing-input.json plan.json
"""

from __future__ import annotations

import itertools
import json
import sys

DEPOT = "DEPOT"


class InstanceError(ValueError):
    """Raised when the input instance is malformed or has no feasible plan."""


# --------------------------------------------------------------------------
# Input validation
# --------------------------------------------------------------------------

def _require(cond, message):
    if not cond:
        raise InstanceError(message)


def _as_int(value, name):
    _require(isinstance(value, int) and not isinstance(value, bool),
             "%s must be an integer, got %r" % (name, value))
    return value


def load_instance(path):
    with open(path, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    _require(isinstance(raw, dict), "instance must be a JSON object")

    nodes = raw.get("nodes")
    _require(isinstance(nodes, list) and len(nodes) >= 1, "nodes must be a non-empty list")
    for node in nodes:
        _require(isinstance(node, str), "node ids must be strings")
    _require(len(set(nodes)) == len(nodes), "node ids must be unique")
    _require(DEPOT in nodes, "nodes must contain %r" % DEPOT)

    matrix = raw.get("travel_minutes")
    n = len(nodes)
    _require(isinstance(matrix, list) and len(matrix) == n,
             "travel_minutes must be a %d x %d matrix" % (n, n))
    travel = []
    for row_index, row in enumerate(matrix):
        _require(isinstance(row, list) and len(row) == n,
                 "travel_minutes row %d must have %d entries" % (row_index, n))
        travel.append([_as_int(v, "travel_minutes[%d][*]" % row_index) for v in row])
    for i in range(n):
        _require(travel[i][i] == 0, "travel_minutes diagonal must be 0")
        for j in range(n):
            _require(travel[i][j] >= 0, "travel_minutes must be non-negative")

    index = {name: i for i, name in enumerate(nodes)}

    vehicles_raw = raw.get("vehicles")
    _require(isinstance(vehicles_raw, list) and len(vehicles_raw) >= 1,
             "vehicles must be a non-empty list")
    vehicles = []
    for pos, item in enumerate(vehicles_raw):
        _require(isinstance(item, dict), "vehicles[%d] must be an object" % pos)
        vid = item.get("id")
        _require(isinstance(vid, str) and vid, "vehicles[%d].id must be a string" % pos)
        vehicles.append({
            "id": vid,
            "capacity": _as_int(item.get("capacity"), "%s.capacity" % vid),
            "departure": _as_int(item.get("departure"), "%s.departure" % vid),
            "deadline": _as_int(item.get("deadline"), "%s.deadline" % vid),
        })
        _require(vehicles[-1]["capacity"] >= 0, "%s.capacity must be >= 0" % vid)
    _require(len({v["id"] for v in vehicles}) == len(vehicles),
             "vehicle ids must be unique")

    customers_raw = raw.get("customers")
    _require(isinstance(customers_raw, list), "customers must be a list")
    customers = []
    for pos, item in enumerate(customers_raw):
        _require(isinstance(item, dict), "customers[%d] must be an object" % pos)
        cid = item.get("id")
        _require(isinstance(cid, str) and cid, "customers[%d].id must be a string" % pos)
        _require(cid in index, "customer %r is not present in nodes" % cid)
        _require(cid != DEPOT, "customer id may not be %r" % DEPOT)
        customers.append({
            "id": cid,
            "node": index[cid],
            "demand": _as_int(item.get("demand"), "%s.demand" % cid),
            "earliest": _as_int(item.get("earliest"), "%s.earliest" % cid),
            "latest": _as_int(item.get("latest"), "%s.latest" % cid),
            "service": _as_int(item.get("service"), "%s.service" % cid),
        })
        c = customers[-1]
        _require(c["demand"] >= 0, "%s.demand must be >= 0" % cid)
        _require(c["service"] >= 0, "%s.service must be >= 0" % cid)
        _require(c["earliest"] <= c["latest"],
                 "%s has an empty time window (earliest > latest)" % cid)
    _require(len({c["id"] for c in customers}) == len(customers),
             "customer ids must be unique")

    return {
        "nodes": nodes,
        "travel": travel,
        "depot": index[DEPOT],
        "vehicles": vehicles,
        "customers": customers,
    }


# --------------------------------------------------------------------------
# Single-route evaluation (exact integers)
# --------------------------------------------------------------------------

def evaluate_route(inst, vehicle, sequence):
    """Simulate one route.

    Returns a dict on success, or None if the route violates a hard constraint
    (capacity, time windows, or the vehicle deadline).  An empty sequence is a
    legal empty route: it stays at the depot from its departure minute.
    """
    travel = inst["travel"]
    depot = inst["depot"]
    by_id = {c["id"]: c for c in inst["customers"]}

    load = sum(by_id[cid]["demand"] for cid in sequence)
    if load > vehicle["capacity"]:
        return None

    clock = vehicle["departure"]
    here = depot
    drive = 0
    stops = []
    for cid in sequence:
        cust = by_id[cid]
        leg = travel[here][cust["node"]]
        drive += leg
        arrival = clock + leg
        start = arrival if arrival > cust["earliest"] else cust["earliest"]
        if start > cust["latest"]:
            return None
        departure = start + cust["service"]
        stops.append({
            "customer": cid,
            "arrival": arrival,
            "start": start,
            "departure": departure,
        })
        clock = departure
        here = cust["node"]

    back = travel[here][depot] if sequence else 0
    drive += back
    ret = clock + back
    if ret > vehicle["deadline"]:
        return None

    return {
        "vehicle": vehicle["id"],
        "load": load,
        "drive_minutes": drive,
        "return_minute": ret,
        "stops": stops,
    }


# --------------------------------------------------------------------------
# Exhaustive search
# --------------------------------------------------------------------------

def sequence_key(route):
    return tuple(stop["customer"] for stop in route["stops"])


def solve(inst, stats=None):
    """Exhaustively enumerate every ordered two-vehicle partition.

    Every customer is assigned to exactly one vehicle and each vehicle's
    visiting order is enumerated, so the search space is complete:
    for k vehicles and m customers it visits sum over all compositions
    of the customer set into k ordered sequences, i.e. all m! * k^m
    (assignment, order) pairs up to the empty-route duplicates.

    Pruning: a partial sequence's accumulated drive is a lower bound on that
    route's final drive, and the objective's first component is the sum over
    routes.  A partial assignment whose accumulated drive already exceeds the
    incumbent total drive is discarded, because no completion can beat the
    incumbent on component 1 -- and components 2 and 3 are only consulted
    among plans that tie on components 1 and 2.
    """
    customers = inst["customers"]
    v1, v2 = inst["vehicles"][0], inst["vehicles"][1]
    ids = [c["id"] for c in customers]
    cap1, cap2 = v1["capacity"], v2["capacity"]
    dem = {c["id"]: c["demand"] for c in customers}

    best = None          # tuple (drive_total, latest_return, seq1, seq2)
    best_pair = None     # (route1, route2)
    searched = 0         # complete (route1, route2) pairs evaluated

    def consider(route1, route2):
        nonlocal best, best_pair, searched
        searched += 1
        key = (route1["drive_minutes"] + route2["drive_minutes"],
               max(route1["return_minute"], route2["return_minute"]),
               sequence_key(route1),
               sequence_key(route2))
        if best is None or key < best:
            best = key
            best_pair = (route1, route2)

    def ceiling():
        return best[0] if best is not None else float("inf")

    for size1 in range(len(ids) + 1):
        for subset1 in itertools.combinations(ids, size1):
            load1 = sum(dem[c] for c in subset1)
            if load1 > cap1:
                continue
            rest = [c for c in ids if c not in subset1]
            load2 = sum(dem[c] for c in rest)
            if load2 > cap2:
                continue
            for perm1 in itertools.permutations(subset1):
                route1 = evaluate_route(inst, v1, perm1)
                if route1 is None:
                    continue
                if route1["drive_minutes"] > ceiling():
                    continue
                for perm2 in itertools.permutations(rest):
                    route2 = evaluate_route(inst, v2, perm2)
                    if route2 is None:
                        continue
                    if route1["drive_minutes"] + route2["drive_minutes"] > ceiling():
                        continue
                    consider(route1, route2)

    if stats is not None:
        stats["pairs_evaluated"] = searched

    if best_pair is None:
        raise InstanceError("no feasible two-vehicle plan exists for this instance")

    return {
        "routes": [best_pair[0], best_pair[1]],
        "total_drive_minutes": best[0],
        "latest_return_minute": best[1],
    }


def verify(inst, plan):
    """Re-check a plan against the instance; returns a list of violations."""
    problems = []
    vehicles = inst["vehicles"]
    by_id = {c["id"]: c for c in inst["customers"]}
    seen = []
    if [r["vehicle"] for r in plan["routes"]] != [v["id"] for v in vehicles]:
        problems.append("routes must be ordered as %s" % [v["id"] for v in vehicles])

    total = 0
    latest = None
    for route, vehicle in zip(plan["routes"], vehicles):
        redo = evaluate_route(inst, vehicle, sequence_key(route))
        if redo is None:
            problems.append("%s route is infeasible" % vehicle["id"])
            continue
        for field in ("load", "drive_minutes", "return_minute"):
            if redo[field] != route[field]:
                problems.append("%s.%s mismatch: %r != %r"
                                % (vehicle["id"], field, route[field], redo[field]))
        for got, want in zip(route["stops"], redo["stops"]):
            for field in ("customer", "arrival", "start", "departure"):
                if got[field] != want[field]:
                    problems.append("%s stop %s.%s mismatch"
                                    % (vehicle["id"], want["customer"], field))
        if route["return_minute"] > vehicle["deadline"]:
            problems.append("%s misses deadline" % vehicle["id"])
        seen.extend(sequence_key(route))
        total += route["drive_minutes"]
        latest = route["return_minute"] if latest is None else max(latest, route["return_minute"])

    if sorted(seen) != sorted(by_id):
        problems.append("customer set not covered exactly once")
    if len(seen) != len(set(seen)):
        problems.append("a customer is visited more than once")
    if latest is not None and plan["total_drive_minutes"] != total:
        problems.append("total_drive_minutes mismatch")
    if latest is not None and plan["latest_return_minute"] != latest:
        problems.append("latest_return_minute mismatch")
    return problems


def explain(inst, stats):
    print("customers: %d, vehicles: %d" % (len(inst["customers"]), len(inst["vehicles"])))
    print("feasible (route1, route2) pairs with complete evaluation: %d"
          % stats.get("pairs_evaluated", 0))
    print("search space covered: every ordered partition of the customer set;")
    print("pruning only on the first objective component (non-decreasing drive),")
    print("which is safe because components 2 and 3 break ties only.")


def main(argv):
    if len(argv) != 3:
        print("usage: python planner.py <instance.json> <plan.json>", file=sys.stderr)
        return 2
    try:
        inst = load_instance(argv[1])
        stats = {}
        plan = solve(inst, stats)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    problems = verify(inst, plan)
    if problems:
        for problem in problems:
            print("self-check failed: %s" % problem, file=sys.stderr)
        return 1

    with open(argv[2], "w", encoding="utf-8") as handle:
        json.dump(plan, handle, indent=2)
        handle.write("\n")

    if stats.get("verbose"):
        explain(inst, stats)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
