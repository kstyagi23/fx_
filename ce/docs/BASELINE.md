# c[e] desktop baseline

Decision date: December 9, 2026.

## Product contract

c[e] is a minimal native agent harness. The base distribution runs a complete
model/tool loop and includes file, command, and HTTP tools. External toolkits
add capabilities through explicit host interfaces.

The first platform targets are macOS, Linux, and Windows. Mobile and vehicle
hosts follow later. Rust is the implementation language. `c[e]` is the product
name and `ce` is the executable name.

The local source archive is `../../core_libfx_source`. The requested
`core_fx_source` directory is absent in this workspace. The archive currently
has no separate Git history; the containing repository had no commits when
this port began. Source
fingerprints will identify the inputs used for this port.

## Implementation order

1. Typed messages, tool contracts, and a bounded pure state machine.
2. Streaming OpenAI-compatible transport, request retry, and cancellation.
3. Native file, process, and HTTP tools.
4. Exclusive session ownership, atomic checkpoints, and interrupted-call recovery.
5. Language-neutral command toolkits and a versioned C host interface.
6. CLI and deterministic cross-platform integration tests.
7. Pinned libfx comparison with matched synthetic and credentialed workloads.

The Rust core decides; the runtime performs effects. The CLI and C hosts use
the same core. This carries forward fx rules R1.4, R1.5, R3.3, R3.4, R3.6,
R3.7, R3.9, and R4.8. Native dependencies are explicit Cargo dependencies;
the new Rust project has its own dependency contract.

Implemented behavior and per-platform verification are recorded in
[the verification report](../reports/verification/README.md). The source
archive's identity is recorded in [source-snapshot.json](source-snapshot.json).

## Source map

| Behavior | fx source | Rust owner |
| --- | --- | --- |
| Model/action loop and completion | `src/core/agent/runtime/orchestrator.zig` | `ce-core/engine.rs` |
| Tool requests, identity, and results | `src/core/agent/runtime/tool_contracts.zig`, `tool_batch.zig` | `ce-core/types.rs`, `ce-runtime/tools.rs` |
| Step limits | `src/core/config/agent_steps.zig` | `ce-core/limits.rs` |
| Bounded retry decisions | `src/core/recovery/recovery.zig` | `ce-core/recovery.rs` |
| Ambiguous calls on interruption | `src/core/continuation/continuation.zig` | `ce-core/engine.rs` |
| Host capability selection | `src/core/hosts/runtime_profile.zig` | runtime tool registration |
| Host-owned credentials and custom endpoints | `sdk/custom-provider.js` | `ce-runtime/config.rs`, `provider.rs` |
| Durable effect boundaries | `src/core/agent/runtime/journal.zig`, `sdk/engine.js` | `ce-runtime/store.rs`, `runner.rs` |
| External tool execution | `src/core/tooling/tool_dispatch.zig`, `sdk/mcp.js` | `ce-runtime/toolkit.rs` |
| Context checkpoints and safe history windows | `src/core/compactor/compactor.zig`, `window.zig`, `summarize.zig` | `ce-core/compaction.rs`, `engine.rs` |
| Model protocols and reasoning | provider/config capability machinery; current API contracts in `MODELS.md` | `ce-core/model.rs`, `ce-runtime/config.rs`, `provider.rs`, `responses.rs` |

## Architecture

Reference:

```mermaid
flowchart LR
  CLI[fx CLI / ACP] --> Zig[Shared Zig agent runtime]
  SDK[libfx JavaScript host] --> Backend[Native addon or JSPI Wasm]
  Backend --> Zig
  Zig --> Services[Host tools, provider transport, session storage]
```

Rust baseline:

```mermaid
flowchart LR
  CLI[ce CLI] --> Runtime[Native Rust runtime]
  Runtime --> Core[Pure ce-core state machine]
  C[C / Swift / other host] --> ABI[Versioned C interface]
  ABI --> Core
  Runtime --> HTTP[Streaming model transport]
  Runtime --> Tools[Native tools]
  Runtime --> Store[Locked atomic session store]
  Tools --> Toolkit[External command toolkits]
```

## Baseline semantics

- The core stores no API credentials and performs no I/O or thread creation.
- Hosts persist accepted input and pending effects before dispatch.
- Recorded tool results are retained after restart. An ambiguous call is
  replayed only when its registered contract explicitly declares idempotency.
- Unfinished model output never dispatches a tool.
- Model, tool-result, context, history, and step budgets are explicit.
- One process owns a saved session at a time.
- A command toolkit is an explicitly installed host capability, invoked with
  a versioned JSON request. It can use any executable implementation language.
- All public hosts share the core state machine. Native Rust ABI compatibility
  is not used as an extension contract.

This first baseline is a new desktop harness implementation. Port coverage and
verification results will be recorded against actual implemented behavior.
The full fx terminal UI, provider subscription login flows, distributed
durability, and its complete integration catalog are separate subsequent ports.

## Performance contract

Compare release-built ce with an exact published libfx version on this device.
Record the backend libfx actually loads. On Windows, libfx currently uses its
Node.js / JSPI WebAssembly backend, so the result measures these deployable
stacks, not an isolated Zig-versus-Rust language contest.

Both engines receive the same model, endpoint, explicit system instructions,
user task, and tool schemas. Every result must pass an outcome check. Report
failed runs separately rather than including them as fast successes.

Measure startup, initialized idle working set and CPU, active peak working set,
CPU time, wall time, request count, tool count, and reported model usage.
On Windows also collect private committed memory. CPU percentage is normalized
to one logical core, and sample interval and machine metadata are recorded.
Use several alternating repetitions and preserve raw measurements.
Each process also runs a warm follow-up turn in the same session. CPU consumed
during a fixed post-reply interval is included in an additional task-cost
metric, so deferred compilation and cleanup remain visible.

Credentials come from the user's `.env` and are excluded from source control,
logs, snapshots, and benchmark reports. Provider URLs in public reports omit
credentials, query strings, and private resource names.
