# Dispatch plan — two vehicles, 08:00 base clock

Source: `routing-input.json` (directed 7×7 travel matrix, used verbatim).
Solver: `planner.py` (exhaustive enumeration, standard library only).
Plan artifact: `plan.json`.

All times are **integer minutes after 08:00**.

> **Reproduce:** `python planner.py routing-input.json plan.json`

---

## 1. Optimal schedule

### V1 — capacity 9, depot departure 0, deadline 125

| # | Customer | Arrival | Start | Departure | Window (start) | Service |
|---|----------|---------|-------|-----------|----------------|---------|
| 1 | A | 10 | 10 | 16 | 0–35 ✓ | 6 |
| 2 | C | 30 | 30 | 38 | 20–65 ✓ | 8 |
| 3 | B | 47 | 47 | 52 | 10–50 ✓ | 5 |
| — | DEPOT | 65 | — | — | return ✓ | — |

Legs: depot→A 10, A→C 14, C→B 9, B→depot 13 → **drive 46 min**.
Load 3+4+2 = **9** (capacity 9). **Return minute 65** (deadline 125). No waiting on this route.

### V2 — capacity 8, depot departure 10, deadline 130

| # | Customer | Arrival | Start | Departure | Window (start) | Service |
|---|----------|---------|-------|-----------|----------------|---------|
| 1 | F | 26 | 26 | 31 | 0–90 ✓ | 5 |
| 2 | E | 42 | 45 | 52 | 45–100 ✓ (3 min wait) | 7 |
| 3 | D | 60 | 60 | 66 | 35–85 ✓ | 6 |
| — | DEPOT | 84 | — | — | return ✓ | — |

Legs: depot→F 16, F→E 11, E→D 8, D→depot 18 → **drive 53 min**.
Load 2+3+2 = **7** (capacity 8). **Return minute 84** (deadline 130).
Waiting: 3 min at E (arrival 42, earliest 45). Waiting is not counted as driving.

### Totals

- **total_drive_minutes = 99** (46 + 53; depot legs included, waiting and service excluded)
- **latest_return_minute = 84** (max of 65 and 84)

---

## 2. Constraint checks

| Constraint | V1 | V2 |
|---|---|---|
| Each customer visited exactly once | A, C, B — disjoint sets, all 6 customers covered exactly once | F, E, D |
| Demand ≤ capacity | 9 ≤ 9 ✓ | 7 ≤ 8 ✓ |
| Arrival = previous departure + directed travel | 0+10=10; 16+14=30; 38+9=47 ✓ | 10+16=26; 31+11=42; 52+8=60 ✓ |
| Start = max(arrival, earliest) ≤ latest | 10 ≤ 35; 30 ≤ 65; 47 ≤ 50 ✓ | 26 ≤ 90; max(42,45)=45 ≤ 100; 60 ≤ 85 ✓ |
| Departure = start + service | 10+6=16; 30+8=38; 47+5=52 ✓ | 26+5=31; 45+7=52; 60+6=66 ✓ |
| Return = last departure + travel to depot ≤ deadline | 52+13=65 ≤ 125 ✓ | 66+18=84 ≤ 130 ✓ |
| Depot departure delayed? | No — departs at 0 | No — departs at its own minute 10 |

Directed asymmetry is respected throughout, e.g. A→C = 14 while C→A would be 9, and
depot→A = 10 while A→depot = 11. No leg was symmetrised or replaced by geometry.

Both routes were re-simulated from scratch by `planner.py`'s `verify_plan`
before the plan was written; the recomputed route dictionaries must equal the
emitted ones or the program aborts.

---

## 3. Optimality method

The instance has 6 customers and 2 vehicles, so the space of *ordered*
two-vehicle partitions is small enough to enumerate completely:

- 3⁶ = 729 partition/ordering regimes in general; after capacity and window
  pruning, **142 non-empty route simulations** were performed (empty routes are
  handled analytically: zero load, zero drive, return at departure).
- Combining every feasible V1 ordering with every feasible V2 ordering gives
  **109 feasible complete plans**. Each is scored on the ordered tuple
  `(total drive, latest return, V1 sequence, V2 sequence)` and the minimum is
  kept. Because the feasible set is fully enumerated, the winner is the global
  optimum for this objective — not a greedy heuristic.

Independent cross-check (`crosscheck.py`): generated every permutation of the
six customers and cut it at every position (prefix → V1, suffix → V2). This is
a structurally different enumeration that also covers the empty-route cases.
It produced exactly the same 109 feasible plans and the same winner.

Evidence that the objective choice is not marginal:

- The attainable total-drive values are `{99, 100, 101, 106, 107, ...}` — 99 is
  the strict minimum; no feasible plan achieves less.
- At total drive 99 there is only **one** feasible plan, so the second criterion
  (latest return 84) and the third (lexicographic sequences) are never used to
  break a tie here. There is no alternative 99-minute plan with a different
  latest return, and no lexicographic ambiguity.

Sequence chosen: V1 = A, C, B and V2 = F, E, D. Stated as the third criterion,
these are the lexicographically smallest sequences among feasible optima (here,
trivially, the only ones).

---

## 4. Practical limits of the fixed-time model

1. **The travel matrix is one static snapshot.** E.g. depot→A = 10 and
   A→depot = 11 are used for every leg regardless of when it occurs. There is no
   time-of-day or congestion component, so an 08:00 leg and a 10:00 leg cost the
   same in the model.
2. **No randomness.** Travel times and service durations (A=6, B=5, C=8, D=6,
   E=7, F=5) are exact integers. The 99-minute drive and 84-minute return are
   point estimates with no variance, buffer, or on-time probability attached.
3. **Waiting is free and invisible to the objective.** V2 idles 3 minutes at E;
   the model only counts driving minutes, so it neither penalizes idling nor
   rewards smoothing it out. Real driver-hours and dwell costs are ignored.
4. **The window constrains start, not finish.** A stop beginning at its `latest`
   minute can legally finish after it. The tightest such case here is B, starting
   at 47 against latest 50 and finishing at 52; a completion-time promise would
   require re-solving.
5. **No driver-duty or break rules.** Vehicles are effectively available from
   departure to deadline (V1 up to minute 125, V2 up to 130) with no mandatory
   rest, stint limit, or shift handover.
6. **Capacity is a single scalar.** Loads 9/9 and 7/8 aggregate one demand
   dimension; there is no weight/volume split, compartments, refrigeration, or
   loading-sequence constraint.
7. **No split deliveries, transshipment, or depot reloads.** Each customer is
   served in full by exactly one vehicle in one visit, so a tight capacity can
   only be relieved by re-assignment, not by mid-route replenishment.
8. **Vehicles differ only in capacity, departure, and deadline.** No vehicle
   type, speed, cost-per-km, or equipment compatibility enters the model.
9. **The objective is operational, not service-level.** Total drive, latest
   return, and letter-order tie-breaks do not express customer priority, driver
   workload balance, individual finish-time equity (here V1 finishes 19 minutes
   before V2), fuel, or emissions.
10. **The lexicographic tie-break on letter labels is arbitrary.** A, B, C… is a
    determinism device, not a business rule; had ties existed, the chosen plan
    could be worse on unmodeled grounds such as geography or driver familiarity.
11. **Exhaustive enumeration does not scale.** 6 customers admit a complete
    search; a real depot with dozens of stops needs MIP or heuristic methods
    with proven optimality gaps, so "globally optimal" here is a property of this
    small instance.
12. **The plan is computed once and assumed executed exactly.** There is no
    re-optimization path for a late vehicle, an extended service time, or a
    cancelled order; the fixed-time model has no dynamic re-dispatch story.
