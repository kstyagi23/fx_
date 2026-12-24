# Host control interfaces

## Rust

`ManagedRun` combines the pure engines, native effects, durable state, and Flow.
`ManagedConfig` supplies the model-independent engine configuration, root goal,
swarm mode, and run limits. The host supplies `ModelProvider`, `ToolRegistry`,
and `ToolContext`; credentials stay in the provider.

`ControlServer` provides a bounded authenticated loopback endpoint for a live
run. `control_request` supports pause, cancel, user messages, and swarm mode.
`watch_run` subscribes to complete state views through notifications. Control
tokens are stored in a private adjacent `.control` file and removed on shutdown.

On Unix, the CLI configures a native process guardian. Its stdin lifeline
detects supervisor death and cleans up the owned process group. A process lease
blocks recovery until cleanup finishes. Embedders can opt into this behavior
with `configure_process_guard` and the installed executable. Windows uses
native Job Objects.

## Pure C control ABI 1

`include/mue.h` exposes `mue_control_create`, `mue_control_apply`,
`mue_control_status`, `mue_control_output`, and `mue_control_free`.
Buffers and exclusive handle ownership follow the engine ABI contract.
The control interface performs no I/O and creates no threads.

Creation:

```json
{"id":"run-1","prompt":"Complete the task.","swarm":true,"tools":["read_file"]}
```

The initial root prompt can contain up to 1 MiB of UTF-8. A managed engine
also enforces its own configured `max_prompt_bytes` and context budget.
Child prompts, steering input and mailbox messages retain the 64 KiB limit.

Operations:

- `spawn`: trusted host `caller`, stable `key`, `prompt`, optional `tools`,
  and `read_only`. Returns child identity and level.
- `reserve_model` / `settle_model`: `effect` and `tokens`, with missing
  settled usage conservatively accounted.
- `finish_agent`: `agent`, `success`, and recorded `result`.
- `flow_install`: trusted `caller`, `program`, and host `now_ms`.
- `advance`: host `now_ms`; returns Flow commands with instance, instruction
  pointer (`pc`), frozen scope, and effect description.
- `flow_result`: matching `instance` and `pc`, `save`, and `value`.
- `snapshot` / `restore`: complete supervisor and Flow state.
- `publication_gate`: host-produced `evidence`, `candidate`, and `quiescent`.

Caller identity, clocks, verification evidence, and effect results come from
the host, not from model-authored arguments. Persist pending engine/control
state before performing effects, and completed results afterward. The native
Rust host supplies that persistence; custom C hosts own it.

The single-agent engine C ABI remains 1. Control state format is 3, Flow
program format is 1, and the run database format is 3. Version-1/2 control/database
state migrates on reopen. Legacy effects without a dispatch marker are treated
as potentially dispatched.

`ManagedRun::update_limits` and `update_recovery` apply explicit host changes
without resetting consumed counters. `set_contract` pins artifact acceptance
checks. Root candidates use the `verifying` agent state before task acceptance.
See [RECOVERY.md](RECOVERY.md) and [ACCEPTANCE.md](ACCEPTANCE.md).
