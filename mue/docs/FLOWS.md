# μe Flow v1

Flow is an embedded, deterministic interpreter for bounded workflow programs.
It uses native Rust operations and the installed tool registry.

```sh
mue flow schema
mue flow validate examples/flows/finish.json
mue run --swarm --flow examples/flows/finish.json "Complete the requested task."
```

Agents can validate, install and inspect programs with `flow_validate`,
`flow_install` and `flow_status`. `flow_cancel` is limited to optional
workflows in the caller's subtree. Cancelling an entire run is a separate
host operation. Programs are immutable: reusing an ID with different source
is rejected. The supervisor records the creator, tools, read-only authority
and delegation floor.

## Triggers

```json
{"type":"event","kind":"agent.completed","source":"root"}
{"type":"state","condition":{"op":"eq","left":{"ref":"agents.root.status"},"right":"completed"}}
{"type":"after","milliseconds":1000}
```

Event triggers observe committed events after registration, once per event
sequence. State triggers also check current state during installation and fire
on a false-to-true transition. Use a state trigger to cover already-satisfied
conditions. Timers retain their due time across restart.

`max_activations` defaults to one and is also bounded by the whole run.
`required` defaults to true: the run waits for at least one activation and its
result. A disabled, cancelled or failed required workflow prevents successful
completion. Use `required: false` for optional work an agent may stop.
`report: true` selects a completed root-owned workflow's return value as the
final report. Once a required reporter is installed, an agent cannot install
another reporter under a different ID. If the host loads several reporters,
the one with the latest completed activation by ordinal supplies the text.

## Instructions

- `set`: bind `name` to `value`.
- `parse_json`: decode text `value` into `save`, including structured reviewer replies.
- `assert`: require `condition` to be true.
- `if`: execute `then` or `otherwise` under `condition`.
- `repeat`: execute `steps` a bounded number of `times` (at most 32).
- `tool`: call installed `name` with structured `arguments`, storing into `save`.
- `invoke`: create and await an agent for `prompt`, storing its result into `save`.
- `spawn`: create an agent and store its `agent_id`, allowing parallel work.
- `join`: await an array of owned agent IDs in `agents`, storing results into `save`.
- `wake`: queue `message` for an existing owned `agent`, including the solo root.
- `wait`: suspend until `condition`, optionally bounded by `timeout_ms`.
- `delay`: suspend for `milliseconds`.
- `emit`: publish a custom `signal.*` event with `payload`.
- `return`: complete the workflow with `value`.

Both agent creation instructions default to `read_only:true`. All creation
passes through the same four-level supervisor boundary. A workflow cannot
relabel its creator or obtain a fresh resource budget.

References have the exact form `{"ref":"vars.binding.field"}`. Available roots
are `vars`, `event`, `run`, `agents`, and `tasks`. Arguments can contain nested
references. Conditions are `eq`/`ne` (`left`,`right`), `exists` (`value`),
`all`/`any` (`conditions`), and `not` (`condition`). Numeric comparisons are
`gt`, `ge`, `lt`, and `le` with `left`/`right`; `contains` takes a string/array
`collection` and an `item`. Integer comparisons preserve full integer precision.

A native tool result is `{ "ok": boolean, "value": parsed-json-or-text }`.
Check `ok` and the actual result fields. An invoked agent returns its recorded
turn result, including `text` and `stop_reason`.
A run's [`--write-path` list](../usage.md#limit-writes-to-named-files)
also applies to each native Flow write. An unlisted destination gives
the step `ok: false`. Assert `ok` for every required write. Only read-only
agent creation is available with that option.

## Example: a proposed duplicate in a ledger

In the [ledger example](../examples/flows/ledger.json) the model identifies
one repeated ID in paid records. The [contract](../examples/slm/check-ledger-id.json)
pins the input, rejects conflicting paid records for an ID and checks the
shape of `review.json`. It rejects a null or empty ID during `task_check`,
while the agent can still correct it. The [original version](../examples/slm/check-ledger.json)
accepts those values. Either file check can accept an incorrect nonempty ID.
The required workflow then:

1. Reads a fresh receipt and the proposed ID.
2. Counts paid rows for that ID and requires at least two.
3. Computes sales and refunds separately, deduplicating by ID. Each file
   calculation must use the original source hash.
4. Checks integer subtotals and that the two groups account for every
   distinct paid ID. The final calculation returns the net in cents.

The workflow assumes both categories occur and treats an empty selection
as an error. It reports a single repeated ID and aggregate counts; it
doesn't enumerate every ID. A wrong proposal can leave the artifact receipt
`verified` while the required workflow fails. Require exit 0, a `completed`
run and a `verified` receipt before using the report.
[Run the example](../usage.md#check-a-ledger-with-a-required-workflow).
In the [larger ledger tests](../reports/slm-wide/README.md#larger-ledgers),
one ID appeared twice but had only one paid row. The `copies` tool
successfully counted one match. The next assertion stopped the program
before it could issue a balance.

## Persistence and bounds

The compiled program, instruction pointer, variables, pending effect or join,
and timer are stored with the run. Trigger cursors and activations are committed
with their source events. Effects are recorded before dispatch.

Unknown interrupted non-idempotent effects fail the workflow with an
uncertain-outcome explanation. Recorded results never execute again.

Limits: 64 KiB source, 1,024 compiled instructions, 16 levels of syntax nesting,
128 interpreter instructions per scheduling slice, 256 KiB variables per
instance, and 8 MiB aggregate workflow state. Root run limits also apply.
Only `signal.*` events can be emitted by programs; verification and lifecycle
facts are produced by the host.

Unmet required conditions with no active producer leave a paused, inspectable
run. Dormant flows issue no model requests and occupy no execution slot.
