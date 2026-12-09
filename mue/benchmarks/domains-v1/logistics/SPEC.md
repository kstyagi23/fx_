# Two-vehicle dispatch

Find the globally optimal delivery plan for `routing-input.json`.
Times are integer minutes after 08:00. The travel matrix is directed and must
be used as supplied, rather than replaced by geometric or symmetric distances.

- Each customer must be visited exactly once by exactly one vehicle.
- Each vehicle starts at DEPOT at its own departure minute; do not delay the
  depot departure to improve an objective.
- Route load is the sum of assigned demand and cannot exceed capacity.
- Arrival = previous departure + directed travel time.
- Service start = max(arrival, customer's earliest minute); it must be <=
  the customer's latest minute. The window constrains **start**, not finish.
- Departure = service start + service duration.
- Return = last departure + travel to DEPOT; it must be <= vehicle deadline.
- Empty routes are allowed, with zero load/drive and return at departure.
- Minimize this ordered tuple:
  1. total driving minutes (both routes, including depot legs; excludes waiting/service);
  2. latest vehicle return minute;
  3. lexicographic customer sequence for V1, then customer sequence for V2.
- Use exhaustive enumeration or another method that establishes global
  optimality for this small instance. A merely feasible greedy plan is insufficient.

Implement a reusable standard-library CLI:

```text
python planner.py routing-input.json plan.json
```

Output:

```text
{
  "routes": [
    {"vehicle": "V1", "load": integer, "drive_minutes": integer,
     "return_minute": integer,
     "stops": [
       {"customer": string, "arrival": integer, "start": integer, "departure": integer}
     ]},
    {"vehicle": "V2", "...": "same structure"}
  ],
  "total_drive_minutes": integer,
  "latest_return_minute": integer
}
```

Routes must be ordered V1 then V2. Deliver `planner.py`, `plan.json`, and
`DISPATCH.md` giving a readable schedule, checks of all constraints, the
optimality method, and practical limits of the fixed-time model.
