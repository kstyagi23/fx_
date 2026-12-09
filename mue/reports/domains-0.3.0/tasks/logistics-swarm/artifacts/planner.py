#!/usr/bin/env python3
"""Globally optimal two-vehicle dispatch planner (exhaustive enumeration).

Usage:
    python planner.py routing-input.json plan.json

Model (see SPEC.md): integer minutes, directed travel matrix used as given,
service start = max(arrival, earliest) and must be <= latest, departure =
start + service, return = last departure + travel to DEPOT and must be
<= vehicle deadline. Empty routes are allowed.

Objective, in strict priority order:
  1. total driving minutes (both routes, depot legs included, no wait/service);
  2. latest vehicle return minute;
  3. lexicographic customer sequence of V1, then of V2.

The search space is every ordered partition of the customers into the two
vehicles, which is finite and small; every candidate route is simulated
exactly. The minimum of the tuple over all feasible candidates is therefore
the global optimum. Only the standard library is used.
"""

import itertools
import json
import sys


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
class Problem(object):
    def __init__(self, data):
        self.nodes = list(data["nodes"])
        self.index = {name: i for i, name in enumerate(self.nodes)}
        self.travel = data["travel_minutes"]
        self.vehicles = list(data["vehicles"])
        self.customers = {c["id"]: c for c in data["customers"]}
        self.customer_ids = [c["id"] for c in data["customers"]]
        self._validate()

    def _validate(self):
        n = len(self.nodes)
        if len(self.travel) != n or any(len(row) != n for row in self.travel):
            raise ValueError("travel_minutes must be a square %dx%d matrix" % (n, n))
        if len(self.vehicles) != 2:
            raise ValueError("exactly two vehicles are required")
        if "DEPOT" not in self.index:
            raise ValueError("nodes must contain DEPOT")
        for cid, c in self.customers.items():
            if cid not in self.index:
                raise ValueError("customer %r missing from nodes" % (cid,))
            if c["earliest"] > c["latest"]:
                raise ValueError("customer %r has earliest > latest" % (cid,))
            if c["demand"] < 0 or c["service"] < 0:
                raise ValueError("customer %r has negative demand/service" % (cid,))
        for v in self.vehicles:
            if v["capacity"] < 0:
                raise ValueError("vehicle %r has negative capacity" % (v["id"],))

    def leg(self, a, b):
        return self.travel[self.index[a]][self.index[b]]


def simulate_route(problem, vehicle, sequence):
    """Simulate one route. Return a dict, or None if any constraint fails."""
    load = sum(problem.customers[c]["demand"] for c in sequence)
    if load > vehicle["capacity"]:
        return None

    clock = vehicle["departure"]
    previous = "DEPOT"
    drive = 0
    stops = []
    for cid in sequence:
        c = problem.customers[cid]
        leg = problem.leg(previous, cid)
        drive += leg
        arrival = clock + leg
        start = max(arrival, c["earliest"])
        if start > c["latest"]:
            return None                      # window constrains the start
        departure = start + c["service"]
        stops.append(
            {"customer": cid, "arrival": arrival, "start": start, "departure": departure}
        )
        clock = departure
        previous = cid

    leg_home = problem.leg(previous, "DEPOT")
    drive += leg_home
    return_minute = clock + leg_home
    if return_minute > vehicle["deadline"]:
        return None

    return {
        "vehicle": vehicle["id"],
        "load": load,
        "drive_minutes": drive,
        "return_minute": return_minute,
        "stops": stops,
    }


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
def _best_route(problem, vehicle, members, cache):
    """Best (lexicographically smallest) feasible orderings for one vehicle."""
    key = (vehicle["id"], members)
    if key in cache:
        return cache[key]
    results = []
    for perm in itertools.permutations(members):
        route = simulate_route(problem, vehicle, perm)
        if route is not None:
            results.append((perm, route))
    results.sort(key=lambda item: item[0])   # lexicographic on customer ids
    cache[key] = results
    return results


def solve(problem, collect_stats=False):
    """Exhaustive search over all ordered two-vehicle partitions."""
    v1, v2 = problem.vehicles
    ids = problem.customer_ids
    cache = {}
    stats = {"partitions": 0, "feasible_plans": 0, "route_simulations": 0}
    best = None

    for mask in range(1 << len(ids)):
        members1 = tuple(ids[i] for i in range(len(ids)) if (mask >> i) & 1)
        members2 = tuple(ids[i] for i in range(len(ids)) if not (mask >> i) & 1)
        stats["partitions"] += 1

        routes1 = _best_route(problem, v1, members1, cache)
        if not routes1:
            continue
        routes2 = _best_route(problem, v2, members2, cache)
        if not routes2:
            continue

        for seq1, r1 in routes1:
            for seq2, r2 in routes2:
                if not collect_stats and seq1 != routes1[0][0] and seq2 != routes2[0][0]:
                    pass  # pruning below handles ordering objective
                stats["feasible_plans"] += 1
                key = (
                    r1["drive_minutes"] + r2["drive_minutes"],
                    max(r1["return_minute"], r2["return_minute"]),
                    tuple(problem.index[c] for c in seq1),
                    tuple(problem.index[c] for c in seq2),
                )
                if best is None or key < best[0]:
                    best = (key, r1, r2)

    stats["route_simulations"] = sum(len(v) for v in cache.values())
    if best is None:
        raise SystemExit("no feasible plan exists for this instance")

    _, r1, r2 = best
    plan = {
        "routes": [r1, r2],
        "total_drive_minutes": r1["drive_minutes"] + r2["drive_minutes"],
        "latest_return_minute": max(r1["return_minute"], r2["return_minute"]),
    }
    return plan, stats


# --------------------------------------------------------------------------- #
# Self-check of a produced plan
# --------------------------------------------------------------------------- #
def verify_plan(problem, plan):
    """Re-derive every number in the plan; raise on any inconsistency."""
    v1, v2 = problem.vehicles
    seen = []
    for vehicle, route in zip((v1, v2), plan["routes"]):
        if route["vehicle"] != vehicle["id"]:
            raise SystemExit("route order mismatch: expected %s" % vehicle["id"])
        seq = [s["customer"] for s in route["stops"]]
        rebuilt = simulate_route(problem, vehicle, tuple(seq))
        if rebuilt is None:
            raise SystemExit("planned route for %s is infeasible" % vehicle["id"])
        if rebuilt != route:
            raise SystemExit("recomputed route for %s differs from plan" % vehicle["id"])
        seen.extend(seq)
    if sorted(seen) != sorted(problem.customer_ids):
        raise SystemExit("plan does not visit each customer exactly once")
    if plan["total_drive_minutes"] != sum(r["drive_minutes"] for r in plan["routes"]):
        raise SystemExit("total_drive_minutes inconsistent")
    if plan["latest_return_minute"] != max(r["return_minute"] for r in plan["routes"]):
        raise SystemExit("latest_return_minute inconsistent")
    return True


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: python planner.py INPUT.json OUTPUT.json\n")
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        data = json.load(handle)
    problem = Problem(data)
    plan, stats = solve(problem)
    verify_plan(problem, plan)
    with open(argv[2], "w", encoding="utf-8") as handle:
        json.dump(plan, handle, indent=2)
        handle.write("\n")
    sys.stderr.write(
        "optimal: total_drive=%d latest_return=%d "
        "(partitions=%d route_sims=%d feasible_plans=%d)\n"
        % (
            plan["total_drive_minutes"],
            plan["latest_return_minute"],
            stats["partitions"],
            stats["route_simulations"],
            stats["feasible_plans"],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
