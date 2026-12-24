# μe

**Native research. Durable execution.**

μe—pronounced **Mew-ee**, invoked as `mue`—is a Rust research and agent engine
for work that needs more than a chat response. It helps agents inspect evidence,
run tools and exact calculations, produce reviewable artifacts, and continue
interrupted work from saved checkpoints.

**Windows · macOS · Linux · Rust · Ollama · OpenAI-compatible models · Apache-2.0**

[Complete usage guide](usage.md) · [Quick start](#quick-start) ·
[Skills and MCP](#skills-mcp-and-toolkits) · [Research reports](#research-and-evidence) ·
[Embedding](#architecture-and-embedding)

## Why μe?

Research is a workflow: collect evidence, compare explanations, compute results,
check the deliverable, and record what remains uncertain. μe supplies the native
execution and recovery layer around a configurable language model.

| Capability | What it provides |
| --- | --- |
| Evidence collection | Bounded file reads, local retrieval with line references, glob/regex search, directory listing, HTTP requests, and explicitly configured MCP tools. |
| Reviewable outputs | Atomic writes, exact edits, validated unified patches, optional [file permissions](usage.md#limit-writes-to-named-files) and durable tool results. |
| Native verification | Exact rational arithmetic, row filtering and deduplication, and user-pinned artifact, JSON, calculation and reply checks. |
| Long-running work | Context compaction, saved conversations, durable supervised runs, and conservative recovery of interrupted effects. |
| Bounded collaboration | Solo execution or up to four delegation levels, with shared request/token budgets and read-only reviewers by default. |
| Deterministic coordination | Event-, state-, and timer-driven μe Flow programs; waiting workflows do not require a model watcher. |
| Extensibility | Agent Skills, command toolkits, and MCP clients over stdio or Streamable HTTP. |
| Integration | Terminal, JSON, NDJSON worker, Rust, and versioned C interfaces sharing the same core. |

μe does **not** bundle a model or replace expert judgment. Current-source
discovery requires accessible URLs or a configured search-capable MCP server;
there is no built-in search engine or browser.

## Quick start

### 1. Build or use a native package

From this repository's `mue/` directory:

```sh
cargo build --workspace --release --locked
```

The executable is `target/release/mue` on macOS/Linux or
`target/release/mue.exe` on Windows. The workspace declares Rust 1.89 as its
minimum; the native CI toolchain is 1.97.1. Building also requires the platform's
native C compiler/linker.

Native archives produced by `scripts/package.py` need no Rust installation.
The engine has no Node.js or Python runtime dependency; tools and external
servers may have their own requirements.

The examples below assume `mue` is on `PATH`. Otherwise substitute
`./target/release/mue` or `.\target\release\mue.exe`.

### 2. Configure a model

**Local Ollama.** With Ollama running and `lfm3:latest` installed, try:

```sh
mue ask --ollama lfm3:latest --slm --ephemeral --tools calculate "Use calculate to multiply 19.95 by 7. Return only the total."
```

`--ollama` connects directly to `127.0.0.1:11434/api/chat`, skips provider
environment settings and requests a 16,384-token window. Use
`--context-window 4096` for a smaller allocation. `--slm` is an independent
small-model preset with short instructions, bounded results and five read-only
built-ins. For an edit, select the tools and destination explicitly:
`--tools read_file,edit_file --write-path src/main.py`. This replaces the
default tool set. Repeat `--write-path` for each additional file. Without
that option, an editing tool can change other files in the workspace.
In the [C migration tests](reports/slm-wide/README.md#restricting-writes-on-the-same-build),
the host blocked seven attempts to overwrite public headers. Both
proposed migrations still contained errors. Review the allowed files too.
See [local setup and limits](usage.md#local-ollama-and-small-models),
[look up an identifier in a large file](usage.md#retrieve-evidence-from-one-file)
or verify [an invoice](usage.md#check-a-local-models-work) or
[a filtered total](usage.md#check-a-filtered-total). For a recurring
procedure, try [checking a ledger with a required workflow](usage.md#check-a-ledger-with-a-required-workflow).
The [LFM3 capability report](reports/slm-wide/README.md) covers filled
32K–128K windows, code changes, SQL, multi-file tasks and delegation.

**Which settings helped on this machine?** The [Windows build](reports/slm-wide/README.md#checks-on-the-windows-build)
(`e07b6d68`) passed **17/19** short tasks at 4K on two seeds, up from
8/19 and 9/19 on the original configuration. Each set of 19 took about
47 seconds, down from 232 and 235 seconds. The harness, API and model
settings changed together. At 16K the model passed **18/19** with seven
explicitly granted tools, including all six file deliveries. The default
read-only tools passed **14/17** on an overlapping set of tasks.

- **Give each task a narrow scope.** With named output files the model
  passed [5/6 supervised tasks](reports/slm-wide/README.md#six-supervised-tasks-with-and-without-file-restrictions)
  at both seeds, including a Python edit, a SQL join, tracing across three
  logs and collecting two delegated reports. Both runs calculated and
  wrote the correct tariff but reread only 20 of 22 bytes. For numeric
  reports, [give the expression and ask for a full readback](reports/slm-wide/README.md#reading-the-whole-file).
- **Retrieve evidence by name or ID.** On a [117,841-token inventory](reports/slm-wide/README.md#filled-windows-on-the-windows-build)
  the Windows build got 2/7 answers right with the full document. A 4K
  runner answered 6/7 with selected lines and named JSON fields in five
  seconds, and 7/7 with `search_files` and thinking in 114 seconds. Check
  the source lines even when the JSON is valid. The optional
  [Python citation example](usage.md#look-up-a-cited-line) found all
  eight present items in one set at both seeds, but cited flashlights
  for a missing charger. It passed [3/6 and 4/6 on different questions](reports/slm-wide/README.md#query-expansion-and-citations).
- **Allow more time for difficult decisions.** On [13 harder tasks](reports/slm-wide/README.md#thirteen-harder-tasks)
  the preceding build (`cc19f1c8`) passed 4/13 without thinking at both
  seeds and 8/13 with thinking at seed 42. The median rose from 16 to 42
  seconds. The six-job schedule failed in all three runs.
- **Check business rules in the host.** At both seeds the model found a
  repeated paid ID on four small ledgers and just one of four
  [larger ledgers](reports/slm-wide/README.md#larger-ledgers). Sorting a
  copy by status and ID raised that to 4/4 at both seeds. The required
  workflow rejected all six wrong proposals from the original order,
  even though their files passed the contract.

**OpenAI-compatible endpoint.** Create a private `model.env`:

```dotenv
MUE_BASE_URL=https://your-provider.example/v1
MUE_API_KEY=your-key
MUE_MODEL=your-model
MUE_CONTEXT_WINDOW=131072
MUE_API=chat_completions
```

Replace the endpoint, key, model, and **context window with your deployment's
actual values**. The window includes input and generated reasoning/output.
Use `MUE_API=responses` for a compatible Responses endpoint.

```sh
mue ask --env-file model.env --ephemeral --tools none "Outline a reproducible plan for comparing two storage engines."
```

CLI options override environment settings, which override the JSON model
profile. Without `--env-file`, μe checks `.env` in the CLI's current directory,
then its parent. Keep credentials outside the research workspace where possible.
See [model setup](usage.md#model-configuration).

### 3. Work with evidence and artifacts

Create `research/` and put the relevant documents or data there:

```sh
mue run --env-file model.env --workspace ./research --run-file research.sqlite --tools list_directory,read_file,search_files,calculate,write_file --write-path report.md "Compare the approaches described in the provided files. Write report.md with findings, source references, calculations where appropriate, and limitations."
mue status --run-file research.sqlite --tree
```

For a model-selected multi-reviewer workflow:

```sh
mue run --env-file model.env --workspace ./research --swarm --run-file review.sqlite --tools list_directory,read_file,search_files,calculate,write_file --write-path report.md "Collect the evidence, delegate source-quality and numerical checks to separate read-only reviewers, integrate their findings, and write report.md. Report any incomplete reviews."
```

Swarm mode enables delegation; it does not guarantee that a model follows a
requested review protocol. Inspect the agent tree and final reports.

## Choose the right interface

| Need | Command |
| --- | --- |
| Interactive supervised research | `mue` or `mue --swarm` |
| One agent task | `mue ask "Your question"` |
| A named saved conversation | `mue ask --session study "Your question"` |
| A durable, inspectable task | `mue run --run-file study.sqlite "Your question"` |
| Resume interrupted or paused work | `mue resume --session study` or `mue resume --run-file study.sqlite` |
| Background execution | `mue run --detach --run-file study.sqlite "Your question"` |
| Live status and steering | `mue status --run-file study.sqlite --watch` and `mue message --run-file study.sqlite "Guidance"` |
| Native tool inspection | `mue tools` |
| Structured application integration | `mue worker`, `--json`, or `--events` |

Interactive mode supports `/swarm on`, `/swarm off`, `/new`, and `/quit`.
Continue a **completed** named conversation with another `ask`; `resume` is for
an interrupted turn. Use `pause` and `cancel` with live supervised runs.

See [run modes](usage.md#run-modes), [storage and recovery](usage.md#sessions-storage-and-recovery),
and the [full command reference](usage.md#command-reference).

## Skills, MCP, and toolkits

All extensions are explicitly enabled.

```sh
mue skills --skills-dir examples/skills
mue ask --skills-dir examples/skills "Review the current code changes."
mue tools --mcp-config examples/mcp/echo/config.json
mue ask --mcp-config examples/mcp/echo/config.json --tools mcp_echo_echo "Echo Hello."
mue ask --toolkit examples/toolkits/arithmetic/manifest.json --tools sum_numbers "Sum 3, 8, 13, 21, and 34."
```

- **Agent Skills:** discover metadata first; load `SKILL.md` instructions and
  supporting resources on demand. `--skills` enables trusted project/user roots.
- **MCP:** the official Rust SDK, `rmcp` 3.13.0, adapted to the native registry.
  Tool discovery, structured results, deadlines, and conservative replay
  contracts work over stdio and Streamable HTTP.
- **Command toolkits:** versioned JSON manifests expose explicitly installed
  processes through μe's own JSON-over-stdio protocol—not MCP.

The sample MCP server and toolkit require Python; Markdown skills do not.
MCP currently exposes tools only: OAuth login, resource/prompt APIs, tasks, and
live registry updates are not implemented. See [usage](usage.md#agent-skills)
and [adapter contracts](docs/SKILLS_MCP.md).

## Verification and native workflows

For deliverables with testable requirements, pin an acceptance contract:

```sh
mue run --workspace ./research --contract acceptance.json --run-file checked.sqlite "Produce the required analysis and run task_check before finishing."
```

A `verified` receipt means the **declared checks** passed for the recorded
artifact hashes. It does not certify every factual statement or citation.
For automation, require a successful exit, `status: "completed"` and
`verification.status: "verified"` on a contracted run. A required workflow
can still reject a proposal after it passes the file checks.

μe Flow handles native coordination and deferred reviews:

```sh
mue flow validate examples/flows/finish.json
mue run --swarm --flow examples/flows/finish.json --run-file workflow.sqlite "Complete the task and have the finisher inspect the result."
```

For engineering research, [Git workflows](docs/GIT_WORKFLOWS.md) add isolated
worktrees, reviewed milestones, commit-bound checks, and guarded publication.
Only supply a publishing Git policy when you intend to authorize a push.

## Research and evidence

μe is developed with reproducible fixtures, live cross-domain evaluations,
preserved artifacts, and explicit reporting of failures.

| Report | Scope |
| --- | --- |
| [Native 0.2.0 measurements](reports/native-0.2.0/README.md) | Synthetic local-provider startup, solo/swarm, and dormant-workflow measurements. |
| [Five-domain evaluation](reports/domains-2026-12-09/README.md) | Software, analytics, finance, logistics, and research-synthesis task pairs with artifact reviews and CPU/RAM traces. |
| [0.3 rerun and comparison](reports/domains-0.3.0/README.md) | Delivery improvements alongside remaining coordination, calculator-interface, cache, and prose-quality issues. |
| [Local LFM3-1.7B](reports/slm-lfm3/README.md) | At 4K with seven tools on 19 short tasks, the original passed 8 and 9 across two seeds. Native Ollama with `--slm` passed 17 on each. Includes default read-only runs, regressions and timing. |
| [Larger contexts and harder tasks](reports/slm-wide/README.md) | Measured recall with large inputs, file retrieval, independent checks of generated code and data, supervised work and new tasks reserved for the selected build. |
| [Verification record](reports/verification/README.md) | Executable/C checks, Rust tests, recovery models, and platform qualification. |

To inspect the LFM3 evidence without a model server, run
`python scripts/slm_reports.py --details` from the package or checkout.
Add `--build scoped` for tests of the build with file permissions.
Add `--case energy` to compare a single task across settings.
See [how to reproduce the scores](usage.md#evaluate-the-engine-itself).
Each result applies to its named executable, model and workload. Local resource measurements do
not include remote model-serving hardware. Research and development reports
are repository resources; native archives contain only their selected contents.

## Architecture and embedding

```text
mue-cli / Rust host           C-compatible host
          │                          │
      mue-runtime                 mue-ffi
          └────────────┬─────────────┘
              mue-core + mue-control
                pure state machines
```

- **Rust:** `mue-core::Engine`, `mue-runtime::run_turn`, and `ManagedRun`.
- **C:** [include/mue.h](include/mue.h); engine and control ABIs remain version 1.
- **Stdio:** `mue worker` accepts NDJSON `prompt`, `resume`, `status`, `cancel`,
  `reset`, and `shutdown` commands.

The runtime supplies transport, tools, storage, scheduling, and adapters.
C hosts supply their own I/O through the opaque boundary. Hosts own credentials;
the core owns decisions, budgets, and recovery policy. See [embedding](usage.md#automation-and-embedding),
[host contracts](docs/HOST_API.md), and [control interfaces](docs/CONTROL_API.md).

## Safety and current limits

- Native commands and MCP servers use the host user's OS authority. Workspace
  file checks are **not an OS sandbox**; restrict capabilities and trust extensions.
- Completed tool results are retained. Unknown interrupted effects are replayed
  only under an explicit idempotency contract; cancellation does not undo effects.
- Context compaction preserves original records within finite history/storage
  limits. Model-written summaries incur extra model usage.
- Search, browser automation, PDF extraction, and authenticated services need
  appropriate external tools; μe does not provide all of them out of the box.
- Model quality, reviewer completion, and factual accuracy still require evidence
  and human review. A successful process exit is not scientific validation.
- MCP's Unix forced-termination crash-guard integration and protected skill
  content during compaction remain follow-ups.

## Development

From the repository's `mue/` directory:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --workspace --release --locked
python -m pip install -r scripts/requirements.txt
python scripts/verify.py
python scripts/test_slm_benchmark.py
python scripts/test_slm_wide.py
python scripts/test_package.py
python tests/tla/check.py --download
```

Python is required for development fixtures/benchmarks; Java is required for
the TLA+ checks. They are not engine runtime dependencies. The
[desktop workflow](../.github/workflows/mue-desktop.yml) runs native CI on all three systems.
Cross-compilation and native execution are reported separately.

**Start here:** [usage.md](usage.md) covers installation, every public CLI option,
research workflows, extensions, recovery, verification, automation, and troubleshooting.

Licensed under **Apache-2.0**. See [LICENSE](LICENSE) and [NOTICE](NOTICE) for
licensing and the original fx adaptation attribution.
