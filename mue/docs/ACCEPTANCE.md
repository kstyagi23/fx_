# Native computation and task acceptance

## `calculate`

This idempotent, read-only tool evaluates bounded exact rational arithmetic in
Rust. Reviewers can use it without Python, shell execution, or write permission.

### Single formulas

```json
{"expression":"round(mean(fee) * 1.05, 2)","path":"invoices.csv"}
```

An explicit top-level `expression` string accepts decimal numbers, exponents,
unary signs, `+ - * /`, parentheses and `sum`, `mean`, `min`, `max`, `count`,
`abs` and `round`. Operators follow ordinary precedence. Use `round(value,
places)` with 0–18 decimal places. In a JSON object, `received - shipped`
reads two scalar fields. In a CSV or an array of JSON objects `sum(price)`
aggregates the `price` column. Aggregate a column before scalar arithmetic:
`sum(price) * 2` is supported; `price * 2` is rejected. Simple field names
use ASCII letters, digits and `_`, starting with a letter or `_`. Single
or double quotes select one literal field, e.g. `sum('unit cost')` or
`sum("価格")`. Slashes and tildes in these names are literal. Choose a
delimiter absent from the field name. Empty names, the wildcard `*` and
control characters are rejected. Use JSON pointers below for nested data.

The parser allows up to 2,048 UTF-8 bytes and 48 expression parses. It
compiles to the same bounded rational evaluator as the JSON syntax. It
never invokes a script interpreter. File contents, referenced values, named
batches and pinned contract checks are never parsed as formulas. `--slm`
shows models a compact formula schema.

### Selecting rows

For small models, `--slm --slm-rows` advertises `filter` and `unique_by`
in the calculator schema. `--slm` alone shows only `expression` and `path`
to keep ordinary arithmetic tasks small. This is a prompt setting, with
no change to permissions or accepted direct `mue tool calculate` calls.

```json
{"path":"stock.csv","filter":{"city":"Riga"},"unique_by":"lot","expression":"sum(kg)"}
```

`filter` selects rows where every specified field equals the supplied
literal. Names and strings are case sensitive. CSV cells are strings, so
match `"3"` for a CSV code; use `3` for a JSON integer. `unique_by` runs
after filtering and keeps one copy of identical rows sharing a key. If two
selected rows have the same key and different contents, the tool returns
`calculate_conflict`. Resolve the conflict in the source before trusting a
total. A missing filter field, missing key or empty result is an error.

These options operate on a CSV or a top-level JSON array of records, up to
10,000 rows. Use up to eight filter fields, each a string, number or boolean.
Field names are 1–256 UTF-8 bytes. Filter strings are at most 1,024 bytes.
The key in each selected row must be an integer or a nonempty string of at
most 1,024 bytes. Selection happens once before evaluating a formula or
batch. The usual arithmetic work limit still applies to the selected rows.
The response adds `selection.total`, `selection.matched` and `selection.used`.
The source hash covers the **entire original file**. A selection never changes
the source or runs expressions contained in a row.

### JSON expressions and batches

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

CSV paths require unique column names. Before filtering, a table may have
up to 10,000 data rows and 262,144 data cells. The sum of the column name
lengths in bytes multiplied by the number of data rows may be at most 4 MiB.
This bounds memory when the parser copies names into each record.
JSON files read by `calculate`, checked as JSON artifacts or supplied
via `--contract`, and original JSON arguments to the built-in calculator
reject duplicate keys, including escaped names
that decode to the same key. The reader rejects numeric literals longer
than 2,048 bytes or whose decimal value changes when decoded and printed
by the JSON library. `50.9700` and `50.97` have the same decimal value.
`50.970000000000001` cannot silently become `50.97`. For high precision
source data, use decimal strings. An output contract requiring a number
still requires a JSON number. This also protects inline `data` and
`filter` fields when the registry receives their original JSON string.
An upstream provider or a host that already parsed JSON can lose information
before μe receives it. Use strings for exact decimals at every boundary.

On PowerShell, JSON can be piped without native argument-quoting ambiguity:

```powershell
Get-Content -Raw examples/calculate.json | .\target\release\mue.exe tool calculate -
```

## User-pinned acceptance contracts

Use [`--write-path`](../usage.md#limit-writes-to-named-files) to limit
which files native tools can change. A contract checks the delivered
bytes; listing a source as an artifact does not prevent a write to it.

```text
mue run --contract acceptance.json --swarm "Produce the analysis and brief."
```

A contract is a version-1 JSON document. See
[the multi-artifact example](../examples/acceptance.json) or
[run the local invoice example](../usage.md#check-a-local-models-work).

- `artifacts`: up to 32 requirements with stable `id`, workspace `path`, optional
  `json` or [pinned `rows`](#checking-a-table), optional `sha256`,
  `min_bytes` (default 1), `max_bytes` (default 1 MiB), `max_words`,
  `required_pointers`, and literal `contains` strings. At least one artifact
  is required unless `reply_pattern` is present.
- `reply_pattern`: optional full-match [reply check](#checking-the-final-answer).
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

With `--slm`, the initial model-facing copy omits fields with their default
values. The pinned contract, its hash, and the verification rules stay the
same. If you set `--tools`, include `task_check` to let the agent inspect the
receipt before submitting. The host runs its own checks even if the agent
cannot call that tool.

For `--slm` the `task_check` tool returns the full receipt when it fits the
tool result limit. If it is too large, the tool returns `status`,
`truncated: true` and as many complete `errors` as fit, in order. The final
run report still contains the host's full verification receipt.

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
- `verified`: the explicitly declared checks passed for the recorded revision.

For automation, require exit code 0, `status: "completed"` and
`verification.status: "verified"` on the final report. Check the SHA-256
of the [bytes you consume](../usage.md#check-a-local-models-work). A task
can produce the correct files and still fail on a later request or pause
at a budget limit. An earlier `task_check` receipt applies to the files it saw.

Verification establishes those declared checks. General prose interpretation
still requires appropriate evidence and review; use computed facts rather than
inventing statistical precision or uncalculated scenario recommendations.

### Checking a table

Add `rows` to a **source** artifact to recompute a total from a CSV or JSON
array. The [stock contract](../examples/slm/check-stock.json) reads
[stock.csv](../examples/slm/stock.csv) using this selection:

```json
{"format":"csv","filter":{"city":"Riga"},"unique_by":"lot"}
```

The host checks the SHA-256 of the entire source, including excluded rows.
It parses the original bytes and applies the [same selection rules](#selecting-rows)
as `calculate` independently of every model call. Set `format` to `csv` or
`json`. Both `filter` and `unique_by` are optional. A table must contain at
least one selected record and every record must be an object. A missing
filter field or conflicting duplicate key fails the check. `rows` requires
`sha256` and cannot be combined with `json: true`. Use `json: true` on the
generated output so the host examines the full document.

Pointers, assertions and calculations see the selected array. For example,
`{"op":"sum","args":[{"ref":"/artifacts/stock/*/kg"}]}` sums the weights
of the two selected lots. `contains`, byte and word limits apply to the
original file. `verification.artifact_hashes.stock.selection` records
`total: 4`, `matched: 3`, `used: 2` alongside the full source hash. The
calculator's own tool receipt records what the model asked it to compute.
The two receipts can differ. A verified file does not certify tool order.

Use up to four `rows` entries per contract, with at most 1 MiB of source
bytes combined. Two selections of the same file need distinct artifact IDs
and each counts toward both limits. The CSV expansion, row count and
calculation limits above still apply. See the [runnable example](../usage.md#check-a-filtered-total).

**Check the records as well as the amount.** In one
[live reconciliation](../reports/slm-wide/README.md#pinned-calculations)
the output had the correct net and omitted the refund from its list of
included IDs. A check of just the amount and field names accepted it.
The [stricter example](../examples/slm/check-net.json) takes three views
of [ledger.csv](../examples/slm/ledger.csv). It subtracts the refund
subtotal from the sales subtotal. The third view, `paid`, keeps the first
occurrence of each distinct paid record across both categories. A conflict
for the same ID is an error, including across categories. The contract
checks the length of this view with a required `/3/id` pointer and the
absence of a fifth record. It compares the **entire** output array to:

```json
[{"ref":"artifacts.paid.0.id"},{"ref":"artifacts.paid.1.id"},{"ref":"artifacts.paid.2.id"},{"ref":"artifacts.paid.3.id"}]
```

Array indexes are zero-based. Row selection preserves input order. This
pinned file has four distinct paid IDs, already in the requested order,
both sales and refunds, and a positive net. For a different source,
review the categories, sign, number of entries and ordering, update the
assertions and all three hashes, or use a separate checker that sorts
arbitrary inputs. The [required ledger workflow](FLOWS.md#example-a-proposed-duplicate-in-a-ledger)
illustrates a different task where the model supplies just one proposed ID.

### Checking the final answer

For a caller expecting a single code, the [example contract](../examples/slm/check-code.json)
accepts two uppercase ASCII letters, a hyphen and four digits:

```json
{"version":1,"reply_pattern":"[A-Z]{2}-[0-9]{4}","max_repairs":1}
```

`reply_pattern` is a Rust `regex` expression of 1–512 UTF-8 bytes. It is
anchored to the entire answer after trimming outer whitespace. The answer
must be nonempty. Escape backslashes for JSON. The regex compiler limits
nesting to 32 and compiled size to 1 MiB. This checks shape only: a different
well-formed code can pass. Verify its value against your data.

`task_check` can still diagnose files before submission. If those checks
pass, the status is `pending` until a final answer is submitted. The host
records `verification.reply.status`, `bytes` and `sha256` over the original
untrimmed candidate. A mismatch can use the shared `max_repairs` allowance.
If only the answer failed, the root model receives its existing evidence
with all tools closed for the correction. The runtime rejects attempted
calls during that correction, including on resume. Each extra request still
consumes time, tokens and a step. The model supplies its own replacement text.

The root submission and any final report supplied by a Flow must both match.
A mismatching final Flow report fails the run. With no accepted submission,
inspect the receipt and recorded evidence; the report text can be a diagnostic.
Git publication requires checks to pass before dispatch. A policy with
`publish: true` and a reply pattern cannot share a run.

### Rust hosts

Read original JSON bytes with `TaskContract::from_json` to enforce the same
64 KiB, duplicate-field, decimal and schema checks as the CLI. Already parsed
values cannot recover discarded keys or digits.
Use `ManagedRun::set_contract(TaskContract)` before execution. The contract,
repair counters, and verification receipts are part of the durable run.
`ToolContext` carries the pinned contract and descendant-task completion view
to read-only tools. Native conditions/calculations do not execute model-written
code or spawn an external runtime.
`TaskContract::verify` checks artifacts and reports a pending reply when
configured; `verify_reply` also checks the supplied candidate text.
