# Supervised solo and swarm runs

```sh
mue run --run-file task.sqlite "Complete this task."
mue run --swarm --concurrency 4 --run-file task.sqlite "Delegate this task."
mue status --run-file task.sqlite --tree
mue resume --run-file task.sqlite
```

`ask --swarm` also selects supervised execution. Existing `ask`, `worker`, and
JSON session interfaces remain available. `--ephemeral` selects memory-only
supervision. SIGINT and a run deadline pause supervised work after cancelling
and awaiting active effects. `resume` restores the accepted input and completed
results. A hard termination leaves pending effects to the normal recovery policy.

The root is level 1. Every child can delegate until level 4; a fifth level is
rejected at the shared admission boundary. Task handoff preserves the task's
delegation floor. All actors share the model-request/token budget.

## Agent tools

- `agent_spawn`: create an owned child. Its prompt is independent of the
  parent's conversation. Read-only is the default.
- `agent_wait`: park a pending tool call until descendants finish, releasing
  model capacity. The saved wait is durable. Long reports may be excerpted.
- `agent_result`: retrieve a page of an owned agent's saved result. Continue
  at `next_offset` until it equals `total_bytes`. Both are UTF-8 byte offsets.
- `agent_status`: inspect the owned subtree.
- `agent_send`: queue bounded guidance for the recipient's next turn boundary.
- `agent_cancel`: cancel an owned descendant subtree.
- `task_handoff`: move quiescent work to an idle owned agent, with generation
  fencing and intersected capabilities.
- `swarm_set`: let the root drain/re-enable delegation within a user-granted
  swarm run. A standalone agent cannot grant itself swarm authority.

An agent ending its turn before a child's report arrives is resumed when the
report becomes available. Child reports carry their origin and remain data.

`--slm` starts with a single model slot and a limit of four agents including
the root. Between complete tool exchanges, the supervisor selects the controls
relevant to the current work. For example, `agent_wait` appears after a child
has been created, and `agent_spawn` disappears when the agent limit is reached.
The same ownership, depth and capability checks apply to every call.
Read-only children sharing a workspace omit its absolute path from `--slm`
spawn receipts and reports. Small-model reports keep the text and stop
reason and omit usage counters; `agent_result` and the saved run retain
the original result. Use `agent_wait` to collect the reports.
See [budgets and recovery](RECOVERY.md).

Writable children require a clean committed Git base and receive isolated
detached worktrees below the repository's common Git directory. The worktrees
remain available for inspection and integration. Read-only descendants inherit
their parent's workspace and cannot use tools declared to write.
With [`--write-path`](../usage.md#limit-writes-to-named-files) each grant
belongs to one workspace. Use read-only children and have the root apply
the reviewed changes. A writable child request returns `write_denied`
before any Git worktree is created.

Model requests are concurrent; each agent still uses the same sequential pure
engine. Retries, compaction, and unknown interrupted request usage consume the
run-wide budget. Token admission uses estimates; provider-reported usage is
accounted when present, so this is not an exact billing guarantee.

The NDJSON stream wraps model events with agent identity and emits committed
run events separately. A bounded live subscriber can receive `stream_gap`;
final results and durable events remain authoritative.
