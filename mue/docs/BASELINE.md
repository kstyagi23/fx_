# μe architecture contracts

μe is a native agent runtime. The display name is **μe**, pronounced Mew-ee;
the executable and package spelling is `mue`.

## Ownership

- `mue-core`: pure single-agent state machine, messages, limits, compaction,
  and recovery. No I/O, credentials, executor, or worker threads.
- `mue-control`: pure supervision, task ownership, budgets, and Flow programs.
- `mue-runtime`: model transport, native effects, processes, persistence,
  scheduling, and toolkit adapters.
- `mue-cli`: configuration, interactive and NDJSON presentation.
- `mue-ffi`: versioned opaque C interfaces.

## Execution contracts

- Persist accepted input and pending effects before dispatch.
- Retain completed results after restart.
- Replay an uncertain effect only under an explicit idempotency contract.
- Never execute tools from incomplete model responses.
- Bound model input, output, history, tools, queues, and expansion.
- One process owns a saved session or run at a time.
- Keep credentials out of core configuration, diagnostics, and checkpoints.
- Treat command toolkits as explicitly installed capabilities.
- Keep snapshot, workflow, storage, and public protocol versions independent.

Swarm expansion counts the root as level one and ends at level four.
Deferred actions retain their origin's scope and remaining delegation depth.
Children share run-wide budgets. Waiting work releases execution capacity.

## Verification

Use deterministic providers and temporary workspaces for integration checks.
Verify actual files and repository effects, not only model claims.
Run native CI on Windows, macOS, and Linux. Cross-compilation is reported
separately from native execution.

Performance reports identify the exact executable and workload. Measure
startup, idle and active memory, CPU, wall time, usage, and recovery. Record
failed runs separately and preserve raw measurements. Live model workloads
require explicit credentials and bounded resource use.

Public host behavior is specified in [HOST_API.md](HOST_API.md).
