# c[e]

A minimal native agent harness with external expansion toolkits.

The desktop baseline is implemented in Rust and targets Windows, macOS, and
Linux. It runs the model/tool loop, streams replies, performs native file and
process operations, compacts long conversations, and saves resumable sessions.
It supports OpenAI-compatible Chat Completions and Responses, including reasoning
configuration and reasoning-state replay. The core can also be embedded
through Rust or a versioned C interface.

The agreed product boundaries, source map, and benchmark methodology are in
[docs/BASELINE.md](docs/BASELINE.md). This is a behavioral port of the relevant fx
agent machinery; the feature coverage below describes this implementation.

## Build and run

Use Rust 1.97.1, the toolchain used for this baseline:

```sh
cargo build --workspace --release --locked
cargo run --release --bin ce -- ask --env-file ../.env "Reply with a short greeting."
```

The executable is `target/release/ce` on macOS/Linux and
`target/release/ce.exe` on Windows. `ce --help` lists commands and options.

Provider configuration:

```dotenv
LLM_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=your-key
LLM_MODEL_ID=your-model
CE_CONTEXT_WINDOW=131072
# Optional: responses or chat_completions (default)
CE_API=chat_completions
# Optional, if the model supports this effort:
# CE_REASONING=medium
```

Set the context window to the model's documented total capacity in **tokens**.
The CLI requires it. `--max-output-tokens` reserves both reasoning and visible
output. Base URLs and full `/chat/completions` or `/responses` URLs are accepted;
a full endpoint selects the protocol. The provider must support text and, for
tool tasks, function calls.

Use `--config model.json` for a reusable profile. Full configuration, protocol
differences, reasoning parameters and documentation sources are in
[docs/MODELS.md](docs/MODELS.md).

The CLI reads `.env` in its current directory, then its parent, or an explicit
`--env-file`. Process environment values override the file. CLI options
override both. The file is parsed into host configuration; its values are
not exported to tool processes.

Aliases, in precedence order:

| Setting | Names |
| --- | --- |
| API base | `CE_BASE_URL`, `LLM_BASE_URL`, `OPENAI_BASE_URL` |
| Model | `CE_MODEL`, `CE_MODEL_ID`, `LLM_MODEL_ID`, `LLM_MODEL`, `OPENAI_MODEL` |
| Credential | `CE_API_KEY`, `LLM_API_KEY`, `OPENAI_API_KEY`, `AZURE_OPENAI_API_KEY` |
| Protocol | `CE_API`, `LLM_API`: `chat_completions` or `responses` |
| Context tokens | `CE_CONTEXT_WINDOW`, `LLM_CONTEXT_WINDOW` |
| Reasoning effort | `CE_REASONING`, `LLM_REASONING`, optional |
| Chat output-limit field | `CE_OUTPUT_LIMIT_FIELD`: `max_completion_tokens` (default) or `max_tokens` |
| Temperature | `CE_TEMPERATURE`, optional; omitted by default |

The host attaches credentials to model requests. Provider credentials are
held by the transport and are excluded from core configuration and checkpoint
metadata.

## Base capabilities

```sh
ce ask --workspace ./project "Read the files and implement the requested change."
ce ask --json --ephemeral --tools none "Explain this expression in one sentence."
ce ask --events --session example "Create a small example file and verify it."
ce resume --session example
ce tools
```

Running `ce` without a command starts a line-oriented conversation. `/quit`
exits, and `/resume` continues an interrupted turn.

The base tools are:

- `read_file`: bounded file reads with byte-offset continuation.
- `write_file`: atomic UTF-8 file replacement.
- `edit_file`: replacement of exactly one matching string.
- `list_directory`: bounded directory listing.
- `run_command`: native `cmd.exe` on Windows or `/bin/sh` on macOS/Linux.
- `http_request`: bounded HTTP(S) requests.

`--tools read_file,write_file` selects an explicit capability set.
`--tools none` creates a text-only harness. File tools resolve paths within
`--workspace`; `--system-paths` permits other paths. Commands run with the
host user's OS authority and use the workspace as their current directory.
The workspace path check is a file-tool policy, not an OS process sandbox.

Commands have bounded output and deadlines. Cancellation and timeout terminate
their Windows Job Object or Unix process group and await cleanup. Tool
processes receive no inherited provider credential variables from the known
configuration aliases.

## Sessions and recovery

By default, sessions are stored under:

- Windows: `%LOCALAPPDATA%/ce/sessions`
- macOS: `~/Library/Application Support/ce/sessions`
- Linux: `$XDG_STATE_HOME/ce/sessions`, or `~/.local/state/ce/sessions`

Use `--session-file` or `--state-dir` to select storage. Use `--ephemeral` for
an in-memory conversation.

The runtime acquires an OS-backed exclusive lock. It persists accepted input,
pending effects, and completed results with atomic, synchronized replacement.
After an abrupt exit, `ce resume` restores the accepted prompt and completed
tool results. A pending tool is automatically repeated only when its installed
contract declares `idempotent: true`; otherwise the model receives an
ambiguous-outcome notice.

Explicit cancellation ends the current turn and fills remaining tool-result
identities with cancellation notices. An interrupted OS operation may already
have performed effects; cancellation does not undo them.

Saved format version 2 belongs to c[e]; version-1 snapshots migrate on load.
fx/libfx snapshots use different formats. A session records its model, API,
reasoning settings and tool contracts; incompatible selections are rejected.
The context capacity can be corrected when reopening.

## External toolkits

Install a command toolkit with a manifest:

```sh
ce ask --toolkit examples/toolkits/arithmetic/manifest.json \
  --tools sum_numbers "Use sum_numbers to sum 3, 8, 13, 21, and 34."
```

The example uses Python's standard library. Toolkit implementations can use any
language that accepts stdin and writes stdout. Each call starts the configured
program on demand. Its stdout is a single versioned JSON response; diagnostic
text belongs on stderr.

Request:

```json
{"version":1,"id":"call-1","tool":"sum_numbers","input":{"numbers":[3,8]},"context":{"workspace":"/work"}}
```

Response:

```json
{"version":1,"id":"call-1","result":{"sum":11}}
```

Failure:

```json
{"version":1,"id":"call-1","error":"numbers must be finite"}
```

The success `result` may be any JSON value, including `null`.

The toolkit validates its own input schema. The host validates protocol
version, response identity, JSON framing, output size, process lifetime, and
its registered capability set. Use `{toolkit_dir}/file` in manifest arguments
to refer to a file beside the manifest.

This protocol is c[e] command-toolkit version 1. An MCP client adapter is a
subsequent integration; the command-toolkit protocol does not claim MCP
compatibility.

## Embed the core

- **Rust:** `ce-core::Engine` implements the state machine. `ce-runtime`
  provides model transport, native tools, the `Tool` and `ModelProvider`
  interfaces, and `run_turn`.
- **C-compatible hosts:** build `ce-ffi` and include
  [include/ce.h](include/ce.h). The native library is `ce_ffi.dll`,
  `libce_ffi.dylib`, or `libce_ffi.so`.

The C interface returns actions through a JSON envelope. A host submits a
prompt, requests the next action, persists the pending state, performs the
model request or tool call, and supplies its result. The same core handles
the CLI's transitions. Each handle has one owner; hosts serialize access.

The C interface owns no model client, filesystem, threads, or executor. This
lets an application supply platform services and native toolkit callbacks
directly.

The full operation and ownership contract is in
[docs/HOST_API.md](docs/HOST_API.md). A Rust embedding example is in
`crates/ce-runtime/examples/embedded.rs`.

## Stdio host protocol

`ce worker --ephemeral --events` emits `ready`, then reads NDJSON commands:

```json
{"type":"prompt","text":"Complete this task."}
{"type":"status"}
{"type":"cancel"}
{"type":"shutdown"}
```

`cancel` and `status` are handled during an active turn. Another prompt while
busy receives a `busy` error. `reset` starts a fresh conversation, and `resume`
continues a restored interrupted turn.

Events include `model_start`, `text_delta`, `reasoning_delta`, `text_reset`,
`model_retry`, `tool_start`, `tool_end`, `compaction_start`, `compaction_end`,
and `turn_end`. A `text_reset` means
provisional text from an interrupted model request is being replaced by a retry.

## Resource limits

The core has explicit limits for model steps, prompt/output bytes, tool calls,
tool results, context, and saved history. Above 80% of usable input by default,
it checkpoints a model-written summary and retains recent complete exchanges.
The current user prompt remains exact, and tool-call/result pairs stay together.
Explicit provider context-length errors also trigger bounded compaction recovery.

Original history remains intact in the saved session, with a separate default
cap of 8 MiB / 4096 messages. Context token counts are calibrated estimates;
oversized irreducible input still returns `context_limit`. Summaries use the
configured model and their usage is included in turn totals.
See [docs/COMPACTION.md](docs/COMPACTION.md) for budgets, failure behavior and
snapshot migration.

The CLI uses a current-thread async executor and a blocking pool capped at four
workers. Embedding hosts choose their own executor. Toolkits start only when
called. Local inference belongs to an optional provider/toolkit and has its own
resource budget.

## Verification

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --workspace --release --locked
python -m pip install -r scripts/requirements.txt
python scripts/verify.py
python tests/tla/check.py --download
```

The black-box checks run the release binary and C library against a local
scripted provider. They cover file effects, saved history, streaming failures,
retry classification, unknown tools, a Python toolkit, model cancellation,
hard process termination and recovery, and exclusive session ownership.
They also check process-tree cleanup on tool cancellation and timeout, and
bounded external-tool output. The effect-recovery TLA+ model must pass while
both planted defects produce counterexamples.

The CI workflow at `../.github/workflows/ce-desktop.yml` runs native builds and
these checks on Windows, macOS, and Linux. Platform verification status is
recorded separately from target support in the baseline report.

## Compare with libfx

```sh
npm --prefix benchmarks ci
python -m pip install psutil
python benchmarks/measure.py --mode both --env-file ../.env \
  --context-window 131072 \
  --output reports/my-baseline
python benchmarks/report.py reports/my-baseline/results.json
```

Use a new output directory, or add `--resume` with the same settings after an
interruption. The benchmark runs matched synthetic and
live text/file-tool tasks in alternating order. It records raw RAM/CPU samples,
validation results, usage, versions, and summary CSV/JSON. See
[docs/BASELINE.md](docs/BASELINE.md) for interpretation and comparison scope.

The original, pre-compaction device comparison is
[reports/baseline-2026-12-09-final/README.md](reports/baseline-2026-12-09-final/README.md).
Its executable hash identifies that earlier build; these feature changes have
not been included in those historical measurements.
Run `python benchmarks/test-worker.py` to verify that the adapters distinguish
interim tool-step commentary from the final answer.

## Attribution

The behavior is translated and adapted from Vercel's
[fx](https://github.com/vercel-labs/fx), under Apache-2.0.
See [NOTICE](NOTICE) and [LICENSE](LICENSE).
