# Two-vehicle dispatch — optimal plan

Input: `routing-input.json` (directed matrix used as supplied).
Planner: `python planner.py routing-input.json plan.json` → `plan.json`.

## Optimal schedule

| # | Vehicle | Customer | Arrival | Start | Departure | Leg drive |
|---|---------|----------|---------|-------|-----------|-----------|
| — | V1 | DEPOT (depart 0) | — | — | 0 | — |
| 1 | V1 | A | 10 | 10 | 16 | 10 |
| 2 | V1 | C | 30 | 30 | 38 | 14 |
| 3 | V1 | B | 47 | 47 | 52 | 9 |
| — | V1 | DEPOT (return) | — | — | 65 | 13 |
| — | V2 | DEPOT (depart 10) | — | — | 10 | — |
| 1 | V2 | F | 26 | 26 | 31 | 16 |
| 2 | V2 | E | 42 | 45 | 52 | 11 |
| 3 | V2 | D | 60 | 60 | 66 | 8 |
| — | V2 | DEPOT (return) | — | — | 84 | 18 |

V1: load 9 / capacity 9, drive 46 min, return minute 65 (deadline 125).
V2: load 7 / capacity 8, drive 53 min, return minute 84 (deadline 130).

Totals: **total drive = 46 + 53 = 99 minutes**, **latest return = max(65, 84) = 84**.
V2's only waiting is 3 min at E (arrival 42, earliest 45); every other start
equals its arrival.

## Objective value (ordered lexicographic)

1. total driving minutes = **99**
2. latest return minute = **84**
3. V1 sequence `(A, C, B)`, V2 sequence `(F, E, D)`

## Constraint checks (all verified)

- Coverage/exactly-once: A, B, C, D, E, F each appear once, one vehicle each;
  the union of the two routes is the full customer set (checked in code and in
  an independent brute-force recomputation).
- Capacity: V1 9 ≤ 9; V2 7 ≤ 8. Total demand 16 vs combined capacity 17.
- Travel: every leg uses the supplied directed matrix, e.g. DEPOT→A 10,
  A→C 14, C→B 9, B→DEPOT 13, DEPOT→F 16, F→E 11, E→D 8, D→DEPOT 18.
  Note asymmetry is real: B→C would be 10 while C→B is 9, DEPOT→A 10 vs A→DEPOT 11.
- Time window on **start**: A 10≤35, C 30≤65, B 47≤50, F 26≤90, E 45≤100,
  D 60≤85 — all satisfied (B is the tightest, 3 min slack).
- Deadlines: V1 return 65 ≤ 125; V2 return 84 ≤ 130.
- No departures delayed: V1 leaves at 0, V2 at 10, exactly as specified.
- Arithmetic: arrival = prev departure + travel, start = max(arrival, earliest),
  departure = start + service, return = last departure + travel to DEPOT; all
  values in `plan.json` are integers recomputed from the raw matrix.

## Optimality method

Exhaustive enumeration. For every subset S of the six customers (assigned to
V2) and its complement (V1), every permutation of each is simulated, i.e. all
2-partitions into two ordered routes are evaluated exactly once, with no
pruning that could discard an optimum. 109 of the schedules are feasible.
Keys are compared as the tuple `(total drive, latest return, V1 sequence,
V2 sequence)`; Python tuple comparison gives exactly the specified lexicographic
order, with customer ids compared as strings (A < B < … < F).

Result: the unique schedule achieving drive 99 is V1 `A,C,B` / V2 `F,E,D`, and
its latest return 84 is also the smallest among all minimum-drive schedules, so
the tie-breakers 2 and 3 are not even needed — the optimum is unique. The next
distinct drive values are 100, 101, 106, 107, 108, so 99 is a strict optimum,
not a tie. An independent re-implementation (`verify_bruteforce.py`, separate
timing code) reproduced 109 feasible schedules, the same best key, and a count
of exactly 1 schedule with (drive, latest) = (99, 84).

Reproduce: `python planner.py routing-input.json plan.json`.

## Practical limits of the fixed-time model

- The matrix is static: no time-of-day or congestion variation, so travel
  times are assumed independent of when a leg is driven.
- Service times are deterministic and independent of load; no stochastic
  arrivals, breakdowns, or driver breaks. Waiting is allowed and free of cost
  (excluded from the drive objective), so the schedule can absorb only the
  waiting it already contains (3 min at E).
- Slack is thin in places: B's start has 3 min of window slack, and V1 is at
  full capacity, so any perturbation (a few extra minutes on A→C or C→B, or
  demand growth at V1) makes the plan infeasible and requires re-optimization.
- Only two vehicles with fixed departure times are modeled; no re-sequencing
  mid-route, no vehicle substitution, no recharging/fueling, and no traffic
  rerouting. A real dispatch would add buffer, re-plan on delay, and validate
  against live travel data rather than this matrix.
- Exhaustive enumeration is fine for 6 customers (7·6! = 5,040 ordered
  2-route candidates, of which 109 are feasible), but scales factorially;
  larger instances need branch-and-bound or MIP with the same model.
