# Desktop core verification

Verification date: December 9, 2026.

## Executed on this Windows x64 device

- `cargo clippy --workspace --all-targets --locked -- -D warnings`: passed.
- `cargo fmt --all -- --check`: passed.
- `cargo test --workspace --locked`: 41 tests passed (24 core, 17 runtime).
- `cargo build --workspace --release --locked`: passed.
- `python scripts/verify.py`: 22 executable/shared-library integration tests passed.
- `python tests/tla/check.py --download`: correct model passed; both planted bugs
  were detected through their expected invariant violations.
- The original baseline build completed a real request using the user's `.env`.
  This model/compaction update was exercised with deterministic loopback servers
  for both supported protocols; no live model evaluation was repeated.
- Both benchmark adapters pass the scripted interim-commentary/final-answer
  contract check in `benchmarks/test-worker.py`.

The integration suite exercises the actual release executable, HTTP transport,
file writes, session checkpoints, OS file locks, external Python toolkit
processes, and native C interface. It includes hard process termination during
a model request, recovery of the original accepted prompt, cancellation of
HTTP transport, process-tree termination on cancellation and timeout, and
rejection of oversized toolkit output. New cases cover Chat and Responses
reasoning, JSON/SSE transport, opaque item replay after reopening, compaction
under both protocols, five consecutive compaction cycles, provider overflow,
failed summaries, hidden summary streaming, and hard termination during compaction.

The TLA+ check is an abstract effect/recovery-policy model, complemented by
the implementation tests. The unchanged model and both mutants passed their
expected outcomes again; see [compaction-model-check.json](compaction-model-check.json).
It models effect recovery, not summary quality or the complete compaction algorithm.

## Current model/compaction build

- `ce.exe`: 4,645,376 bytes; SHA-256
  `7e535bfd6db2fcef0deb0e3ae75854481dd8bf1e6b6b35f2f13832fbd6357b23`.
- `ce_ffi.dll`: 716,800 bytes; SHA-256
  `89b25699cdc5cfee1875deb30cfae7aa8c81ae2fb2597e6f798e2c8dde87e17e`.
- Snapshot format: 2, with version-1 migration. C ABI: 1.
- Exact credential scan over 140 public workspace files: zero matches.

Configuration and checked API sources are in [MODELS.md](../../docs/MODELS.md).
Compaction budgets and migration are in [COMPACTION.md](../../docs/COMPACTION.md).

## Target coverage

| Target | Evidence obtained here | Native runtime qualification |
| --- | --- | --- |
| Windows x64 | Release build, unit/integration tests, live requests, resource measurements | Exercised on this device |
| Linux x64 | Entire workspace, tests, and examples pass `cargo check --all-targets --target x86_64-unknown-linux-gnu` | Pending execution on Linux |
| macOS ARM64 | Entire workspace, tests, and examples pass `cargo check --all-targets --target aarch64-apple-darwin` | Pending execution on macOS |
| macOS x64 | Entire workspace, tests, and examples pass `cargo check --all-targets --target x86_64-apple-darwin` | Pending execution on macOS |

Cross-target checks used Rust 1.97.1 and the existing local C cross-compiler
for `ring`'s C/assembly dependency. Windows release builds used the installed
MSVC toolchain. These checks type-check the target-specific code and compile
the C dependency; they do not link and execute a complete macOS/Linux release.

The native CI matrix is configured in
`../../../.github/workflows/ce-desktop.yml`. Remote CI was not run during this
local task. WSL on this machine reports `REGDB_E_CLASSNOTREG`, and no separate
macOS host is available in this session.

## Port coverage

The implemented baseline includes the shared model/tool loop, streaming
transport, bounded retry and continuation, tool identity handling, native
tools, local session ownership and recovery, command-toolkit expansion, and
Rust/C/stdio host interfaces. The current update adds typed model configuration,
Chat Completions and Responses transports, reasoning-state preservation, and
non-destructive model-assisted context checkpoints.

Intentional first-baseline differences from the full fx product:

- A bounded 32-model-step default.
- Sequential tool dispatch.
- Conservative output-limit handling: no tool call from a cut-off response runs.
- A c[e]-owned versioned snapshot format.
- Context checkpoints with exact current prompts and complete tool exchanges;
  original history remains separately bounded and preserved.
- A native line-oriented CLI and NDJSON host, with command-toolkit protocol v1.

Full terminal rendering, ACP conformance, MCP adapters, subagent orchestration,
images, provider subscription sign-in, and distributed durable scheduling are
not part of this first core/expansion baseline.

## Performance evidence

The historical first-baseline comparison is the successful repeated run under
`../baseline-2026-12-09-final/`. Development smoke measurements are retained
separately. The comparison measures matching common workloads rather than
full-product feature parity.

Those measurements identify the earlier executable by hash and do not measure
the current model/compaction build. The current update has not been re-benchmarked.

The final measurement run uses the rebuilt executable after the explicit-null
toolkit-result fix. Earlier measurements, including the adapter correction's
superseded trials, remain under `../baseline-2026-12-09/` for audit.
The final run passed all 24 process trials and all 48 first/warm task
executions.
