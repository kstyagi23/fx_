# μe

**Mew-ee. A small native engine for real agency.**

μe is a Rust agent harness for Windows, macOS, and Linux. It streams model
responses, runs native tools, compacts long conversations, and saves resumable
sessions. The same pure engine is available to Rust and C-compatible hosts.
Standalone and swarm share a durable supervisor; native Flow programs handle
coordination, verification, and deferred agent calls without a model watcher.

## Build and run

```sh
cargo build --workspace --release --locked
cargo run --release --bin mue -- ask --env-file ../.env "Complete this task."
```

The executable is `target/release/mue` (`mue.exe` on Windows).

```dotenv
MUE_BASE_URL=https://your-provider.example/v1
MUE_API_KEY=your-key
MUE_MODEL=your-model
MUE_CONTEXT_WINDOW=131072
MUE_API=chat_completions
```

Set the context window to the model's actual token capacity. Chat Completions
and Responses are supported, including reasoning configuration and replay.
See [model configuration](docs/MODELS.md).

`MUE_*` variables take precedence over their legacy `CE_*` equivalents.
`LLM_*` and `OPENAI_*` aliases also work. Explicit CLI options take precedence.
The host reads `.env` from the current directory or its parent, or the selected
`--env-file`. Credentials stay in the transport, outside saved engine state.

## Standalone

```sh
mue
mue --swarm
mue ask --workspace ./project "Implement the requested change and verify it."
mue ask --json --ephemeral --tools none "Explain this expression."
mue ask --events --session example "Create and verify an example file."
mue resume --session example
mue tools
```

Native tools include bounded file reads, atomic writes, exact edits, validated
unified patches, glob/regex search, directory listing, process execution, and
HTTP requests. `--tools` selects capabilities.
File tools use the configured workspace. Native commands run with the host
user's OS authority; workspace path checks are not an OS sandbox.

Commands have bounded output and deadlines, with process-tree cancellation.
Long histories use non-destructive context checkpoints; see
[compaction](docs/COMPACTION.md).

Sessions use the platform state directory under `mue/sessions`. Select an
existing checkpoint with `--session-file`, or use `--state-dir`.
Use `--ephemeral` for memory-only work.

## Expansion and embedding

Supervised runs add durable coordination and optional four-level delegation:

```sh
mue run --run-file task.sqlite "Complete this task."
mue run --swarm --run-file swarm.sqlite "Delegate and complete this task."
mue status --run-file swarm.sqlite --tree
mue resume --run-file swarm.sqlite
```

See [swarm execution](docs/SWARM.md) and [durable storage](docs/RUNS.md).
Version 0.3 adds [configurable durable retries and budget-aware completion](docs/RECOVERY.md),
plus [native exact calculations and acceptance contracts](docs/ACCEPTANCE.md).
Agents can install native event-driven programs using μe Flow:

```sh
mue flow validate examples/flows/finish.json
mue run --swarm --flow examples/flows/finish.json "Complete this task."
```

See [Flow syntax, triggers, and recovery](docs/FLOWS.md).
The [Git workflow](docs/GIT_WORKFLOWS.md) adds semantic milestone commits,
commit-bound verification, a deferred finisher, and guarded publication.

Command toolkits are installed through explicit versioned manifests:

```sh
mue ask --toolkit examples/toolkits/arithmetic/manifest.json \
  --tools sum_numbers "Sum 3, 8, 13, 21, and 34."
```

Toolkit requests and responses are JSON, with stable call identities, bounded
output, and explicit replay contracts. The example toolkit uses Python; the
harness itself has no scripting-runtime dependency.

- Rust: `mue-core::Engine`, `mue-runtime::run_turn`.
- C: [include/mue.h](include/mue.h), ABI 1.
- Stdio: `mue worker --events`, accepting NDJSON `prompt`, `resume`, `status`,
  `cancel`, `reset`, and `shutdown` commands.

See [host contracts](docs/HOST_API.md) and [migration](docs/MIGRATION.md).
The [control API](docs/CONTROL_API.md) covers supervised Rust/C hosts.
The [terminal workbench](docs/WORKBENCH.md) covers live inspection, background
runs, user steering, pause, and cancellation.

## Development

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --workspace --release --locked
python -m pip install -r scripts/requirements.txt
python scripts/verify.py
python tests/tla/check.py --download
```

Tests use local scripted providers. Python and Java are development tools, not
runtime dependencies. Native platform checks run in the desktop CI matrix.
See [architecture contracts](docs/BASELINE.md) and
[verification](reports/verification/README.md).

Licensed under Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The [0.2.0 measurements](reports/native-0.2.0/README.md) include standalone,
four-level swarm, and 64 dormant-workflow workloads.
The [live cross-domain evaluation](reports/domains-2026-12-09/README.md) covers
five standalone/swarm task pairs, per-task CPU/RAM, and direct artifact reviews.
The [0.3 rerun and comparison](reports/domains-0.3.0/README.md) records improved
completion alongside remaining coordination, calculator, cache, and prose issues.
