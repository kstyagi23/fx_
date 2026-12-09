# Terminal and background operation

`mue` starts a supervised conversation. `/swarm on` enables four-level
delegation for the next goal; `/swarm off` selects solo mode. `/new` starts
fresh conversation context and `/quit` exits. Each accepted goal has its own
run record and budget. Explicit legacy `--session` options retain the JSON
conversation interface.

```sh
mue run --swarm --detach "Implement and verify this change."
mue runs
mue status --run-file /path/to/run.sqlite --watch
mue message --run-file /path/to/run.sqlite "Also cover the empty-input case."
mue swarm off --run-file /path/to/run.sqlite
mue pause --run-file /path/to/run.sqlite
mue resume --run-file /path/to/run.sqlite
mue cancel --run-file /path/to/run.sqlite
mue explain --run-file /path/to/run.sqlite
```

The detached launcher waits for readiness and prints the run/log paths.
Watch uses event-driven state notifications. A terminal view owns the alternate
screen while active and restores it on exit. `--json` provides machine-readable
state instead.

User messages enter a separate durable inbox and are applied at a complete
model/tool exchange boundary. Pausing acknowledges after active effects have
settled. Cancellation has its own durable requested/terminal states and
cancels descendants and workflows.

`explain` exposes parked joins, workflow instruction pointers, pending waits,
and failure reasons. `agent_result` gives models bounded access to retained
child results.

Native `glob_files`, `search_files`, and `apply_patch` complement the original
file tools. Search skips generated/hidden trees by default and bounds traversal,
scanned bytes, patterns, and results. Patches validate complete unified hunks
before atomically replacing a file. Workspace `AGENTS.md` files are loaded
within the repository boundary.

On a model error, uncertain external outcomes remain recorded. Run-level token
admission and cumulative requests include all descendants and compaction.
