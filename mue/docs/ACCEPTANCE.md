# Native computation and task acceptance

## `calculate`

This idempotent, read-only tool evaluates bounded exact rational arithmetic in
Rust. Reviewers can use it without Python, shell execution, or write permission.

```json
{
  "data": {"gross": "988.01", "refunds": "176.78"},
  "expressions": {
    "net": {"op":"sub","args":[{"ref":"/gross"},{"ref":"/refunds"}]},
    "interest": {"op":"round","args":[{"op":"mul","args":["987750","0.01"]},0]}
  }
}
```

Supply `expression` or up to 64 named `expressions`. Operands may be numbers,
decimal/fraction strings, arrays, JSON-pointer references, or nested operators.
Use strings for large integers or decimal precision beyond JSON numbers.
Results include an exact numerator/denominator and a separately labeled
12-place decimal approximation.

Operators: `add`, `sum`, `sub`, `mul`, `div`, `min`, `max`, `mean`, `count`,
`abs`, `round`, `eq`, `lt`, `le`, `gt`, `ge`. Comparisons yield 1/0. `count`
counts evaluated numeric scalars. `round` takes a value and 0–18 decimal places,
rounding halves away from zero. Division by zero is an error.

Instead of `data`, pass a workspace JSON/CSV `path`. CSV becomes an array of
row objects whose values are strings. A reference such as
`/rows/*/amount` selects every row's amount; `*` works on arrays and objects.
References select data, never executable expressions. File reads return the
source SHA-256. Data is bounded to 1 MiB, expressions to 48 levels/4096
operations, and intermediate fractions to 8192 bits.

On PowerShell, JSON can be piped without native argument-quoting ambiguity:

```powershell
Get-Content -Raw examples/calculate.json | .\target\release\mue.exe tool calculate -
```

## User-pinned acceptance contracts

```text
mue run --contract acceptance.json --swarm "Produce the analysis and brief."
```

A contract is a version-1 JSON document. See
[the example](../examples/acceptance.json).

- `artifacts`: 1–32 requirements with stable `id`, workspace `path`, optional
  `json`, optional pinned `sha256`, `min_bytes` (default 1), `max_bytes` (default 1 MiB), `max_words`,
  `required_pointers`, and literal `contains` strings.
- `assertions`: native Flow conditions evaluated against
  `{"artifacts": {"id": parsed_json_or_text}}`. Condition references use Flow's
  dotted paths, e.g. `{"ref":"artifacts.figures.net_cents"}`.
- `calculations`: named exact-arithmetic `expression` / `equals` checks.
  Calculator references use JSON pointers, e.g.
  `{"ref":"/artifacts/figures/net_cents"}`. Expected values may also be expressions.
- `max_repairs`: corrective continuations after failed checks (default 2, max 5).
- `require_children_success`: also require descendant tasks to have submitted
  or accepted results, including correctly handed-off work (default false).

The contract is persisted and cannot be weakened by an agent or silently
replaced on resume. `task_check` runs its read-only checks, returning precise
feedback, artifact hashes, and computed facts.

A candidate final answer enters `verifying`. Missing artifacts, excessive
length, failed conditions, or incorrect declared calculations produce
checkpointed corrective feedback and a timed continuation. This continuation
retains the original task and consumed counters. The final revision is checked
again after the run's required work drains, and publication checks the current
contract before dispatch.

Reports expose `verification.status`:

- `not_configured`: the model ended its task without a pinned acceptance contract.
- `pending`: configured checks have not accepted a final revision.
- `failed`: the configured checks reject the result.
- `verified`: the explicitly declared checks passed for the recorded artifact hashes.

Verification establishes those declared checks. General prose interpretation
still requires appropriate evidence and review; use computed facts rather than
inventing statistical precision or uncalculated scenario recommendations.

### Rust hosts

Use `ManagedRun::set_contract(TaskContract)` before execution. The contract,
repair counters, and verification receipts are part of the durable run.
`ToolContext` carries the pinned contract and descendant-task completion view
to read-only tools. Native conditions/calculations do not execute model-written
code or spawn an external runtime.
