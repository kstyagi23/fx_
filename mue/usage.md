# μe usage guide

This guide covers the current **μe 0.3.0** CLI, including the initial Agent
Skills and MCP integrations. μe is pronounced **Mew-ee**; its executable is `mue`.

μe combines a configurable language model with native tools, durable state,
verification, and optional agent collaboration. It can support research,
analysis, and engineering workflows; the model and available evidence determine
the quality of the conclusions.

## Contents

- [Installation](#installation)
- [Model configuration](#model-configuration)
  - [Local Ollama and small models](#local-ollama-and-small-models)
  - [Retrieve evidence from one file](#retrieve-evidence-from-one-file)
  - [Check a local model's work](#check-a-local-models-work)
  - [Check a filtered total](#check-a-filtered-total)
  - [Check a ledger with a required workflow](#check-a-ledger-with-a-required-workflow)
- [Research workflow](#research-workflow)
- [Run modes](#run-modes)
- [Sessions, storage, and recovery](#sessions-storage-and-recovery)
- [Native tools](#native-tools)
- [Exact calculations and acceptance contracts](#exact-calculations-and-acceptance-contracts)
- [Agent Skills](#agent-skills)
- [MCP clients](#mcp-clients)
- [Command toolkits](#command-toolkits)
- [Native Flow workflows](#native-flow-workflows)
- [Git workflows](#git-workflows)
- [Automation and embedding](#automation-and-embedding)
- [Budgets, deadlines, and retries](#budgets-deadlines-and-retries)
- [Command reference](#command-reference)
- [Option reference](#option-reference)
- [Troubleshooting](#troubleshooting)
- [Safety and current limitations](#safety-and-current-limitations)
- [Reproducibility and development](#reproducibility-and-development)

## Installation

### Build from the repository

Run these commands from the repository's `mue/` directory:

```sh
cargo build --workspace --release --locked
```

Requirements:

- Rust 1.89 or newer, as declared by the workspace. Native CI uses Rust 1.97.1.
- A native C compiler and linker for the target platform.
  Typical installations are Visual Studio C++ Build Tools on Windows, Xcode
  Command Line Tools on macOS, or the platform's C development toolchain on Linux.
- Network access for the first Cargo dependency download.
- A compatible model endpoint for commands that invoke a model.

Executable locations:

| Platform | Verify the executable |
| --- | --- |
| Linux / macOS | `./target/release/mue --version` |
| Windows PowerShell | `.\target\release\mue.exe --version` |

The compatibility executable `ce` invokes the same host; use `mue` for new work.
The build also produces the native C library described under [embedding](#automation-and-embedding).

### Use a native archive

An archive produced by `scripts/package.py` contains the platform executable,
C library, documentation, and selected examples. Extract it, verify `--version`,
and add the executable's directory to `PATH` if desired.

Rust is needed to build, not to run the packaged engine. μe itself requires no
Node.js or Python runtime. Command tools, toolkits, and MCP servers have their
own dependencies. Repository-only development and benchmark files are not all
included in a native archive.

### Command conventions

Examples below use `mue` on `PATH`. Otherwise replace it with the executable
path shown above. Put the subcommand first: `mue ask --workspace ./project ...`,
not `mue --workspace ./project ask ...`.

- Quote paths containing spaces.
- Relative CLI paths are resolved from the CLI's current directory.
- `--workspace` changes native tool working paths; it does not change where
  `--env-file`, `--config`, or extension-manifest paths are resolved.
- The workspace must already exist. It defaults to the current directory.
- For complex JSON, prefer a UTF-8 file and stdin over native-shell quoting.

## Model configuration

### Local Ollama and small models

With Ollama running and `lfm3:latest` installed, start with a read-only task:

```sh
mue ask --ollama lfm3:latest --slm --ephemeral --tools calculate "Use calculate for 36 * 14.75. Reply with just the number."
mue ask --ollama lfm3:latest --slm --context-window 4096 --ephemeral --tools read_file,search_files "Read README.md and summarize the installation steps."
```

`--ollama <model>` connects to `http://127.0.0.1:11434/api/chat` and requests
16,384 tokens by default. `--context-window` sets Ollama's `num_ctx` on each
request. Use `ollama ps` to check the actual allocation. The model card's
maximum can be much larger than the active runner's window. A custom
`--base-url` must use loopback. The shortcut skips provider environment
variables and dotenv files, disables proxies and redirects for the model
connection, and sends no API key. Omit `--api`, `--config`, `--env-file`,
`--api-key` and `--model` with this shortcut. Explicit extensions, workspace
instructions and tool permissions still apply.

`--slm` is independent of `--ollama` and works with all three model APIs.
It selects short instructions, smaller tool results, fewer steps and retries,
and a smaller catalog. On native Ollama it also sets `think: false` unless
you specify thinking or reasoning. Try `--thinking enabled` for a model
that supports it; reasoning shares the generation budget with the answer.

- `mue tools --slm` lists five read-only built-ins: `read_file`,
  `list_directory`, `glob_files`, `search_files` and `calculate`.
  `--tools` replaces this selection. Use `--tools none` for a text-only
  task. To authorize writes, choose a dedicated workspace and explicitly
  include `edit_file`, `write_file` or `apply_patch` in the list. Use
  [`--write-path`](#limit-writes-to-named-files) for each allowed destination.
- For calculations requiring a subset of rows or duplicate handling, use
  `--slm --slm-rows`. This adds two optional arguments to the calculator
  description. It grants no tools. Keep the flag when reopening that
  session. For example, `mue tools --slm --slm-rows --tools calculate`
  shows the [row-selection schema](docs/ACCEPTANCE.md#selecting-rows).
- Explicit toolkits, skills and MCP servers add capabilities before the final
  allowlist. A pinned task contract adds `task_check` by default. Supervised
  runs show control tools as they become useful, for example `agent_wait`
  after delegation. Flow controls require a loaded workflow in this mode.
- Model-facing tool results are capped at half the usable input token count
  **in bytes**, clamped to 1,024–8,192 bytes. A 4,096-token window with the
  default reserve allows 1,472 bytes per result. Use `read_file.max_lines`,
  the returned continuation offset, `search_files` or a calculator aggregate.
- Keep `--slm`, the model and protocol consistent when reopening. For the
  ordinary preset, omit `--slm`. See [limits](#budgets-deadlines-and-retries)
  and [native Ollama parameters](docs/MODELS.md#native-ollama).

For a program that consumes an answer, validate the answer before acting on
it. `--json` wraps the run report; the model still chooses the format of the
answer text. Native Ollama also accepts a [JSON output schema](docs/MODELS.md#native-ollama).
To require a full-text match and allow a correction, use a
[reply contract](#require-a-specific-reply-format).
In the [local tests](reports/slm-lfm3/README.md#which-changes-helped), enabling
thinking improved exact formatting but made some tool sequences less reliable
and increased latency.

**Choosing a window.** Start at 16K for short work. In the
[filled-window tests](reports/slm-wide/README.md#filled-windows-on-the-windows-build),
the 128K runner accepted about 118,000 input tokens and returned correctly
shaped JSON on every question. Only two of seven answers were correct.
For a lookup, keep the source in the workspace and retrieve lines by name
or ID. For a new document, allow for the cost of processing it the first
time. On the test laptop that first large request took about 326 seconds.

For example, in an existing `research/` directory containing `invoices.csv`:

```sh
mue ask --ollama lfm3:latest --slm --workspace ./research --ephemeral --tools read_file,calculate,write_file --write-path total.txt "Use calculate to sum the amount column in invoices.csv. Save the result as total.txt and read it back."
```

Here the model can read `invoices.csv` and write only `total.txt`. It can
replace that file if it already exists. Without `--write-path`, granting
`write_file` lets the model replace other files in the workspace, even
when the prompt names a single output.

When you need a small output checked end to end, be specific:
“After writing, read the entire output with read_file. Pass only path.”
A preview of a formatted JSON object may show only the opening brace.
If the tool returns a continuation offset, the model still has to follow
it. This instruction helped on [three small files at two seeds](reports/slm-wide/README.md#reading-the-whole-file).
For a programmatic check use a [contract](docs/ACCEPTANCE.md#user-pinned-acceptance-contracts).

#### Retrieve evidence from one file

For a lookup in a long log or inventory, name the file yourself. Include
distinctive terms such as a product name, job ID or reference code in the
question. For example, given a `tracking.txt` in `research/`:

```sh
mue ask --ollama lfm3:latest --slm --workspace ./research --ephemeral --tools none --context-window 4096 --retrieve tracking.txt --json "What is the status of shipment AX4517?"
```

`--retrieve` lets the host read **one** workspace file and attach selected
lines to this question before the first model call. It works with `ask` and
`run` on any provider. `--tools none` keeps model-selected native tools off.
The provider receives the selected text, the relative path and the SHA-256
of the original bytes. Only select data you can send to that provider.
File contents can be misleading. Keep permissions narrow, especially for
files from other people.

The JSON report's `retrieval` field contains `path`, `sha256` and `lines`
(one-based). With `--events` these appear in a `retrieval` event's `source`;
detached runs write the event to their log. Inspect the indicated rows and
check the hash if the file might have changed. The answer comes from the
model. A matching line alone cannot establish that the answer is correct.

- Supply a relative path within the workspace, even with `--system-paths`.
  Use a regular UTF-8 file without NUL bytes, at most 4 MiB and 100,000 lines.
  Questions may be up to 4,096 UTF-8 bytes. The combined prompt must still
  fit the session.
- The host ranks lines by the rarity of matching alphanumeric terms. It
  uses up to 64 distinct terms of 2–64 bytes, ignoring case. A short list
  of English words such as `the` and `and` is skipped in multi-term
  questions unless capitalized throughout (e.g. `OR`). On files of 16
  lines or more, terms on over a quarter of lines carry no weight. It can
  follow a shared identifier containing digits to another line in the
  same file once. It opens no links or other files and creates no index.
- At most eight excerpts, each at most 512 bytes, appear in source order.
  `clipped` marks a partial line. The serialized evidence fits both 4,096
  bytes and the tool result limit. Summary questions, exhaustive counts,
  implicit references and synonyms may miss key evidence. When no distinctive
  term matches, `retrieve_no_match` stops the request before inference.
- Saved prompts retain the exact excerpts. `resume` uses that record. Specify
  `--retrieve` again on a new `ask` to look up fresh lines, including when you
  reopen a conversation. Prior excerpts can still appear in the history.

**Extract a named field.** With native Ollama you can request a JSON schema
and give the field a meaningful name. For `research/inventory.txt` with
records like `Depot Juniper: crate 123456, items 257.`, this is the pattern
used in the [large-file tests](reports/slm-wide/README.md#context-allocation-input-and-recall).
Use a POSIX shell or PowerShell 7.3+ with standard native argument passing:

```sh
mue ask --ollama lfm3:latest --slm --workspace ./research --ephemeral --tools none --context-window 4096 --retrieve inventory.txt --max-steps 1 --max-output-tokens 128 --model-param 'format={"type":"object","properties":{"Juniper":{"type":"integer"}},"required":["Juniper"],"additionalProperties":false}' --json "What is the crate number at Depot Juniper? Return a JSON object mapping each of these keys to its integer crate number: Juniper."
```

For older PowerShell, see the [Python argument example](docs/MODELS.md#native-ollama).
`--json` controls the CLI report. `format` constrains the **model's answer**
inside `result.text`. Require exit 0 and `result.stop_reason: "end_turn"`.
Decode `result.text` as JSON, check the keys and types, and check the
value against the source lines. Even a valid integer can belong to a
different depot. If a question needs a synonym, try a separate read-only
turn with `--tools search_files --thinking enabled` and name the file in
the question. Leave room for multiple model steps in that case.

For example, this [search test](reports/slm-wide/README.md#filled-windows-on-the-windows-build)
found a row describing bicycle pumps and spare inner tubes. The model
tried six search terms. Use a fresh session file outside the workspace:

```sh
mue ask --ollama lfm3:latest --slm --workspace ./research --session-file inventory-search.json --tools search_files --context-window 4096 --thinking enabled --max-steps 8 --max-output-tokens 1024 --events "Use search_files on inventory.txt to find the evidence. Which crate holds supplies to fix a flat tire? Return only its six-digit number."
```

`tool_end` events identify the calls and whether they failed. To check
the evidence, inspect the tool messages in the private session file.
Match `tool_call_id` to a search call, decode the message `content` as
JSON and compare `results` with the original lines. A successful search
can return zero matches.

#### Look up a cited line

When you want to inspect one matching record, the optional
[Python helper](scripts/slm_lookup.py) asks local `lfm3:latest` for its
line number. It checks the source hash and full excerpts, then prints the
selected row for review. `--inventory` also reads the crate number from
that row. These options belong to the script. Native `--retrieve` keeps
its usual behavior.

To try the [measured inventory](reports/slm-wide/README.md#query-expansion-and-citations)
from `mue/`, use PowerShell and Python 3.11+. In a Windows package set
`$mue = '.\mue.exe'`. The first command that writes `inventory-demo.txt`
requires a fresh filename.

```powershell
$mue = '.\target\release\mue.exe'
@'
import sys
sys.path.insert(0, "scripts")
from benchmark_slm_context import archive
with open("inventory-demo.txt", "xb") as f:
    f.write(archive(131072).encode())
'@ | python -
python scripts/slm_lookup.py --exe $mue --file inventory-demo.txt --cite --inventory --expand "Which crate holds supplies to fix a flat tire?"
python scripts/slm_lookup.py --exe $mue --file inventory-demo.txt --field Juniper "What is the crate number at Depot Juniper? Return a JSON object mapping each of these keys to its integer crate number: Juniper."
```

- **`--cite`** asks for one line or `null`. On success `text` preserves
  the model's reply, `lines` lists the candidate lines, `selection.line`
  is the cited line and `excerpt` contains its text. With `--inventory`,
  the script requires a single `crate N` on that line and supplies
  `selection.crate` separately. The test returned line 3,199, which lists
  crate 827546, spare inner tubes and bicycle pumps.
- **`--field NAME`** requests a JSON integer. Repeat for up to eight
  distinct keys. Specify the keys and meaning in the question. The script
  checks that each number occurs in the excerpts. With `--inventory`, it
  adds crate instructions, checks `crate N` and permits `null` for missing
  products. Choose either `--cite` or `--field`.
- **`--expand`** takes effect only if the first lookup finds no matching
  lines. It asks the model for alternate terms without sending the file
  to that request, validates up to eight short English phrases, then
  retries once on the same temporary copy. `--inventory` adds regular
  singular and plural variants. A nonempty match ends the search, even
  if it refers to the wrong item.

The helper uses a 4K window, no model tools, at most two model requests
and 128 output tokens per request. The [file limits](#retrieve-evidence-from-one-file)
apply. Allow up to 3,072 UTF-8 bytes for the question and any instructions
the helper adds. Only use files whose excerpts you can send to local
Ollama and display in the terminal.

Exit 1 with `retrieve_no_match` or `insufficient_evidence` means the
helper has no answer. Other errors include `invalid_terms` and
`unsupported_answer`. **Check relevance even on exit 0.** The model
cited flashlights when asked for their missing charger. A matching hash
and line verify exactly what the source says; you still need to check
that it answers the question.

#### Check a local model's work

For a result consumed by another program, give the host a check it can run
independently. The packaged example uses a fresh working directory with a
copy of [three charges](examples/slm/charges.json). From `mue/` in PowerShell
(replace `.\target\release\mue.exe` with `.\mue.exe` in a native archive):

```powershell
New-Item -ItemType Directory invoice-demo -ErrorAction Stop
Copy-Item examples/slm/charges.json invoice-demo/
$raw = .\target\release\mue.exe run --ollama lfm3:latest --slm --ephemeral --json --workspace invoice-demo --tools calculate,write_file,task_check --write-path invoice.json --contract examples/slm/check-invoice.json "Call calculate with path=charges.json and expression=round(sum(amount) * 1.055, 2). Write the result to invoice.json as a JSON object with exactly one numeric field: due. Call task_check. Return just the value of its status field."
if ($LASTEXITCODE -ne 0) { throw "Invoice run failed" }
$report = $raw | ConvertFrom-Json -ErrorAction Stop
if ($report.status -ne 'completed' -or $report.verification.status -ne 'verified') {
    throw "Invoice did not pass all required checks"
}
$bytes = [System.IO.File]::ReadAllBytes((Resolve-Path invoice-demo/invoice.json -ErrorAction Stop).Path)
$sha = [System.Security.Cryptography.SHA256]::Create()
try { $hash = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '') }
finally { $sha.Dispose() }
if ($hash -ne $report.verification.artifact_hashes.invoice.sha256) { throw "Invoice changed" }
[Text.Encoding]::UTF8.GetString($bytes)
```

The calculator reads the source directly through `path`, so the model
needs no separate `read_file` grant.
The [contract](examples/slm/check-invoice.json)
pins the original input bytes, requires a JSON object whose sole field `due`
is a positive number, and recomputes the total including the 5.5% fee using
exact arithmetic. It allows one correction. Check `status: "completed"` and
`verification.status: "verified"` in the JSON report after a successful exit.
The verified result for this input is `50.97`. The example checks the
hash of the exact output bytes it consumes. The wording of the model's
final reply can vary. `--ephemeral` leaves the output file in place.
See the [measured tool calls and failures](reports/slm-lfm3/README.md#supervised-invoice)
and [acceptance contracts](docs/ACCEPTANCE.md) for adapting the check to
your own data, including updating the input hash.

#### Check a filtered total

The [stock contract](examples/slm/check-stock.json) pins the entire input
file. It filters the source and counts identical records with the same lot
once. The host checks the resulting sum against the sole numeric field in
`report.json`. From `mue/` in PowerShell:

```powershell
New-Item -ItemType Directory stock-demo -ErrorAction Stop
Copy-Item examples/slm/stock.csv stock-demo/
.\target\release\mue.exe run --ollama lfm3:latest --slm --slm-rows --ephemeral --json --workspace stock-demo --tools calculate,write_file,task_check --write-path report.json --contract examples/slm/check-stock.json "Use calculate with path=stock.csv and expression=sum(kg). Filter city to Riga and use unique_by=lot. Write report.json with just one numeric field kg. Call task_check. Return just the value of its status field."
```

Check both statuses as above. For this example the host must find four
rows, three matching Riga, two distinct lots and a total of `4.46`.
`--slm-rows` shows the model how to select records. The host performs
the [pinned selection](docs/ACCEPTANCE.md#checking-a-table) even when
the model skips a step. To change the input, review the bytes and update
`sha256` in a copy of the contract. Keep it outside the writable workspace.
In the [live example](reports/slm-wide/README.md#files-receipts-and-short-answers) the
model sometimes added prose after writing the correct file. Read the
structured receipt and the checked file for automation.

#### Check a ledger with a required workflow

For a repeated procedure you can give the model a small part of the job
and express the accounting rules in a [Flow program](examples/flows/ledger.json).
In this example the model proposes a duplicate in a seven-row ledger.
After the model finishes, the program verifies the proposal and runs the
remaining calculations. From `mue/` in PowerShell:

```powershell
if (Test-Path -LiteralPath ledger.sqlite) { throw "Use a fresh run file" }
New-Item -ItemType Directory ledger-demo -ErrorAction Stop | Out-Null
Copy-Item examples/slm/ledger.csv ledger-demo/ -ErrorAction Stop
.\target\release\mue.exe flow validate examples/flows/ledger.json
if ($LASTEXITCODE -ne 0) { throw "Invalid ledger Flow" }
$raw = .\target\release\mue.exe run --ollama lfm3:latest --slm --json --workspace ledger-demo --run-file ledger.sqlite --tools read_file,write_file,calculate,task_check --write-path review.json --contract examples/slm/check-ledger-id.json --flow examples/flows/ledger.json --max-output-tokens 1024 --model-param seed=42 "Read ledger.csv. Find an id that occurs on more than one paid row. Write review.json with only the string field duplicate_id. Call task_check and report its status."
if ($LASTEXITCODE -ne 0) { throw "Ledger run failed" }
$report = $raw | ConvertFrom-Json -ErrorAction Stop
if ($report.status -cne 'completed' -or $report.verification.status -cne 'verified') {
    throw "Ledger did not pass all required checks"
}
$balance = $report.text | ConvertFrom-Json -ErrorAction Stop
if ($balance.source_sha256 -cne $report.verification.artifact_hashes.ledger.sha256 -or
    $null -eq $balance.net_cents) { throw "Missing or inconsistent ledger result" }
$balance
```

For the supplied ledger, five paid rows represent four IDs. Sales of
10,015 cents less 835 cents in refunds give **9,180 cents**. The Flow
supplies `text` on success. A `verified` artifact receipt alone can still
describe a wrong ID: the workflow can fail after the file check. See
[the checks and assumptions](docs/FLOWS.md#example-a-proposed-duplicate-in-a-ledger).

The [recommended contract](examples/slm/check-ledger-id.json) pins the
input and rejects `null` and `""` while the model can still repair the
proposal. The [earlier contract](examples/slm/check-ledger.json) checks
only the proposal's shape. Keep the Flow with either one: it requires at
least two paid rows with that exact ID, including any leading zeroes.
[Compare proposals and final outcomes](reports/slm-wide/README.md#checking-the-proposed-id).

On [larger files](reports/slm-wide/README.md#larger-ledgers) the model
sometimes proposed an ID with one paid and one pending row. All six wrong
proposals in the first comparison passed the file checks and failed the
required workflow. Treat the model's `review.json` as a proposal until the
whole run succeeds. For a different source, review its schema and contents,
then pin its exact bytes in a separate contract.

If order is irrelevant, export a copy ordered by `status`, then `id`.
Keep IDs as strings, including leading zeroes. Retain the header and every
row, even identical copies. Compare row counts and values with the original
before pinning the sorted file. On the [32- and 128-row examples](reports/slm-wide/README.md#counting-candidates-and-sorting-the-input)
sorting raised the score from 1/4 to 4/4 at both seeds. Asking the model
to check its own candidate with the calculator took longer and five of
eight runs paused. The Flow always checks the count independently.

For a model-written list of **all** included IDs and a net amount, use
the separate [check-net contract](examples/slm/check-net.json). It checks
`net.json` against the four paid IDs in this pinned input, including the
refund. The [example and limits](docs/ACCEPTANCE.md#checking-a-table)
explain why changing the input requires reviewing the list order. A
contract checks exactly the specified properties of the file. Use the
recorded calls to confirm any independently required steps.
In the [two guided repeats](reports/slm-wide/README.md#what-the-ledger-hint-changed)
the model calculated both subtotals correctly twice and delivered the
requested file once.

### Environment file

Create a private `model.env`, preferably outside the workspace the model reads:

```dotenv
MUE_BASE_URL=https://your-provider.example/v1
MUE_API_KEY=your-key
MUE_MODEL=your-model
MUE_CONTEXT_WINDOW=131072
MUE_API=chat_completions
```

All example values must be replaced with your deployment's actual settings.
The API key may be empty for a server that does not require authentication.

```sh
mue ask --env-file model.env --ephemeral --tools none "Give a concise research plan."
```

Outside the `--ollama` shortcut, without `--env-file` μe reads `.env` from
the CLI's current directory, or its parent if no local `.env` exists.
This search does not follow `--workspace`.

Precedence is:

1. Explicit CLI settings.
2. Process environment; values override the same variables in the selected `.env`.
3. JSON model profile.
4. Defaults for settings that have defaults.

`MUE_*` settings take precedence over their legacy `CE_*` equivalents. Common
`LLM_*` and `OPENAI_*` aliases also work:

| Setting | Preferred variable | Other supported aliases |
| --- | --- | --- |
| Endpoint base | `MUE_BASE_URL` | `LLM_BASE_URL`, `OPENAI_BASE_URL` |
| API key | `MUE_API_KEY` | `LLM_API_KEY`, `OPENAI_API_KEY`, `AZURE_OPENAI_API_KEY` |
| Model ID | `MUE_MODEL` | `MUE_MODEL_ID`, `LLM_MODEL_ID`, `LLM_MODEL`, `OPENAI_MODEL` |
| Wire API | `MUE_API` | `LLM_API` |
| Context capacity | `MUE_CONTEXT_WINDOW` | `LLM_CONTEXT_WINDOW` |
| Reasoning effort | `MUE_REASONING` | `LLM_REASONING` |
| Temperature | `MUE_TEMPERATURE` | Legacy `CE_TEMPERATURE` |
| Custom parameters | `MUE_MODEL_PARAMETERS` | A JSON object; see below |

### Supported model APIs

| `--api` / `MUE_API` | Wire endpoint |
| --- | --- |
| `chat_completions` | OpenAI-compatible `/chat/completions` |
| `responses` | OpenAI-compatible `/responses` |
| `ollama` | Ollama `/api/chat`, streaming NDJSON |

`--base-url` accepts a base path or a complete supported endpoint. A complete
endpoint infers the API; an explicitly conflicting API is rejected. If no base
URL is configured, the default is `https://api.openai.com/v1` or, with
`--api ollama`, `http://127.0.0.1:11434`. The configured native protocol
ignores `OPENAI_BASE_URL` and generic `LLM_*`/`OPENAI_*` API keys. Set a
native credential explicitly via `MUE_API_KEY`, `CE_API_KEY`, profile or CLI
only when the server requires one.

Model endpoints must use HTTPS, or HTTP on a loopback host. URL credentials,
query strings, and fragments are rejected. Authentication uses an HTTP Bearer
key when one is configured. A provider needing a different wire protocol or
authentication scheme requires a compatible gateway or custom host transport.

The model ID is opaque: μe does not infer features from its spelling. Native
Anthropic Messages and arbitrary generation APIs are not supported.

### Context window and output

**Set the actual served context capacity.** Outside the `--ollama` shortcut
the CLI requires a context-window setting. The allowed range is 1,024 to
16,777,216 tokens. A very small window may fit only a few tool schemas.

New CLI sessions reserve a quarter of the window for output, capped at 4,096
tokens (2,048 with `--slm`). A 4,096-token window reserves 1,024 tokens.
`--max-output-tokens` overrides this limit, including any reasoning counted
by the provider. Input must fit after the reserve and a safety margin.
`--context-bytes` sets a separate byte budget. New CLI sessions normally
allow 64 KiB per prompt and 256 KiB of context. With native Ollama, each
default grows to at least three bytes per configured token, up to 1 MiB:

| Runner window | Prompt ceiling | Context byte ceiling |
| ---: | ---: | ---: |
| 4,096 or 16,384 | 64 KiB | 256 KiB |
| 32,768 | 96 KiB | 256 KiB |
| 65,536 | 192 KiB | 256 KiB |
| 131,072 | 384 KiB | 384 KiB |

An explicit `--context-bytes` replaces the right column and also limits how
far the prompt ceiling grows above 64 KiB. These ceilings apply **before**
reserving tokens for output, instructions, schemas and message overhead.
The initial token estimate uses roughly three UTF-8 bytes per token. Actual
token counts depend on the text. A prompt below the byte limit can still be
too large. Saved sessions retain their original byte limits and compaction
settings. Use a fresh session to change these defaults.

### JSON model profile

Use `--config model.json` for a credential-free reusable profile:

```json
{
  "base_url": "https://your-provider.example/v1",
  "api": "responses",
  "model_id": "your-model",
  "context_window": 131072,
  "reasoning": {
    "effort": "low",
    "summary": "auto"
  }
}
```

```sh
mue ask --config model.json --env-file credentials.env "Inspect the supplied evidence."
```

Profiles are JSON, not JSONC; unknown fields are rejected. They also support
optional temperature, provider parameters, recovery settings, run limits, and
provider timeouts. An `api_key` field is accepted, but a private environment
file/process variable is preferable to embedding secrets in a shared profile.
See [model profiles](docs/MODELS.md) and [recovery-profile.json](examples/recovery-profile.json).

### Reasoning and custom parameters

Only enable settings your deployment supports:

```sh
mue ask --api responses --reasoning low --reasoning-summary auto "Analyze the evidence."
mue ask --model-param top_p=0.9 --model-param seed=42 "Compare the alternatives."
```

- Effort: `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`.
- `--reasoning default` clears profile reasoning. `none` sends a literal value
  on OpenAI-compatible APIs and `think: false` on native Ollama.
- Responses-only settings: summary `auto|concise|detailed`, mode `standard|pro`,
  context `auto|current_turn|all_turns`.
- `--thinking enabled|disabled`: Chat-compatible extension or native Ollama
  boolean. On Ollama choose either a thinking toggle or an effort level.
- Chat output field: `max_completion_tokens` by default; use `max_tokens` only
  when the server requires it.

`--model-param key=JSON` is repeatable and preserves JSON types. CLI entries
override `MUE_MODEL_PARAMETERS`, which overrides profile entries. Protocol,
authentication, model/message/tool wiring, and output-ceiling fields are
reserved; use their dedicated settings. Parameter maps are limited to 64 keys
and 16 KiB.

Reasoning is retained according to the selected API. Chat reasoning fields,
Ollama thinking and Responses opaque items survive tool exchanges and checkpoints.
Opaque reasoning is not decrypted, and normal text output is not a transcript
of private reasoning. See [reasoning and replay](docs/MODELS.md).

## Research workflow

### 1. Define the question and prepare evidence

Create a workspace, for example `research/`, containing:

- The research question, scope, and acceptance criteria.
- Local documents, extracted source text, or datasets.
- Source identifiers, URLs, dates, and provenance where available.
- Any procedures or restrictions the agent should follow.

μe has bounded HTTP fetching, but no built-in web search engine, browser,
JavaScript rendering, or general PDF extraction. For discovery or specialized
retrieval, configure suitable MCP tools. Do not mistake a model-only answer for
current-source research.

### 2. Pin research instructions

A `research-instructions.md` might contain:

```markdown
Use the supplied research question and available evidence.
Distinguish observed facts, calculations, inference, and uncertainty.
Cite source identifiers and URLs; record access dates for retrieved sources.
Do not invent citations or claim that unavailable material was inspected.
Check numerical claims with available computation tools.
Write report.md with Findings, Sources, Calculations, and Limitations sections.
```

```sh
mue run --env-file model.env --workspace ./research --instructions-file research-instructions.md --run-file research.sqlite "Answer the question in QUESTION.md and produce report.md."
```

If both instruction options are supplied, `--instructions-file` takes precedence
over `--instructions`. Host guidance and repository `AGENTS.md` instructions are
also appended. Keep secrets out of instruction files and research prompts.

### 3. Restrict capabilities deliberately

For local inspection without command execution, network access, or workspace
writes:

```sh
mue ask --workspace ./research --ephemeral --tools read_file,list_directory,glob_files,search_files,calculate "Review the evidence and identify unresolved questions."
```

To allow a saved report:

```sh
mue run --workspace ./research --run-file report.sqlite --tools read_file,list_directory,glob_files,search_files,calculate,write_file --write-path report.md "Analyze the supplied data and write report.md."
```

Omitting `--tools` selects all installed registry capabilities by default, or
the smaller selection [described above](#local-ollama-and-small-models) with `--slm`. The allowlist
uses comma-separated names **without spaces**. `--tools none` disables registry
tools; supervised control/Flow tools are separate and may still be available.
`--ephemeral` disables durable session/run storage, not authorized file writes.

The generic `http_request` tool supports write-capable methods and is declared
non-idempotent/writing even when a particular request is GET. It is not a
GET-only permission grant. Use a carefully contracted custom/MCP tool when a
strict read-only network capability is required.

### 4. Add independent reviewers when useful

```sh
mue run --workspace ./research --swarm --concurrency 2 --max-agents 8 --max-requests 80 --max-tokens 200000 --run-file reviewed.sqlite "Collect source evidence first. Delegate source-quality and numerical-consistency checks to separate read-only reviewers. Integrate their reports, cite the evidence, and disclose any incomplete review."
```

Read-only children inherit their parent's workspace and exclude tools declared
to write. Generic HTTP and default MCP tools are therefore not automatically
available to them. Collect local evidence first, or explicitly pin a genuinely
read-only MCP contract.

Swarm mode enables delegation; the model decides how to use it. Confirm actual
reviewer creation and completion:

```sh
mue status --run-file reviewed.sqlite --tree
mue status --run-file reviewed.sqlite --json
```

### 5. Verify the deliverable and keep provenance

Use native calculation/acceptance checks for objective requirements. Then review
the actual files, citation accuracy, source interpretation, and remaining
uncertainty. Retain the question, source snapshots, configuration without keys,
run path, artifact hashes, and output/event records.

A completed run or passing contract does not establish that every sentence is
true. See [acceptance](#exact-calculations-and-acceptance-contracts) and
[reproducibility](#reproducibility-and-development).

## Run modes

### Interactive supervised conversation

```sh
mue --env-file model.env --workspace ./research
mue --env-file model.env --workspace ./research --swarm
```

| Interactive command | Meaning |
| --- | --- |
| `/swarm on` | Enable bounded delegation for subsequent goals. |
| `/swarm off` | Select solo mode for subsequent goals. |
| `/new` | Clear carried conversation context for the next goal. |
| `/quit` | Exit the conversation. |

Each accepted goal has its own durable run and budget unless ephemeral mode is
selected. Conversation context carries between goals while the process is
running. Relaunching `mue` starts a new interactive conversation; recover an
interrupted goal using its recorded run path.

Use `run` rather than bare interactive mode for an explicit `--run-file` or
Git policy. `mue --session name` selects the older JSON conversation interface,
whose interactive commands include `/quit` and `/resume`.

### One-agent task

```sh
mue ask --workspace ./research "Summarize the available evidence."
mue ask --ephemeral --tools none --json "Explain this method's assumptions."
```

Plain `ask` uses the single-agent JSON-session engine. Without a selected session
ID/file it creates a fresh saved session, not a shared default conversation.

`ask` is routed to supervised execution when supplied with `--swarm`,
`--run-file`, `--flow`, `--git-policy`, or `--contract`. Prefer `run` when using
those features, and do not mix JSON-session selectors with supervised run selectors.

Read a UTF-8 prompt from stdin with `-`:

```sh
mue ask --workspace ./research - < question.txt
```

PowerShell:

```powershell
Get-Content -Raw -Encoding UTF8 question.txt | mue ask --workspace ./research -
```

For a long document, put the text and the question in `question.txt`. Use
stdin to avoid OS command-line length limits. For example, in a POSIX shell:

```sh
mue ask --ollama lfm3:latest --slm --tools none --ephemeral --json \
  --context-window 131072 --thinking enabled --max-output-tokens 1024 \
  - < question.txt
```

`ask -` and `run -` enforce the [session prompt limit](#context-window-and-output)
in UTF-8 bytes. `tool ... -` still takes at most 64 KiB of JSON. Use `--`
before a positional prompt that starts with an option-like token.

### Durable supervised task

```sh
mue run --workspace ./research --run-file study.sqlite "Produce the analysis."
mue run --workspace ./research --swarm --run-file team.sqlite "Delegate and integrate the analysis."
```

The root counts as delegation level 1; the maximum is level 4. Task handoff and
deferred Flow invocations retain their scope and do not reset depth or budgets.
Writable children require a clean committed Git baseline and receive isolated
worktrees. Read-only is the default for children.

Available supervision tools include `agent_spawn`, `agent_wait`, `agent_status`,
`agent_send`, `agent_cancel`, `agent_result`, `task_handoff`, and `swarm_set`.
They are supplied by the supervised host, not printed as ordinary built-ins by
`mue tools`. See [swarm contracts](docs/SWARM.md).

### Background execution and live control

```sh
mue run --workspace ./research --detach --run-file background.sqlite "Complete the research and save report.md."
mue status --run-file background.sqlite --watch
mue message --run-file background.sqlite "Also distinguish primary from secondary sources."
mue swarm off --run-file background.sqlite
mue pause --run-file background.sqlite
mue resume --run-file background.sqlite
mue cancel --run-file background.sqlite
mue explain --run-file background.sqlite
mue runs
```

These are separate operations; do not issue pause, resume, and cancel blindly
as a script. The launcher prints the run/log paths and waits up to 45 seconds
for readiness. Detach requires durable `run`, `ask`, or `resume`, not ephemeral
or interactive execution.

Pause/cancel/message/swarm commands address a live authenticated control
endpoint. Pause acknowledges after active effects settle; a paused process can
then be resumed from its checkpoint. Cancellation propagates to descendants and
workflows but does not undo completed effects.

`status` reads saved state; `status --watch` subscribes to a live view. `explain`
shows recorded agent/Flow/publication information; supply an agent or Flow ID
for a narrower view. Use the run's printed path for explicit checkpoints;
`runs` enumerates the default run directory, not every arbitrary SQLite file.

SIGINT or a run deadline pauses supervised work after draining active effects.
For ordinary single-agent turns, cancellation ends the turn as cancelled.
See [terminal operation](docs/WORKBENCH.md).

## Sessions, storage, and recovery

### Saved conversations versus supervised runs

| State | Select with | Storage |
| --- | --- | --- |
| One-agent conversation | `--session <id>` or `--session-file <path>` | JSON engine checkpoint |
| Supervised goal | `--run-file <path>` | SQLite supervisor, agent checkpoints, events, effects, and Flow state |
| Memory-only execution | `--ephemeral` | No durable session/run checkpoint |

For a named conversation:

```sh
mue ask --workspace ./research --session study "Review the study design."
mue ask --workspace ./research --session study "Now examine its limitations."
```

Use `resume` only when a turn was interrupted:

```sh
mue resume --workspace ./research --session study
mue resume --workspace ./research --session-file study.json
mue resume --workspace ./research --run-file study.sqlite
```

A completed JSON session returns `session_idle` on `resume`; use another `ask`
to continue it. Starting `run` on an existing run database returns `run_exists`;
resume that run or select a new file.

Session IDs use 1–128 ASCII letters, digits, underscores, or hyphens. Explicit
`--session-file` takes precedence over `--session`. Use only the relevant
selector for the chosen mode.

### Default storage locations

| Platform | JSON sessions | Supervised runs |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\mue\sessions` | `%LOCALAPPDATA%\mue\runs` |
| macOS | `~/Library/Application Support/mue/sessions` | `~/Library/Application Support/mue/runs` |
| Linux | `$XDG_STATE_HOME/mue/sessions`, or `~/.local/state/mue/sessions` | Corresponding `mue/runs` directory |

If platform/home variables are unavailable, the fallback is `.mue/sessions`
and `.mue/runs` relative to the current directory. `--state-dir ./state` puts
JSON session files directly there and default supervised runs under `./state/runs`.
Explicit session/run file paths override the corresponding default location.

Only one process owns a saved session or run at a time. Do not bypass an active
owner by deleting locks, modifying SQLite files, or editing checkpoints manually.
Saved formats are versioned; version-1/2 state migrates and unknown future
versions are rejected rather than overwritten.

### What recovery guarantees

- Accepted input and pending effects are saved before dispatch.
- Completed results are saved afterward and retained on reopening.
- A completed tool call is not automatically repeated because a model request retries.
- An uncertain interrupted tool call is replayed only under an explicit
  idempotency contract. Otherwise the agent receives an uncertainty notice.
- An interrupted compaction may repeat the summary request without rerunning
  recorded tool effects.

Restore the same model/API and installed tool contracts. Use the original
workspace and extension manifests; changed skills/MCP source bindings can
reject resume before dispatch. Normal resolved MCP credential rotation does
not change the binding.

### Context compaction

Automatic compaction starts above 80% of usable context by default. New
native Ollama `--slm` sessions of at least 16,384 tokens use 95% to keep
more of a long document available for follow-up questions:

```sh
mue ask --compact-percent 75 --session study "Continue the analysis."
mue ask --no-compact --ephemeral "Answer this short question."
```

Compaction keeps the original messages and results. With `--slm`, μe first
tries to fit the existing tool exchanges by showing long runs of identical
lines once with a repeat count. If a checkpoint is needed, a short visible
transcript can be retained locally. Larger exchanges require a model summary.
Default history is bounded to 8 MiB/4096 messages, and snapshots to 16 MiB.
Start a fresh conversation when the history cap is reached.

Instructions and tool schemas also consume context. For a small window,
start with `--tools` and list only the capabilities needed for the task.
Summary calls have real model usage and consume supervised run budgets.
See [compaction](docs/COMPACTION.md).

## Native tools

### Inspect and select tools

```sh
mue tools
mue tools --slm
mue tools --tools read_file,glob_files,search_files,calculate
```

The output is version-1 JSON tool contracts with names, descriptions, input
schemas, and `writes`/`idempotent` flags. It includes installed toolkits, skills,
and MCP tools when their flags are supplied. Supervision, Flow, and pinned Git
tools are added by their hosts during a run.

| Built-in | Purpose |
| --- | --- |
| `read_file` | UTF-8 text, with byte `offset`, `max_bytes` and optional `max_lines`. |
| `write_file` | Atomic UTF-8 write; create parent directories as needed. |
| `edit_file` | Replace exactly one matching `old_text` with `new_text`. |
| `list_directory` | List up to 200 workspace entries. |
| `glob_files` | Bounded glob traversal; generated/hidden trees skipped by default. |
| `search_files` | Rust-regex or literal search in a file/directory, with previews. |
| `apply_patch` | Validated numeric unified hunks for one existing UTF-8 file. |
| `run_command` | Native shell command with output/deadline/process-tree bounds. |
| `http_request` | Bounded HTTP(S) response text; redirects are not followed. |
| `calculate` | Native exact rational arithmetic over JSON/CSV or inline data. |
| `task_check` | Read-only checks for a pinned task-acceptance contract. |

File paths are relative to `--workspace`. `--system-paths` permits native file
tools outside it; it is not needed for authorized `skill_read` resources.
Search/glob return at most 200 results, with 50 as the default request value.
Patterns for file selection are relative to the search root. For files inside
the workspace, returned `path` values are workspace-relative even when
searching a subdirectory. Pass them directly to `read_file`. `hidden` includes
dotfiles; `.git`, `.mue`, `target`, `node_modules` and `__pycache__` are
always skipped during traversal.

### Limit writes to named files

Choose the tools with `--tools`, then repeat `--write-path` for each file
the model may change. For example, to let a model read headers and edit
only two source files in a test copy:

```sh
mue tools --workspace ./copy --tools read_file,edit_file --write-path src/adapter.c --write-path src/adapter.h
mue ask --ollama lfm3:latest --slm --ephemeral --workspace ./copy --tools read_file,edit_file --write-path src/adapter.c --write-path src/adapter.h "Read the public headers. Update the two adapter files, then read both back."
```

Inspect `properties.path.enum` in the first command's output. The native
tools check the same list on every call. An unlisted destination returns
`write_denied` before creating a directory or changing a file. A later
allowed call can still succeed. Check the diff and the tool results even
when the process exits successfully.

- Use 1–32 distinct paths relative to `--workspace`, up to 512 UTF-8 bytes
  each and 4,096 bytes total. Use `/` on every platform. Match case and
  spelling exactly. Omit `./`, `..`, empty components, wildcards and
  leading `-`. Windows device names, trailing dots or spaces, links and
  Windows reparse points in a destination are rejected.
- All selected `write_file`, `edit_file` and `apply_patch` tools share the
  list. Only `write_file` can create a file and missing parents. Reads and
  calculations still have their usual workspace access.
- Use native tools only. Omit `--system-paths`, `run_command`, `http_request`,
  Git policies, toolkits, Skills and MCP servers. The same restriction
  applies to native Flow steps. Delegated agents must be read-only.
- Reopen with the original workspace, tool grants and paths in any order.
  Start a fresh session or run to change the allowed files. The paths
  are visible to the model and saved in tool definitions.

These checks cover native file tools. The CLI still writes its own state,
logs and temporary files. Keep checkpoints and trusted checks outside the
list. Use a private workspace without concurrent writers: path inspection
and file replacement are separate operations. For untrusted projects use
OS isolation as well. See [the C migration trials](reports/slm-wide/README.md#project-instructions-and-file-permissions).

### Invoke a tool without a model

POSIX shells:

```sh
mue tool list_directory '{"path":"."}' --workspace ./research
mue tool search_files '{"pattern":"confidence interval","literal":true}' --workspace ./research
```

For portable complex input, save `tool-input.json`:

```json
{
  "pattern": "confidence interval",
  "literal": true,
  "path": ".",
  "max_results": 50
}
```

POSIX:

```sh
mue tool search_files - --workspace ./research < tool-input.json
```

PowerShell:

```powershell
Get-Content -Raw -Encoding UTF8 tool-input.json | mue tool search_files - --workspace ./research
```

The direct-tool result is `{"content":"...","is_error":false}`. JSON-valued tool
output is often encoded inside `content`; parse the outer result, then that
string when appropriate. Direct invocation needs no model configuration, but
the tool may perform I/O.

### Tool-specific cautions

- `edit_file` fails when `old_text` is empty, absent, ambiguous or identical
  to `new_text`. An identical replacement returns `edit_no_change` before
  opening the file.
- In `--slm` mode a successful `write_file` or `edit_file` on a `.json`
  path can include a `warning` when the saved contents fail strict JSON
  validation. This includes duplicate fields and numbers that change
  on decoding. The bytes have already been written. Use a [contract](docs/ACCEPTANCE.md)
  to require valid JSON or check particular values before accepting the run.
- `apply_patch` expects standard numeric hunks, such as
  `@@ -1,1 +1,1 @@\n-old\n+new\n`. It does **not** accept `*** Begin Patch`
  envelopes, bare `@@`, or multi-file agent patch syntax.
- `run_command` uses `cmd.exe` on Windows and `/bin/sh` on macOS/Linux—not
  PowerShell or Bash automatically. Prefer native file/search tools and script
  files for complex programs.
- `http_request` inputs are `url`, optional `method`, and optional string `body`.
  Supported methods are GET, POST, PUT, PATCH, DELETE, HEAD. There is no arbitrary
  request-header input; authenticated integrations should use MCP/custom tools.
- Plain file/HTTP text reading is not a PDF parser or browser renderer.
- Native tool results normally use a 64 KiB output budget. `--slm` lowers
  this for model turns. For a preview, use `{"path":"log.txt","max_lines":1}`.
  Resume using the exact byte `offset` returned with a truncated read.
  Commands stop on oversized output. Skills/MCP JSON
  packages reject oversized results instead of returning a partial package.

## Exact calculations and acceptance contracts

### Calculate without Python or a model

For a single calculation use a formula, for example:

```json
{"expression":"round((21.95 + 7.05) / 3, 2)"}
```

For a CSV with a numeric `price` column use
`{"expression":"sum(price)","path":"items.csv"}`. A JSON object can supply
scalar fields, e.g. `{"expression":"received - shipped","path":"stock.json"}`.
The parser supports `+ - * /`, parentheses, `sum`, `mean`, `min`, `max`,
`count`, `abs` and `round`. Aggregate a column before multiplying it.
Use quotes around names with spaces or non-ASCII characters, e.g.
`sum('unit price')`.
For [filtered totals](docs/ACCEPTANCE.md#selecting-rows), a call such as
`{"path":"stock.csv","filter":{"city":"Riga"},"unique_by":"lot","expression":"sum(kg)"}`
sums one copy of each selected lot. Conflicting duplicates fail. Check
`selection` for the original, matched and used row counts.
The model-facing `--slm` schema shows `expression` and `path`. Add
`--slm-rows` to also show `filter` and `unique_by`. Direct tool calls
accept the same arguments in either mode.
The full calculator also supports JSON expression trees and batches.

The bundled [calculate.json](examples/calculate.json) contains:

```json
{
  "data": {"gross": "988.01", "refunds": "176.78"},
  "expressions": {
    "net": {"op": "sub", "args": [{"ref": "/gross"}, {"ref": "/refunds"}]},
    "half_up_interest": {"op": "round", "args": [{"op": "mul", "args": ["987750", "0.01"]}, 0]}
  }
}
```

POSIX:

```sh
mue tool calculate - < examples/calculate.json
```

PowerShell:

```powershell
Get-Content -Raw -Encoding UTF8 examples/calculate.json | mue tool calculate -
```

Use decimal/fraction strings to preserve precision. Results contain an exact
numerator/denominator and a separately labeled 12-place decimal approximation.
Rounding halves are away from zero.

Operators: `add`, `sum`, `sub`, `mul`, `div`, `min`, `max`, `mean`, `count`,
`abs`, `round`, `eq`, `lt`, `le`, `gt`, `ge`. Comparisons yield 1/0; division by
zero fails. This is not an unrestricted scientific-expression interpreter.

Instead of inline `data`, supply a workspace JSON/CSV `path`. References are JSON
pointers; `*` selects matching array/object members. File-based calculations
include a source SHA-256. Data is capped at 1 MiB, with bounded expression depth,
operation count, and fraction size. See [calculation contracts](docs/ACCEPTANCE.md).

### Require a specific research deliverable

Create `acceptance.json`:

```json
{
  "version": 1,
  "artifacts": [
    {
      "id": "report",
      "path": "report.md",
      "max_words": 1500,
      "contains": ["## Sources", "## Limitations"]
    }
  ],
  "max_repairs": 2,
  "require_children_success": false
}
```

```sh
mue run --workspace ./research --contract acceptance.json --run-file checked.sqlite "Write report.md with Sources and Limitations headings. Use task_check, repair failed requirements, and finish with a concise summary."
```

Contracts can declare 1–32 artifacts, byte/word limits, literal text, JSON
pointers, pinned hashes, native conditions, and exact calculation equalities.
The [bundled acceptance example](examples/acceptance.json) demonstrates a
numeric reconciliation. Flow conditions use dotted references; calculation
references use JSON pointers.

The contract is persisted and cannot silently be weakened on resume. Failed
checks produce bounded corrective continuations without resetting consumed
budgets. `verification.status` is `not_configured`, `pending`, `failed`, or
`verified`.

**Verified means the declared checks passed for the recorded revision.**
It does not validate all citations, prose, study interpretations, or clinical/
financial recommendations. Human evidence review remains necessary.

### Require a specific reply format

```sh
mue run --ollama lfm3:latest --slm --ephemeral --json --tools none --contract examples/slm/check-code.json "The ticket code is QX-5832. Return only the code."
```

The [example](examples/slm/check-code.json) requires two uppercase letters,
a hyphen and four digits, and allows one correction. Check the final report
for `status: "completed"` and `verification.status: "verified"`. The model's
own reply is in `text`; validate its value as well. The host checks the
whole trimmed reply and records the original byte count and SHA-256.
`task_check` can return `pending` until submission. A format-only correction
runs without tools. See [reply checks](docs/ACCEPTANCE.md#checking-the-final-answer).

## Agent Skills

### Enable discovery

```sh
mue skills --workspace ./research
mue skills --skills-dir examples/skills
mue ask --workspace ./project --skills "Review the supplied changes."
mue ask --skills-dir examples/skills "Review the current code changes."
```

For agent runs, discovery is off unless `--skills` or `--skills-dir` is supplied.
`mue skills` is an inspection command and itself enables conventional discovery,
even when an explicit directory is also supplied. To inspect only explicit
roots without conventional discovery, use `mue tools --skills-dir <path>`.

Increasing precedence:

1. User `~/.agents/skills`, then `~/.mue/skills`.
2. Project `.agents/skills`, then `.mue/skills`, from Git root toward workspace.
3. Explicit `--skills-dir` roots in argument order.

Without a Git root, only the workspace is scanned for project skills. Explicit
roots are repeatable and can be skill directories or containers. Other client
locations, such as `.claude/skills`, can be selected explicitly.

### Create a skill

```text
.agents/skills/evidence-review/
├── SKILL.md
└── references/
    └── checklist.md
```

`SKILL.md`:

```markdown
---
name: evidence-review
description: Review source quality and distinguish evidence from inference. Use when assessing research conclusions.
license: Apache-2.0
---
# Evidence review

Read references/checklist.md with skill_read.
Check provenance, study design, numerical claims, and unsupported conclusions.
Return findings with source identifiers and unresolved uncertainties.
```

Names follow the Agent Skills 64-character constraints; descriptions are
required and limited to 1024 characters. Directory-name mismatches warn but
load; malformed or oversized files are skipped with diagnostics.

### Progressive loading and permissions

Only metadata appears in the `skill` tool description. The model calls:

```json
{"name": "evidence-review"}
```

The `skill` result contains instructions, the base directory, and a bounded
resource listing—not eagerly read resources or executed scripts. `skill_read`
accepts:

```json
{"name": "evidence-review", "path": "references/checklist.md"}
```

It can read an explicitly installed skill outside the workspace, but only within
that skill's canonical directory. Traversal, absolute paths, and symlink
escapes are rejected. It supports byte `offset` and `max_bytes` up to 32768.

Skill metadata does not grant tool permissions. Experimental `allowed-tools`
is informational. `disable-model-invocation: true` hides the skill, including
an earlier same-named skill overridden by a higher-precedence opt-out.

Bounds include 64 roots/skills, a 12 KiB catalog, 32 KiB `SKILL.md` files,
four scan levels, 1024 directories/4096 entries, and 200 listed resources.
The registry is fixed for the run; rediscover when changing available skills.

Current limits: no built-in downloader/installer, slash-command activation,
or protected compaction pinning. The model is instructed to reload instructions
if they were compacted out of its working context. See [adapter details](docs/SKILLS_MCP.md).

## MCP clients

### Inspect or use a local server

```sh
mue tools --mcp-config examples/mcp/echo/config.json
mue ask --mcp-config examples/mcp/echo/config.json --tools mcp_echo_echo "Echo Hello."
```

The bundled echo server uses Python's standard library. Install its dependency
before running the example; the engine itself does not depend on Python.

### Version-1 configuration

Create `mcp.json`:

```json
{
  "version": 1,
  "servers": {
    "local": {
      "transport": {
        "type": "stdio",
        "command": "your-mcp-server",
        "args": ["--data", "{config_dir}/data"],
        "env": {"SERVICE_TOKEN": "MY_SERVICE_TOKEN"}
      },
      "tools": ["lookup"]
    },
    "remote": {
      "transport": {
        "type": "http",
        "url": "https://your-server.example/mcp",
        "headers_env": {"Authorization": "MCP_AUTHORIZATION"}
      },
      "tools": ["search"]
    }
  }
}
```

This is μe's manifest shape, not a drop-in `mcpServers` configuration from
another client. Unknown fields are rejected. `--mcp-config` is repeatable.
Replace placeholders and remove server entries you do not use. Every declared
server is initialized; a missing local executable or credential can also block
a remote-server test.

- Stdio uses direct command/argument execution. Bare commands resolve through
  PATH; relative command paths with separators resolve from the manifest directory.
- `{config_dir}` is the manifest's canonical directory; path-prefixed arguments
  use native path joining, including on Windows.
- Stdio servers start in the initial workspace and are shared by agents in the
  CLI process. They do not relocate to delegated worktrees automatically.
- HTTP uses Streamable HTTP. Prefer HTTPS; URL credentials and fragments are
  rejected. Automatic redirects and request retries are disabled.
- `tools` is an optional allowlist of **remote names**; omission imports all
  discovered tools within limits.

### Credentials

`env` maps child variable names to **host process environment variable names**.
`headers_env` maps HTTP header names to host process variable names. Values in
the manifest are references, not inline secrets or `{env:...}` templates.

For Authorization, the referenced value must be the complete header:

POSIX:

```sh
export MCP_AUTHORIZATION='Bearer YOUR_TOKEN'
mue tools --mcp-config mcp.json
```

PowerShell:

```powershell
$env:MCP_AUTHORIZATION = 'Bearer YOUR_TOKEN'
mue tools --mcp-config mcp.json
```

Use your host's secure secret-loading mechanism rather than committing tokens
or leaving them in shell history. `--env-file` configures the model and does
not export MCP credential variables. Known model-provider keys are removed
from child environments unless explicitly forwarded by the manifest.

### Tool names, results, and replay

Remote tools become `mcp_<server>_<tool>`, with a stable digest suffix when
normalization/shortening is needed. Use `mue tools --mcp-config mcp.json` to find
the exact name, then select that name with the normal `--tools` allowlist.

MCP results preserve content blocks, `structuredContent`, and `isError` as JSON
inside the native tool result. Binary/media blocks remain bounded JSON data,
not an automatic browser/media-processing pipeline.

Default contracts are `writes: true`, `idempotent: false`. Server annotations
alone do not authorize replay. For a documented, genuinely safe search tool,
the `remote` server entry can be:

```json
{
  "transport": {
    "type": "http",
    "url": "https://your-server.example/mcp",
    "headers_env": {"Authorization": "MCP_AUTHORIZATION"}
  },
  "tools": ["search"],
  "contracts": {
    "search": {"idempotent": true, "writes": false}
  }
}
```

This is especially relevant to read-only reviewers. Do not mark an unsafe write
idempotent to make recovery convenient.

The original call ID, actor, and operation namespace are sent as vendor `_meta`
fields. They do not establish exactly-once execution or global server-side
deduplication. The adapter does not retry ambiguous calls, expired-session
POSTs, or tool POST failures. Cancellation is best-effort on the server; effects
may already have happened.

### Limits and initial scope

- 1 MiB manifests and incoming stdio/JSON/SSE frames.
- 16 servers, 16 discovery pages, 128 advertised tools per server.
- At most 128 tools per engine; leave room for supervised host tools.
- 16 KiB schemas/descriptions and bounded SDK queues.
- Four concurrent HTTP requests per server.
- Startup/discovery deadlines capped at 60 seconds; calls use the host's tool
  deadline and output budget.

The tool registry is fixed for a run. Source bindings include the transport
configuration, manifest directory, and initial workspace. Restore the same
sources to resume; changed bindings are rejected before dispatch.

Currently supported: **MCP tools over stdio and Streamable HTTP**, using official
Rust SDK `rmcp` 3.13.0. Not implemented: OAuth login/refresh, MCP resource/prompt
APIs, sampling/roots/elicitation handlers, tasks, multi-round input, or live
registry updates. Unix forced-termination cleanup does not yet use the native
command crash guard. See [MCP contracts](docs/SKILLS_MCP.md).

## Command toolkits

Command toolkits use μe's own JSON-over-stdio protocol, not MCP.

```sh
mue tools --toolkit examples/toolkits/arithmetic/manifest.json
mue ask --toolkit examples/toolkits/arithmetic/manifest.json --tools sum_numbers "Sum 3, 8, 13, 21, and 34."
```

A version-1 manifest declares `name`, `command`, optional `args`, and `tools`.
Each tool has a name, description, JSON input schema, `idempotent`, and `writes`.
`{toolkit_dir}` resolves supporting files relative to the manifest directory.

The process receives one JSON request on stdin:

```json
{
  "version": 1,
  "id": "direct",
  "tool": "sum_numbers",
  "input": {"numbers": [3, 8, 13, 21, 34]},
  "context": {"workspace": "/your/workspace"}
}
```

It must return matching version/identity and exactly one result or error:

```json
{"version": 1, "id": "direct", "result": {"sum": 79}}
```

```json
{"version": 1, "id": "direct", "error": "Invalid input"}
```

Output, deadlines, and replay are bounded by the native host. The sample needs
Python; another toolkit can use any explicitly installed compatible executable.
Inspect [the manifest](examples/toolkits/arithmetic/manifest.json) and
[implementation](examples/toolkits/arithmetic/toolkit.py) before enabling it.

## Native Flow workflows

Flow is a native deterministic interpreter, not a background model observer.
Use it for event-driven reviews, checks, timers, and deferred agent calls:

```sh
mue flow schema
mue flow validate examples/flows/finish.json
mue run --swarm --flow examples/flows/finish.json --run-file flow.sqlite "Complete the task; the finisher will inspect the result."
```

The [finish example](examples/flows/finish.json) waits for root completion,
invokes a read-only finisher, and returns its recorded answer as the report.

Triggers:

- `event`: committed events after registration, such as `agent.completed`.
- `state`: current truth and false-to-true transitions of a native condition.
- `after`: a persisted timer.

Instructions include `set`, `parse_json`, `assert`, `if`, bounded `repeat`,
`tool`, `invoke`, `spawn`, `join`, `wake`, `wait`, `delay`, `emit`, and `return`.
References have the form `{"ref":"vars.summary.text"}`; available roots include
`vars`, `event`, `run`, `agents`, and `tasks`.

Programs are immutable by ID. Required workflows must activate and complete;
`report: true` selects a root-owned workflow's return value as the report.
Agents can cancel optional workflows only. Once a required reporter is
installed, an agent cannot install a second reporter.
Unmet required conditions can leave a paused, inspectable run.

Program state, scope, timers, joins, and effect identities are persisted. Waiting
flows release execution capacity and issue no model requests unless an agent
instruction actually invokes/spawns work. They cannot obtain a fresh budget
or bypass delegation depth. See [full Flow syntax and bounds](docs/FLOWS.md).

## Git workflows

Use Git policies only in a trusted, clean, committed repository. μe creates
run-owned worktrees; writable descendants get separate worktrees.

```sh
mue run --swarm --git-policy reviewed-git-policy.json --flow examples/flows/checkpoints.json --flow examples/flows/verify-and-publish.json --run-file git-run.sqlite "Implement the requested change, call milestone at meaningful boundaries, and finish through the pinned verification workflow."
```

**This is a publishing workflow.** Review the policy, commands, remote, branch,
and `publish` setting before running it. The bundled
[git-policy.json](examples/git-policy.json) has `publish: true`; do not use it
unchanged merely to inspect a repository.

Native Git operations include `milestone`, `git_checkpoint`, `git_integrate`,
`git_verify`, and `git_publish`. Milestones park work for review; commits and
verification bind to the exact parent/tree/candidate and workset. Publication
requires host-produced evidence and uses the pinned remote/ref. Shell commands
are outside these native Git gate guarantees.

Resume uses the saved Git policy: omit `--git-policy` on resume. Policy changes
require a new run. Replay-safe verification must be explicitly declared for
every pinned check. Worktrees and artifacts remain for inspection; use
`git worktree list` rather than force-cleaning live run state.
See [Git contracts](docs/GIT_WORKFLOWS.md).

## Automation and embedding

### Text, JSON, and event output

```sh
mue ask --json --ephemeral --tools none "Explain the assumptions."
mue run --events --run-file automated.sqlite "Complete the bounded task."
```

- Default output is human-readable; activity/diagnostics may use stderr.
- `--json` emits one final JSON result.
- `--events` emits newline-delimited JSON events.
- `--json` and `--events` are mutually exclusive.

Plain `ask --json` has `result`, `elapsed_ms`, and `session_file` fields.
Supervised `run --json` emits a run report directly, with status, text, agent/
request counts, charged tokens, and verification/publication information.
Do not assume both modes have the same outer envelope.

Events include model/text/tool activity, retries, compaction, and turn endings.
Supervised streams add agent identity and durable run events. A live
`stream_gap` means the bounded subscriber missed activity; inspect durable state
and the final report instead of treating a live stream as complete evidence.

### NDJSON worker

```sh
mue worker --workspace ./research --session-file worker.json
```

The worker always uses NDJSON. Keep stdin open, wait for `ready`, then send one
JSON command per line:

```jsonl
{"type":"prompt","text":"Inspect the available evidence."}
{"type":"status"}
{"type":"cancel"}
{"type":"resume"}
{"type":"reset"}
{"type":"shutdown"}
```

These illustrate distinct operations, not a batch to send blindly:

- `prompt` starts a turn; wait for `turn_end` before another prompt.
- `status` is allowed during work.
- `cancel` cancels the active turn; idle cancellation returns `idle`.
- `resume` is for an interrupted active turn, not a completed/cancelled task.
- `reset` replaces the conversation with a fresh engine when idle and saves it
  if durable storage is selected.
- `shutdown` cancels/drains active work and exits.

The worker accepts eight queued commands. The line limit is the larger of
256 KiB and twice the session prompt limit plus 1 KiB, capped at 2 MiB
plus 1 KiB. It includes the JSON envelope, escapes and line terminator.
The core's prompt limit still applies. Busy/invalid operations return structured
error events. This worker is not an MCP server.

### Rust and C hosts

| Interface | Entry points / responsibility |
| --- | --- |
| Pure Rust agent | `mue-core::Engine`; host drives model/tool/done actions. |
| Native Rust turn | `mue-runtime::run_turn` with provider, registry, context, and optional storage. |
| Native supervised Rust | `ManagedRun`, `ManagedConfig`, live control, Flow, and pinned contracts. |
| C engine ABI 1 | `mue_create`, `mue_apply`, `mue_status`, `mue_output`, `mue_free`. |
| C control ABI 1 | Corresponding `mue_control_*` functions. |

C libraries are `mue_ffi.dll`, `libmue_ffi.so`, or `libmue_ffi.dylib`.
Handles are opaque; returned output bytes are borrowed until the next operation/
free and are not NUL-terminated. The C core/control interfaces perform no I/O:
custom hosts own authorization, credentials, transport, storage, and dispatch.

Rust hosts can install `SkillCatalog` and `McpClients` into `ToolRegistry`.
Keep MCP connections alive while tools use them and await `shutdown` before
stopping Tokio, even after an installation/run failure.

See [host API](docs/HOST_API.md), [control API](docs/CONTROL_API.md), and
[the Rust example](crates/mue-runtime/examples/embedded.rs).

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Normal task completion or a successful inspection/control operation. |
| `1` | Runtime/configuration/I/O failure, or a direct tool's error result. |
| `2` | CLI usage/argument error or prohibited nested managed invocation. |
| `3` | A non-cancelled task ended without normal completion. |
| `130` | Cancellation; supervised runs also use it for a paused outcome. |

Inspect structured task status and `verification.status` as well as the process
code. Completion without a configured contract is not verified acceptance.

## Budgets, deadlines, and retries

Default supervised bounds (explicit flags or profile entries override them):

| Budget | Default | `--slm` |
| --- | ---: | ---: |
| Concurrent model requests | 4 | 1 |
| Created agents, including root | 32 | 4 |
| Run-wide model requests | 256 | 32 |
| Run-wide token admission | 1000000 | 262144 |
| Requests per child | 12 | 12 |
| Concurrent children per parent | 2 | 2 |
| Root/finalizer request reserve | 8 | 4 |
| Root/finalizer token reserve | 32768 | 32768 |
| Delegation levels, including root | 4 | 4 |

Token admission is estimated and usage is accounted when reported; it is not an
exact billing guarantee. Compaction, retries, descendants, and uncertain model
outcomes consume run budgets. External MCP/tool services may have their own
untracked costs. Waiting and reopening do not refill consumed capacity.

Turn/transport defaults:

| Setting | Default |
| --- | ---: |
| Normal model steps per turn | 32; `--slm` 12 |
| Requested output tokens | Quarter of context, capped at 4096; `--slm` cap 2048 |
| Whole turn/run deadline | 300 seconds |
| Tool deadline | 30 seconds |
| Provider request deadline | 120 seconds |
| Provider stream idle deadline | 45 seconds |
| Model retries after initial attempt | 5; `--slm` 1 after 500 ms |
| Soft turn-limit extensions | 5, adding 5 steps each; `--slm` 0 |

The `--ollama` shortcut allows more time for a large local prompt to reach
its first generated token. The following defaults apply per invocation,
including on resume. Each explicit timeout replaces only its own column.
Profiles and the `--api ollama` form retain ordinary transport defaults.

| `--ollama` window | Whole turn/run | Request | Idle stream |
| --- | ---: | ---: | ---: |
| Up to 32,768 | 300 s | 120 s | 45 s |
| 32,769–65,536 | 380 s | 300 s | 290 s |
| Above 65,536 | 600 s | 540 s | 530 s |

Default retry waits are 10, 15, 20, 25, and 30 seconds. Provider `Retry-After`
minimums take precedence. Transport errors, malformed transport responses, and
HTTP 408/429/5xx are retryable; ordinary 400/authentication failures/refusals are
not repeatedly sent. Explicit provider context overflow compacts before retry.

Soft extensions preserve the original task, counters, and completed tools;
`--limit-retries 0` disables them. With defaults, at most 57 normal model steps
are available before other time/run ceilings intervene. Repeated identical
effects trigger closing guidance rather than unlimited delegation.

Resume retains saved policy by default. Explicit supervised limit/recovery
flags can adjust it without erasing spent/reserved capacity or shortening a
committed retry deadline:

```sh
mue resume --run-file study.sqlite --max-requests 512 --max-tokens 2000000
mue resume --run-file study.sqlite --max-steps 64 --retries 8
```

Relevant environment equivalents are `MUE_RETRIES`, `MUE_RETRY_DELAY_MS`,
`MUE_RETRY_INCREMENT_MS`, `MUE_RETRY_MAX_DELAY_MS`, `MUE_LIMIT_RETRIES`,
`MUE_STEP_INCREMENT`, `MUE_FINALIZATION_REQUESTS`, `MUE_FINALIZATION_TOKENS`,
`MUE_CHILD_MAX_REQUESTS`, `MUE_MAX_CHILDREN`, `MUE_NO_PROGRESS_LIMIT`,
`MUE_REQUEST_TIMEOUT_SECONDS`, and `MUE_IDLE_TIMEOUT_SECONDS`.

Child request/concurrent-child/repetition restrictions accept zero to disable
that restriction; global request/token/agent/depth bounds still apply.
See [recovery policy](docs/RECOVERY.md).

## Command reference

| Command | Purpose / required selector |
| --- | --- |
| `mue`, `mue chat` | Interactive conversation. |
| `mue ask [options] <prompt>` | One task; `-` reads stdin. |
| `mue run [options] <prompt>` | Supervised task; `-` reads stdin. |
| `mue resume [options]` | Requires a session ID/file or run file. |
| `mue status --run-file <db>` | Inspect saved run; add `--tree`, `--json`, or live `--watch`. |
| `mue pause --run-file <db>` | Drain/pause a live run. |
| `mue cancel --run-file <db>` | Cancel a live run and descendants/workflows. |
| `mue swarm on\|off --run-file <db>` | Change live delegation mode. |
| `mue message --run-file <db> <text>` | Queue durable user steering. |
| `mue explain --run-file <db> [id]` | Recorded agent/Flow/publication information. |
| `mue runs` | List checkpoints in the selected default run directory. |
| `mue flow schema` | Print Flow JSON schema; no model required. |
| `mue flow validate <file>` | Validate a Flow program; no model required. |
| `mue worker [options]` | Persistent NDJSON worker. |
| `mue tools [options]` | Installed registry contracts; no model required. |
| `mue tool <name> <json\|-> [options]` | Direct invocation; no model required. |
| `mue skills [options]` | Skill metadata and diagnostics; no model required. |
| `mue --help`, `mue help` | CLI help; `-h` is an alias. |
| `mue --version`, `mue version` | Version/ABI; `-V` is an alias. |

## Option reference

All public long options are listed below. “Unset” means use the configured
source or omit the option, not a literal CLI value.

### Model and provider

| Option | Default / values | Effect |
| --- | --- | --- |
| `--config <path>` | Unset | JSON model/recovery/run profile. |
| `--env-file <path>` | `.env` in cwd, then parent | Provider environment file. |
| `--ollama <model>` | Off | Loopback native Ollama shortcut; skips provider environment. |
| `--slm` | Off | [Small-model preset](#local-ollama-and-small-models) for any protocol. |
| `--slm-rows` | Off; requires `--slm` | Show the optional [row-selection arguments](docs/ACCEPTANCE.md#selecting-rows) in the calculator schema. |
| `--base-url <url>` | Configured; otherwise OpenAI `/v1` or local Ollama | Base or complete supported endpoint. |
| `--api-key <key>` | Configured; empty allowed | Bearer credential; prefer private environment settings. |
| `--api <type>` | Inferred, otherwise `chat_completions` | `chat_completions`, `responses` or `ollama`. |
| `--model <id>` | Required unless supplied elsewhere | Model ID; `--model-id` is an alias. |
| `--context-window <tokens>` | Required; `--ollama` 16384 | Served total capacity. |
| `--reasoning <effort>` | Omitted | Supported effort or `default` to clear configuration. |
| `--reasoning-summary <type>` | Omitted | Responses: `auto`, `concise`, `detailed`. |
| `--reasoning-mode <mode>` | Omitted | Responses: `standard`, `pro`. |
| `--reasoning-context <type>` | Omitted | Responses: `auto`, `current_turn`, `all_turns`. |
| `--thinking <type>` | Omitted; Ollama + `--slm` disabled | Chat extension or native Ollama: `enabled`, `disabled`. |
| `--output-limit-field <key>` | `max_completion_tokens` | Chat alternative: `max_tokens`. |
| `--model-param <key=JSON>` | Unset; repeatable | Non-reserved provider-specific parameters. |
| `--request-timeout-seconds <n>` | `120` or [large local default](#budgets-deadlines-and-retries) | Provider deadline, 1–86400 seconds. |
| `--idle-timeout-seconds <n>` | `45` or [large local default](#budgets-deadlines-and-retries) | Provider idle deadline, 1–86400 seconds. |

### Workspace, instructions, and extensions

| Option | Default | Effect |
| --- | --- | --- |
| `--workspace <path>` | Current directory | Existing native tool workspace. |
| `--write-path <file>` | Off; repeatable | [Limit native file changes](#limit-writes-to-named-files) to exact workspace-relative paths. Requires an explicit mutation tool in `--tools`. |
| `--retrieve <file>` | Off | For `ask` or `run`, attach [matching lines from one workspace file](#retrieve-evidence-from-one-file). |
| `--instructions <text>` | Native agent instructions | Replace the default instruction text. |
| `--instructions-file <path>` | Unset | Read UTF-8 instruction text, taking precedence over inline text. |
| `--tools <names>` | All installed; `--slm` five read-only built-ins plus selected extensions | Comma-separated names without spaces, or `none`. |
| `--toolkit <manifest>` | Unset; repeatable | Install a command toolkit. |
| `--skills` | Off | Discover trusted conventional project/user skill roots. |
| `--skills-dir <path>` | Unset; repeatable | Add a trusted skill directory/container. |
| `--mcp-config <path>` | Unset; repeatable | Connect explicitly configured MCP servers. |
| `--system-paths` | Off | Permit native file tools outside the workspace. |

### State and output

| Option | Default | Effect |
| --- | --- | --- |
| `--session <id>` | Fresh ID for plain `ask` | Named JSON conversation. |
| `--session-file <path>` | Unset | Explicit JSON checkpoint. |
| `--state-dir <path>` | Platform state directory | Session/default-run storage selection. |
| `--ephemeral` | Off | Memory-only session/supervision; incompatible with selected saved state. |
| `--run-file <path>` | Fresh default path for supervised work | Explicit SQLite run; also selects supervision for `ask`. |
| `--json` | Off | One JSON result or machine-readable inspection/control reply. |
| `--events` | Off | NDJSON event stream; incompatible with `--json`. |
| `--tree` | Off | Request agent-tree status presentation. |
| `--watch` | Off | Live event-driven `status`; requires a run file. |
| `--detach` | Off | Background durable `run`, `ask`, or `resume`. |

### Context, budgets, and coordination

| Option | Default | Effect |
| --- | ---: | --- |
| `--max-steps <n>` | 32; `--slm` 12 | Normal model steps per turn before soft extensions. |
| `--max-output-tokens <n>` | Quarter of window, cap 4096; `--slm` cap 2048 | Inclusive generated-output token ceiling. |
| `--context-bytes <n>` | 262144; [scales for Ollama](#context-window-and-output) | Independent request-context byte budget. |
| `--no-compact` | Off | Disable automatic summarization. |
| `--compact-percent <n>` | 80; native Ollama `--slm` from 16K: 95 | Compaction threshold, 50–95. |
| `--timeout-seconds <n>` | 300 or [large local default](#budgets-deadlines-and-retries) | Whole turn/run deadline; positive, at most one year. |
| `--tool-timeout-seconds <n>` | 30 | Tool deadline; positive, at most one year. |
| `--swarm` | Off | Authorize bounded autonomous delegation. |
| `--concurrency <n>` | 4; `--slm` 1 | Concurrent model-request admission. |
| `--max-agents <n>` | 32; `--slm` 4 | Run-wide agent creation, including root. |
| `--max-requests <n>` | 256; `--slm` 32 | Run-wide model-request ceiling. |
| `--max-tokens <n>` | 1000000; `--slm` 262144 | Run-wide token admission ceiling. |
| `--reserve-requests <n>` | 8; `--slm` 4 | Root/finalizer reserve, bounded by a quarter of the ceiling. |
| `--reserve-tokens <n>` | 32768 | Root/finalizer token reserve, similarly bounded. |
| `--child-max-requests <n>` | 12 | Per-child allowance; zero disables this restriction. |
| `--max-children <n>` | 2 | Concurrent children per parent; zero disables this restriction. |
| `--no-progress-limit <n>` | 3 | Identical-effect closing guidance; zero disables this restriction. |
| `--flow <path>` | Unset | Install a Flow program; repeatable. |
| `--git-policy <path>` | Unset | Pin Git checks/target in an isolated durable run. |
| `--contract <path>` | Unset | Pin version-1 artifact, calculation or reply checks. |

### Retry and completion policy

| Option | Default | Effect |
| --- | ---: | --- |
| `--retries <n>` | 5; `--slm` 1 | Model retries after the initial attempt. |
| `--retry-delay-ms <n>` | 10000; `--slm` 500 | Initial local retry wait. |
| `--retry-increment-ms <n>` | 5000 | Added wait per retry. |
| `--retry-max-delay-ms <n>` | 30000 | Local cap; provider Retry-After minimum still applies. |
| `--limit-retries <n>` | 5; `--slm` 0 | Soft turn-limit extensions; zero disables them. |
| `--step-increment <n>` | 5 | Additional normal steps per extension. |

## Troubleshooting

| Symptom | Check / action |
| --- | --- |
| Model/context setting required | Configure the actual model ID and context capacity through the environment/profile or CLI. |
| Endpoint/API conflict | Use a supported base/full endpoint and matching API; remove URL query/credentials/fragments. |
| HTTP auth failure | Check the selected model credential or MCP process variable. Do not paste secrets into diagnostics. |
| Unsupported reasoning/parameter error | Remove unsupported settings; μe does not silently switch APIs or reasoning modes. |
| `session_idle` | The JSON turn already ended. Use another `ask` with the same session. |
| `run_exists` | Select a new run file or use `resume` for the existing run. |
| Saved state is busy | Stop/wait for the owning process; do not bypass its lock. |
| `session_tools` / `run_tools` | Restore the same capabilities, schemas, skill roots, MCP manifest, and initial workspace. |
| `path_denied` | Use a workspace-relative native file path; review authority before enabling `--system-paths`. |
| `write_scope`, `write_denied` | Check the [file list and path spelling](#limit-writes-to-named-files). Use the same list on reopen. |
| `unknown_tool` / tool not installed | Inspect `mue tools`; enable the toolkit/skill/MCP source and use its exact name. |
| No skills listed | Check opt-in flags, `SKILL.md` metadata/size, opt-outs, root existence, and catalog diagnostics. |
| `mcp_connect` / `mcp_auth` | Verify the executable/dependencies or endpoint, and process-environment credential references. |
| MCP server errors are opaque | Server stderr is suppressed. Launch it independently in a trusted environment to diagnose startup. |
| MCP discovery limit/error | Check pagination, schemas, selected names, and server-side exposed tool count; the advertised count is also bounded. |
| Context/compaction failure | Correct capacity, shrink instructions/catalog/prompt, inspect errors, or start a fresh session at the history cap. |
| Output-limit error | Request smaller/readable pages. An MCP call may have completed; do not repeat a write just to recover its output. |
| Deadline/paused run | Inspect durable status and partial artifacts, then resume with justified limits/timeouts. |
| No live watch/control | The host is not running. Inspect saved status and resume the run first if appropriate. |
| Detach readiness failure | Inspect the printed log; slow server startup may exceed the launcher's 45-second readiness wait. |
| Swarm did not produce required reviews | Inspect actual agent outcomes; increase justified allowances or revise the workflow. Do not score requested mode as actual completion. |
| Git publishing blocked | Check pinned policy, clean candidate, reviewer completion, current receipts, and remaining work; do not bypass the native gate. |

Back up persistent state before diagnosis. Preserve failure evidence and redact
credentials, private prompts, file contents, and response data before sharing.

## Safety and current limitations

1. **No OS sandbox.** File path checks do not sandbox commands or MCP servers.
   Run under appropriate OS permissions and use narrow capability allowlists.
2. **Trust installed instructions and executables.** Review repository
   `AGENTS.md`, skill packages, toolkit manifests, MCP commands, and Git checks
   before enabling them.
3. **Protect durable data.** Credentials are kept out of engine configuration,
   but prompts, instructions, research data, and tool outputs are saved.
   Sensitive values included in those inputs can still enter history.
4. **Cancellation is not rollback.** Inspect uncertain effects before another
   non-idempotent call. Stable IDs do not by themselves guarantee exactly-once execution.
5. **Use explicit publication authority.** A publishing Git policy authorizes
   its target; ordinary shell commands remain outside native publication gates.
6. **Research needs evidence review.** No built-in universal web search,
   browser/PDF pipeline, citation truth validator, or guarantee of factual prose.
7. **Bounds are intentional.** Context, stored history, queues, tool output,
   agent expansion, and workflow state are finite.
8. **Initial extension scope is limited.** Skills lack installer/slash-command/
   protected-compaction support. MCP exposes tools only; OAuth and advanced APIs,
   live registry changes, and Unix crash-guard integration remain follow-ups.
9. **Swarm quality is not automatic.** The engine bounds collaboration, but
   actual delegation, reviewer completion, and scientific correctness depend
   on the model, task, evidence, and review procedure.

## Reproducibility and development

### Record a research run

Keep, without credentials:

- The exact question, instructions, source snapshots/URLs/access dates, and hashes.
- Executable version and SHA-256.
- Model/deployment/API/context settings and supported reasoning/custom parameters.
- Tools, skill/MCP/toolkit configurations, contracts, and Flow/Git policies.
- Initial workspace, run/session path, budgets, retries, and deadlines.
- Final status, reviewer outcomes, verification receipts, artifacts, and errors.
- Measurement method and whether execution was native or cross-compiled.

Do not equate native completion, declared acceptance, required reviewer
completion, and factual correctness. They are separate outcomes. Provider
usage is not an exact price calculation; local CPU/RAM figures exclude remote
model-serving hardware.

### Development verification

From the repository's `mue/` directory, with a native compiler/linker:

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

Python 3.12 is used by CI for executable fixtures/benchmarks. Java 17 is used
for TLA+ checks. These are development dependencies, not engine runtime
requirements. Fixture tests use local scripted providers; formal checks test
recovery policy and planted defects, not model quality.

The [native desktop CI](../.github/workflows/mue-desktop.yml) covers Windows,
macOS, and Linux. See [verification records](reports/verification/README.md)
and [architecture contracts](docs/BASELINE.md).

### Evaluate the engine itself

From a checkout or an extracted package, inspect the saved LFM3 scores
without starting Ollama. Each row is a separate run; medians include failed
cases. The tests regrade the evidence:

```sh
python scripts/slm_reports.py --details
python scripts/slm_reports.py --case energy --details --usage
python scripts/slm_reports.py --build scoped --case port_adapter --details --usage
python scripts/slm_reports.py --build scoped --case late_refund --details --usage
python scripts/slm_reports.py --build scoped --case refund_128 --details --usage
python scripts/slm_reports.py --build scoped --case inference --details --usage
python scripts/slm_reports.py --build scoped --case charger --details --usage
python scripts/test_slm_benchmark.py -q
python scripts/test_slm_wide.py -q
```

Use `--build scoped` for the Windows build with `--write-path`. The
default, `--build final`, covers the full context and task comparison
before that option was added. Use `--build release` for the first
reserved tasks and `--build previous`
for the earlier package's larger-window controls. `--details` shows the
first missing workflow step, unexpected tool errors, interruptions,
output-limit hits and other failed checks where the report contains that
evidence. For exact edits it locates the first changed line or identifies
an unchanged file. `--case` selects one named task
across the available settings, keeping each measurement separate.
`--usage` shows total time, request attempts and reported tokens. The
input total already includes cached tokens. A partial count excludes
unreported tokens even if the supervisor charged a reservation for
them. Where per-request counters are available, the report also shows
the largest observed input and how often generation reached its limit.

Synthetic local-provider measurements from a source checkout:

```sh
python scripts/measure.py --output reports/new-measurement/results.json
```

Bounded evaluation with `lfm3:latest` installed on local Ollama:

```sh
python scripts/benchmark_slm.py --mode slm4k --suite all --out benchmarks/work/new-4k.json
python scripts/benchmark_slm.py --mode slm --suite extra --out benchmarks/work/new-extra.json
python scripts/benchmark_slm.py --mode slm4k --suite readonly --out benchmarks/work/new-readonly.json
python scripts/benchmark_slm_invoice.py --out benchmarks/work/new-invoice.json
python scripts/benchmark_slm_invoice.py --restrict-writes --out benchmarks/work/new-invoice-restricted.json
python scripts/benchmark_slm_context.py --size 131072 --access retrieve --single --named --out benchmarks/work/new-retrieval.json
python scripts/benchmark_slm_context.py --size 131072 --access search --thinking enabled --output-tokens 1024 --out benchmarks/work/new-search.json
python scripts/benchmark_slm_context.py --size 32768 --single --named --out benchmarks/work/new-inline.json
python scripts/benchmark_slm_lookup.py --out benchmarks/work/new-lookup.json
python scripts/benchmark_slm_lookup.py --inventory --cite --out benchmarks/work/new-citations.json
python scripts/benchmark_slm_lookup.py --inventory --cite --transfer --out benchmarks/work/new-transfer.json
python scripts/benchmark_slm_tasks.py --suite challenge --out benchmarks/work/new-challenge.json
python scripts/benchmark_slm_tasks.py --suite holdout --out benchmarks/work/new-holdout.json
python scripts/benchmark_slm_tasks.py --suite validation --out benchmarks/work/new-validation.json
python scripts/benchmark_slm_tasks.py --suite validation --restrict-writes --out benchmarks/work/new-validation-restricted.json
python scripts/benchmark_slm_tasks.py --suite c_api --out benchmarks/work/new-c-api.json
python scripts/benchmark_slm_tasks.py --suite c_api_guided --out benchmarks/work/new-c-api-guided.json
python scripts/benchmark_slm_tasks.py --suite c_api_guided --restrict-writes --out benchmarks/work/new-c-api-restricted.json
python scripts/benchmark_slm_tasks.py --suite formulas --out benchmarks/work/new-formulas.json
python scripts/benchmark_slm_tasks.py --suite readback --out benchmarks/work/new-readback.json
python scripts/benchmark_slm_tasks.py --suite rows --slm-rows --out benchmarks/work/new-rows.json
python scripts/benchmark_slm_tasks.py --suite replies --slm-rows --out benchmarks/work/new-replies.json
python scripts/benchmark_slm_tasks.py --suite checked --slm-rows --out benchmarks/work/new-checked.json
python scripts/benchmark_slm_tasks.py --suite net --slm-rows --out benchmarks/work/new-net.json
python scripts/benchmark_slm_tasks.py --suite net_guided --slm-rows --out benchmarks/work/new-net-guided.json
python scripts/benchmark_slm_tasks.py --suite stock --slm-rows --out benchmarks/work/new-stock.json
python scripts/benchmark_slm_tasks.py --suite ledger --out benchmarks/work/new-ledger.json
python scripts/benchmark_slm_tasks.py --suite ledger_guided --restrict-writes --out benchmarks/work/new-ledger-guided.json
python scripts/benchmark_slm_tasks.py --suite ledger_transfer --restrict-writes --out benchmarks/work/new-ledger-transfer.json
python scripts/benchmark_slm_tasks.py --suite ledger_transfer_guided --restrict-writes --out benchmarks/work/new-ledger-transfer-guided.json
python scripts/benchmark_slm_tasks.py --suite ledger_checked --restrict-writes --out benchmarks/work/new-ledger-checked.json
python scripts/benchmark_slm_tasks.py --suite ledger_scale --restrict-writes --out benchmarks/work/new-ledger-scale.json
python scripts/benchmark_slm_tasks.py --suite ledger_scale --slm-rows --restrict-writes --out benchmarks/work/new-ledger-rows.json
python scripts/benchmark_slm_tasks.py --suite ledger_counted --slm-rows --restrict-writes --out benchmarks/work/new-ledger-counted.json
python scripts/benchmark_slm_tasks.py --suite ledger_sorted --restrict-writes --out benchmarks/work/new-ledger-sorted.json
```

`all` and `extra` explicitly grant the same seven tools to each build,
including file writes in isolated temporary workspaces. `readonly` repeats
the 17 tasks without artifacts using the preset's five default tools.
`benchmark_slm_lookup.py` tests [query expansion](#look-up-a-cited-line)
on ten questions, or six different questions with `--transfer`. Each set
includes two absent items. Use `--inventory` for direct crate answers,
`--inventory --no-copy-hint` for the initial prompt and `--inventory --cite`
for line selection followed by host extraction.
The separate invoice script runs the [supervised example](#check-a-local-models-work)
at 4K and 16K on two seeds. It checks both the model's reply and the host's
verification receipt against the files and the recorded tool calls.
`c_api` tests extraction, repair and porting against the shipped C
headers with synthetic callers. `c_api_guided` adds the same
[project conventions](examples/slm/c-api-guide.md) as `AGENTS.md` to
each temporary workspace. The grader compares required C files byte for
byte and never executes the model's code.
For the invoice and supervised scripts, `--restrict-writes` adds one
`--write-path` per named output. It keeps the scoring rules for the
requested work. An attempt to write another file still fails the scope
check even when the host refused it.
`formulas` adds calculator syntax to four supervised tasks. `readback`
keeps those hints and adds a full-file read instruction to the three
tasks requiring it. `net` repeats the `checked` reconciliation with
additional checks for the ID list. `net_guided` adds calculator syntax
and a readback instruction to that same request, keeping all checks.
The `ledger` workflow asks the model for one duplicate and uses native
tools to compute the net. `ledger_transfer` changes which rows repeat
and where they occur. Their `_guided` variants append the same selection
instructions. `ledger_checked` runs all four original requests with the
additional ID check. `ledger_scale` keeps that check and tests 32 and
128 rows. In each pair, changing one record changes the correct proposal
while leaving the net amount unchanged. `ledger_counted` asks for and
checks a model-initiated paid-row count before the first write.
`ledger_sorted` repeats the original prompt on the same rows ordered
by status and ID, with the new file hashes pinned.
On supervised tasks, repeat `--case` to select names within one suite;
`--output-tokens` changes the per-request allowance for reasoning,
tool calls and answer text.

In an extracted native archive, add `--exe .\mue.exe` on Windows or
`--exe ./mue` on macOS/Linux to these Python commands. Use Python 3.11 or
newer with SQLite. `psutil` is optional for the local model evaluators;
install it to include CPU and memory samples in the context and task reports.
Run these sequentially: the workload changes the active runner's context
allocation. Use fresh output paths. The script returns 1 if any case fails
or if the runner's reported context differs from the requested window.
See the [LFM3 comparison](reports/slm-lfm3/README.md) and the
[larger-context and supervised evaluation](reports/slm-wide/README.md)
for the settings, grading rules and limitations.

Live domain evaluation, from a repository checkout:

```sh
python scripts/benchmark_domains.py --binary ./target/release/mue --env-file model.env --context-window 131072 --output reports/new-domain-evaluation --domain research --mode standalone --acceptance
```

On Windows use `./target/release/mue.exe` for `--binary`. Replace the context
window with the actual capacity. Live evaluation consumes provider requests/
credits and runs task tools; use explicit credentials, bounded workloads, a
trusted environment, and a fresh output path. Consult the script's `--help`
before choosing the full workload.

Historical reports:

- [Native 0.2.0 measurements](reports/native-0.2.0/README.md).
- [Five-domain live evaluation](reports/domains-2026-12-09/README.md).
- [0.3 rerun, artifact reviews, and remaining defects](reports/domains-0.3.0/README.md).

Those reports identify their measured executable/model/workload. Their numbers
are not guarantees for later builds or different providers. Preserve failed
attempts instead of silently replacing them, and distinguish native execution
from target compilation.

### Package a native build

```sh
python scripts/package.py --output artifacts/my-package
python scripts/verify_package.py --output artifacts/my-package
```

Use a new output directory: existing archives and manifests are preserved. Packaging
includes selected native artifacts, documentation, examples, and SHA-256
manifest entries, never the live `.env` or model weights.
The second command compares both manifests and all archived files to the
current checkout and build. It checks local documentation links and scans
the synthetic model reports for private fields and paths. In a temporary
directory it checks both executable versions, one permitted and one
refused write per executable, all 18 C entry points and the three ABI
versions. It also validates the bundled Flow programs and regrades the
saved results. No model server is required.

### Further references

| Topic | Document |
| --- | --- |
| Model APIs, profiles, reasoning | [MODELS.md](docs/MODELS.md) |
| Compaction and snapshot migration | [COMPACTION.md](docs/COMPACTION.md) |
| Durable runs | [RUNS.md](docs/RUNS.md) |
| Agent collaboration | [SWARM.md](docs/SWARM.md) |
| Retries and bounded completion | [RECOVERY.md](docs/RECOVERY.md) |
| Exact arithmetic and acceptance | [ACCEPTANCE.md](docs/ACCEPTANCE.md) |
| Native workflows | [FLOWS.md](docs/FLOWS.md) |
| Git milestones and publication | [GIT_WORKFLOWS.md](docs/GIT_WORKFLOWS.md) |
| Skills/MCP selection and contracts | [SKILLS_MCP.md](docs/SKILLS_MCP.md) |
| Terminal/background operation | [WORKBENCH.md](docs/WORKBENCH.md) |
| Rust/C engine hosting | [HOST_API.md](docs/HOST_API.md) |
| Supervised control hosting | [CONTROL_API.md](docs/CONTROL_API.md) |
| Compatibility and versions | [MIGRATION.md](docs/MIGRATION.md) |

Licensed under Apache-2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE).
