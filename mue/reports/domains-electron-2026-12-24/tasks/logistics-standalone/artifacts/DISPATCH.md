# Dispatch plan — two vehicles, 6 customers

Source: `routing-input.json`. Times are integer minutes after 08:00.
Produced by `python planner.py routing-input.json plan.json`.

## Schedule

### V1 (capacity 9, depot departure 0, deadline 125)

| Stop | From → To | Leg (min) | Arrival | Window [earliest, latest] | Start | Service | Departure |
|------|-----------|-----------|---------|---------------------------|-------|---------|-----------|
| 1 | DEPOT → A | 10 | 10 | [0, 35] | 10 | 6 | 16 |
| 2 | A → C | 14 | 30 | [20, 65] | 30 | 8 | 38 |
| 3 | C → B | 9 | 47 | [10, 50] | 47 | 5 | 52 |
| return | B → DEPOT | 13 | 65 | — | — | — | — |

Load = 3 + 4 + 2 = **9** (≤ 9). Drive = 10 + 14 + 9 + 13 = **46** min.
Return = 52 + 13 = **65** (≤ 125). No waiting on V1.

### V2 (capacity 8, depot departure 10, deadline 130)

| Stop | From → To | Leg (min) | Arrival | Window [earliest, latest] | Start | Service | Departure |
|------|-----------|-----------|---------|---------------------------|-------|---------|-----------|
| 1 | DEPOT → F | 16 | 26 | [0, 90] | 26 | 5 | 31 |
| 2 | F → E | 11 | 42 | [45, 100] | 45 | 7 | 52 |
| 3 | E → D | 8 | 60 | [35, 85] | 60 | 6 | 66 |
| return | D → DEPOT | 18 | 84 | — | — | — | — |

Load = 2 + 3 + 2 = **7** (≤ 8). Drive = 16 + 11 + 8 + 18 = **53** min.
Return = 66 + 18 = **84** (≤ 130). V2 waits 3 min at E (arrival 42, start 45).

### Totals

- `total_drive_minutes` = 46 + 53 = **99**
- `latest_return_minute` = max(65, 84) = **84** (V2)

## Constraint checks

| Constraint | V1 | V2 |
|---|---|---|
| Every customer visited exactly once | {A, C, B} | {F, E, D} — union = {A..F}, disjoint |
| Load ≤ capacity | 9 ≤ 9 | 7 ≤ 8 |
| Start inside window (start ≤ latest) | 10≤35, 30≤65, 47≤50 | 26≤90, 45≤100, 60≤85 |
| Start = max(arrival, earliest) | 10, 30, 47 | 26, 45, 60 |
| Departure = start + service | 16, 38, 52 | 31, 52, 66 |
| Arrival = previous departure + directed leg | 10, 30, 47 | 26, 42, 60 |
| Return ≤ deadline | 65 ≤ 125 | 84 ≤ 130 |
| Depot departure not delayed | 0 (as given) | 10 (as given) |

Directed travel matrix entries were used verbatim (`travel[u][v]` from the
supplied matrix); no distances were symmetrized or recomputed.

## Optimality method

`planner.py` performs exhaustive enumeration over the full solution space:

- For each of the 2^6 = 64 assignments of customers to V1/V2 (capacity-pruned),
  it simulates every permutation of the V1 subset and every permutation of the
  V2 subset (empty routes included), rejecting infeasible orders.
- Across all 5040 assignment/order pairs, exactly **109** are feasible.
- Each feasible pair is scored by the ordered key
  `(total drive, latest return, V1 customer sequence, V2 customer sequence)`,
  compared lexicographically (sequences compared as tuples).

Best key found: `(99, 84, ('A','C','B'), ('F','E','D'))`. It is the **unique**
feasible pair with drive 99 (next best total drive is 100), so the latest-return
and lexicographic tie-breaks are not needed to separate the optimum, though the
implementation applies them. An independent verifier (`verify.py`) re-checked
every constraint of `plan.json` from the raw input and re-solved the instance
with a different enumeration (all 6! customer permutations × 7 split points);
it reproduced the same 109 feasible pairs and the same optimum.

## Practical limits of the fixed-time model

- **Static travel times.** The matrix is constant; it cannot represent
  time-of-day congestion, direction-dependent traffic variation over the shift,
  or stochastic delay, so arrival/return minutes are estimates, not guarantees.
- **Hard start windows only.** Windows constrain service start, not finish; a
  service may run past `latest`. There are no soft windows or lateness
  penalties, and no waiting cost is modeled (V2's 3-minute wait at E is free).
- **Fixed depot departures.** Departures are pinned (0 and 10), so the plan
  cannot shift a departure to trade drive time for later returns or slack.
- **Deterministic service times.** Service durations and demands are exact
  integers; no variability, breakdowns, or re-service is modeled.
- **Single capacity dimension.** Capacity is a scalar demand sum; no volume,
  weight, or per-vehicle compatibility constraints exist.
- **No operational dynamics.** Single depot, no pickups, no precedence
  constraints, no driver hours/breaks, no refueling or recharging, and no
  re-optimization when new orders arrive; the two-vehicle scope and small size
  are what make exhaustive enumeration practical.
