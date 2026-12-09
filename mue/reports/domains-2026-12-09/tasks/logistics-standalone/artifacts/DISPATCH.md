# Dispatch plan — two vehicles, six customers

Input: `routing-input.json`. Planner: `planner.py` (standard library only).
Output: `plan.json`. Times are integer minutes after 08:00.

```
python planner.py routing-input.json plan.json
```

**Result: total driving 99 minutes, latest return minute 84.** This plan is the
*unique* feasible optimum — no other feasible assignment/ordering reaches 99
minutes, so tie-breakers 2 and 3 in the objective never had to be consulted.

---

## 1. Schedule

### V1 — load 9/9, drive 46 min, returns at minute 65 (deadline 125; 60 min slack)

| # | leg | travel | arrival | window | start | service | departure |
|---|-----|-------:|--------:|--------|------:|--------:|----------:|
| — | DEPOT → A | 10 | | | | | departs 0 |
| 1 | **A** | | 10 | 0–35 | 10 | 6 | 16 |
| 2 | A → C | 14 | | | | | |
| 3 | **C** | | 30 | 20–65 | 30 | 8 | 38 |
| 4 | C → B | 9 | | | | | |
| 5 | **B** | | 47 | 10–50 | 47 | 5 | 52 |
| — | B → DEPOT | 13 | | | | | return **65** |

Drive: 10 + 14 + 9 + 13 = **46**. No waiting occurs (every arrival is already
past the earliest minute).

### V2 — load 7/8, drive 53 min, returns at minute 84 (deadline 130; 46 min slack)

| # | leg | travel | arrival | window | start | service | departure |
|---|-----|-------:|--------:|--------|------:|--------:|----------:|
| — | DEPOT → F | 16 | | | | | departs 10 |
| 1 | **F** | | 26 | 0–90 | 26 | 5 | 31 |
| 2 | F → E | 11 | | | | | |
| 3 | **E** | | 42 | 45–100 | **45** | 7 | 52 |
| 4 | E → D | 8 | | | | | |
| 5 | **D** | | 60 | 35–85 | 60 | 6 | 66 |
| — | D → DEPOT | 18 | | | | | return **84** |

Drive: 16 + 11 + 8 + 18 = **53**. One 3-minute wait at E (arrival 42, earliest
45); waiting is excluded from the driving objective, exactly as specified.

Totals: `total_drive_minutes = 46 + 53 = 99`, `latest_return_minute = max(65, 84) = 84`.

---

## 2. Constraint checks

Verified mechanically by `verify_plan.py`, which re-derives the schedule from
`plan.json` against the raw input rather than trusting the planner:

| Constraint | Check | Status |
|---|---|---|
| All customers visited exactly once | {A,B,C,D,E,F}, no duplicates | ✅ |
| Exactly one vehicle per customer | partition V1={A,C,B}, V2={F,E,D} | ✅ |
| Directed matrix used as supplied | every leg read from `travel_minutes[i][j]`; e.g. DEPOT→A = 10 vs A→DEPOT = 11, C→B = 9 vs B→C = 10 | ✅ |
| V1 capacity | load 3+4+2 = 9 ≤ 9 | ✅ (exactly full) |
| V2 capacity | load 2+3+2 = 7 ≤ 8 | ✅ |
| Departures not delayed | V1 departs 0 = its `departure`; V2 departs 10 = its `departure` | ✅ |
| Arrival = previous departure + travel | recomputed for all 6 stops | ✅ |
| Start = max(arrival, earliest) | A 10, C 30, B 47, F 26, E max(42,45)=45, D 60 | ✅ |
| Start ≤ latest (start, not finish) | A 10≤35, C 30≤65, B 47≤50, F 26≤90, E 45≤100, D 60≤85 | ✅ |
| Departure = start + service | 16, 38, 52, 31, 52, 66 | ✅ |
| Return ≤ deadline | V1 65 ≤ 125; V2 84 ≤ 130 | ✅ |
| Driving excludes waiting/service | 46 and 53 contain no wait/service minutes | ✅ |
| Output shape / V1-before-V2 order | both routes present, V1 first | ✅ |

Tightness: the only binding constraint on the optimum is **V1's capacity**
(9 of 9 used) and **B's latest minute** (47 ≤ 50, 3 minutes of room). Both
deadlines are loose.

---

## 3. Optimality method (how "globally optimal" was established)

The search space is the set of **ordered pairs of disjoint customer sequences
whose union is all six customers** — equivalently, every assignment of each
customer to V1 or V2 combined with every visit order on each vehicle, including
empty routes. Route cost is separable once a sequence is fixed, so each
candidate is evaluated exactly once with no heuristic step anywhere.

Exhaustive enumeration covers `sum_k C(6,k)·k!·(6-k)! = 7! = 5040` ordered plans
(the same 5040 as "permute all customers, then cut into a V1 prefix and a V2
suffix"). Of these, **109 are feasible**. The planner additionally prunes on
capacity before the inner loop (2940 plans actually scored, 109 feasible).

Two *independent* enumeration schemes were run to guard against an
implementation bug in either:

* **Mode A** (`verify_plan.py`): permutations of the customer list × cut point.
* **Mode B** (`verify_plan.py`): subsets for V1 × permutations of each side.
* `planner.py`'s own loop: subsets × permutations, pruned by capacity.

All three return the identical optimum `(total drive 99, latest return 84,
V1=(A,C,B), V2=(F,E,D))`, and Mode B's full solution table confirms it.

**Why the ordering is what it is.** V1's 46 minutes is the cheapest way to
serve {A,B,C} with load exactly 9; the loop A→C→B costs 10+14+9+13 = 46,
whereas A→B→C costs 51 and any other split costs more overall. V2's 53 minutes
is the cheapest way to serve {D,E,F} (F→E→D: 16+11+8+18 = 53; F→D→E = 62).
Because both customers assigned to each vehicle are forced by capacity and the
per-set orderings are individually optimal, 99 is a lower bound that is
attained — and the exhaustive table shows nothing else attains it.

**Why tie-breakers 2 and 3 did not matter.** `sensitivity.py` lists every
feasible plan's `(drive, latest_return, V1 seq, V2 seq)` key. Exactly **one**
feasible plan has 99 driving minutes; the next best are 100 (two plans:
A,B,C / F,E,D with latest return 84, and A,C,B / D,E,F with latest return 89).
The secondary objective is therefore never reached, which makes the answer
robust: it is the strict optimum, not an artefact of tie-breaking.

Sensitivity, for context (not a claim about robustness of the model — see §4):
feasible total-drive values span 99…139. The optimum sits 1 minute below the
runner-up, so this instance is genuinely constrained rather than obviously
over-provisioned.

---

## 4. Practical limits of the fixed-time model

The specification is a deterministic, time-window TSP with two vehicles. That is
a convenient abstraction, but it omits the things that dominate a real day:

* **Travel times are constants.** The matrix is used verbatim (correctly, per
  spec), yet a single number per leg cannot represent traffic, weather, or
  time-of-day variation. Real drive times are random variables; a plan that
  returns at 84 with a "5-minute buffer" has no stated probability of missing
  the deadline. A stochastic or robust model would need travel-time
  distributions and a service-level target, not point values.
* **Service times are constants.** Unloading, paperwork, and customer
  unavailability vary. A stop that overruns by 4 minutes shifts every
  downstream arrival; here V1's B stop (3 minutes of slack to its latest
  minute) is where such slippage would first bite.
* **Windows constrain start only.** By design the finish is unconstrained, so a
  long service at a late-window customer can run past the latest minute without
  violating the model. Real contracts often constrain completion or dock
  occupancy, which would need additional constraints.
* **Everything is known in advance.** No dynamic orders, cancellations,
  re-optimisation, driver hours, breaks, or shift rules. No vehicle
  heterogeneity beyond capacity, no per-vehicle speed, no cost per kilometre
  versus per minute, no driver wages.
* **Capacity is a single scalar.** One compartment, one unit of demand; no
  weight/volume multi-dimensionality, no pickup-and-delivery pairing.
* **Waiting is free and unbounded.** The objective excludes waiting, so a plan
  that idles for an hour scores the same as one that flows. If idle time has
  cost, it must be added to the objective.
* **Exhaustive enumeration does not scale.** 7! = 5040 for this instance is
  trivial; n customers on two vehicles give `(n+1)!` ordered plans, which is
  intractable past ~10–12 customers. The same objective would then need an
  exact method with lower bounding (branch-and-bound, MILP, DP over subsets)
  plus a proven bound to retain the global-optimality claim. The current code
  is deliberately exhaustive so the optimality claim is airtight for *this*
  size, and it fails loudly (`RuntimeError`) on infeasible input rather than
  emitting a partial plan.
* **Determinism is total.** Equal travel/service values make ties likely in
  general; the objective's lexicographic tie-break is what makes the output
  reproducible, and here it is moot because the optimum is unique.

---

## 5. Files

| File | Purpose |
|---|---|
| `planner.py` | Reusable CLI: `python planner.py INPUT.json OUTPUT.json`. Exhaustive, deterministic, stdlib only. |
| `plan.json` | The optimal plan in the required schema (routes V1 then V2). |
| `verify_plan.py` | Independent re-derivation + all constraint checks + two enumerations. |
| `sensitivity.py` | Cost distribution, runner-up table, per-leg breakdown. |
| `test_edge_cases.py` | CLI reuse tests: empty route, capacity-forced split, infeasible input, bad usage. |

Reproduce everything:

```
python planner.py routing-input.json plan.json
python verify_plan.py        # prints ALL CHECKS PASSED
python sensitivity.py
python test_edge_cases.py    # prints EDGE CASES: ALL PASS
```
