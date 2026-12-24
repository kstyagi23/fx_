# Migration to μe

- The primary executable is `mue`; `ce` remains a compatibility entry point.
- Rust packages are `mue-core`, `mue-runtime`, `mue-cli`, and `mue-ffi`.
- The native library is `mue_ffi.dll`, `libmue_ffi.so`, or `libmue_ffi.dylib`.
  It retains ABI-1 `ce_*` exports and adds matching `mue_*` exports.
- New hosts include `mue.h`; `ce.h` remains available for existing hosts.
- `MUE_*` configuration has priority over corresponding `CE_*` aliases.
  Explicit CLI arguments have priority over both.
- New sessions use the platform state directory under `mue/sessions`.
  Open an old checkpoint using `--session-file`, or select its old directory
  using `--state-dir`. Files are not moved or rewritten just by the rename.
- Agent snapshot versions 1, 2, and 3 are readable. The C engine ABI remains 1.

The supervisor's run storage and Flow programs have their own version numbers.
An unsupported future format is rejected without overwriting it.

Version 0.2 uses control state/database version 2 and Flow language version 1.
Version-1 run state migrates on reopen. Missing old effect dispatch markers are
interpreted conservatively. Agent snapshot versions remain 1/2.

Version 0.3 writes engine snapshot **3**, control state/database **3**, and Flow
language **1**. Versions 1/2 migrate without discarding messages, completed
effects, ownership, or global usage. Older writers reject the new database
version. Engine/control C ABIs remain 1, with additive JSON operations.

Retry counts/deadlines, soft step extensions, configured provider parameters,
swarm finishing policy, and acceptance contracts are now durable. Legacy
supervisor retry bookkeeping is imported into the engine on reopen. Tool
documentation and optional argument additions are compatible; required
arguments, write flags, and replay semantics must still match.

Read [recovery](RECOVERY.md) for configurable delays and budget-preserving
resume, and [acceptance](ACCEPTANCE.md) for the new native tools and result gates.

## Additive skills/MCP clients

Skills and MCP use opt-in CLI flags and their own version-1 catalog/manifest
contracts. Existing runs without those flags are unchanged. Engine snapshot 3,
control/database 3, Flow 1, and both C ABIs remain unchanged.

Resume an extension-enabled run with the same installed skill names/locations
and MCP configuration. Native hosts additionally compare the
`x-mue-capability-id` tool-schema annotation, preventing a changed source from
receiving a resumed effect. Credential values remain runtime-only and may
rotate without changing the binding. See [the integration guide](SKILLS_MCP.md).

## Native Ollama and small-model settings

Engine snapshot 3, control/database 3, Flow 1 and C ABIs 1 are unchanged.
`model_options.api` now accepts `ollama`; optional `model_options.slm` defaults
to false and is omitted when false. Existing snapshots retain their settings.
Reopen a small-model session or run with the same `--slm` selection, protocol
and reasoning settings. Use a new checkpoint to switch from `/v1` to native
Ollama or change the preset. Older hosts may reject the new fields or API.
Rust hosts with exhaustive `Api` matches or `ModelOptions` literals should
handle `Api::Ollama` and initialize `slm`.

New CLI sessions reserve a quarter of the context for output, up to 4,096
tokens (2,048 with `--slm`). `--max-output-tokens` still takes precedence.
Saved limits and the standalone C/Rust defaults remain unchanged. Opening
a saved conversation with a larger registry keeps the saved tool selection.
The CLI's `--slm` preset defaults to five read-only built-ins. Explicitly
include `edit_file`, `write_file` or `apply_patch` in `--tools` to grant file mutations,
including when resuming a session that used those tools. Explicit extensions
and supervised control tools have their own capabilities.
`--slm` can [checkpoint short visible records locally](COMPACTION.md).
Count model requests using request metadata. The `compactions` total can now
include checkpoints that needed no summary generation.

For a pinned contract, `--slm` omits default-valued fields in the model's
initial instructions. An oversized `task_check` tool receipt can now return
`truncated: true` with status and bounded feedback. The saved contract and
the final verification report keep their full representations.

`edit_file` rejects identical old and new text with `edit_no_change` and
treats overlapping matches as ambiguous (`edit_match`).
`read_file.max_lines` is optional. Use UTF-8 offsets from the previous page;
invalid text or a split character at the offset produces a tool error. `search_files` and
`glob_files` match patterns under the requested root and return paths relative
to the workspace for files inside it. Do not prepend the search directory
again. A single `calculate.expression` can now use a [formula](ACCEPTANCE.md).
Batch expressions, referenced data and pinned checks retain their grammar.

## Long native inputs

New native Ollama CLI sessions scale their initial prompt and context byte
limits with the requested token window. New native `--slm` sessions at
16,384 tokens and above default to a 95% compaction trigger. Set
`--compact-percent 80` for the earlier trigger. Existing sessions keep their
saved byte limits and compaction policy, even when the runner window changes.
Start a fresh session to use the new defaults. See [limits](../usage.md#context-window-and-output).

When the `--ollama` shortcut requests a window larger than 32,768 tokens,
the CLI uses [longer turn, request and idle deadlines](../usage.md#budgets-deadlines-and-retries).
This also applies when reopening. To keep the old bounds, specify
`--timeout-seconds 300 --request-timeout-seconds 120 --idle-timeout-seconds 45`.
API profiles retain the previous timeout defaults.

The supervisor now permits a root task of up to 1 MiB. Child prompts, events
and messages retain their older bounds. The snapshot format stays at 3 and
the C ABIs stay at 1. An older supervisor cannot load a run with an initial
task over 64 KiB. Use the newer runtime for those runs. Embedded engines
keep their existing default limits unless the host selects different ones.

`calculate` now rejects duplicate CSV headers. Its original JSON arguments, JSON file reader,
`--contract` files and JSON artifact verification reject duplicate fields and numeric literals
that lose precision on decode. A previously accepted ambiguous file may
now fail re-verification. Correct the file at its source and re-pin its
hash where needed. See [file validation](ACCEPTANCE.md).
The runtime enables correctly rounded JSON float decoding. Native Ollama
frames, including object-valued tool arguments, must also pass the duplicate
and precision checks. This applies to the bytes received from the server.
With `--slm`, successful `write_file` and `edit_file` receipts can include
a `warning` for a `.json` file that fails the same checks. The write is
complete. The warning never changes its bytes or marks the call as failed.

`--retrieve <file>` is an explicit, per-question input for `ask` and `run`.
It adds source excerpts to the saved prompt and a `retrieval` object to the
JSON report, or a `retrieval` event to NDJSON output. Consumers using this
option should handle the event before model events. Earlier sessions need
no conversion. Omit the option when resuming an interrupted turn.
See [file selection, privacy and limits](../usage.md#retrieve-evidence-from-one-file).

`calculate` accepts optional [`filter` and `unique_by`](ACCEPTANCE.md#selecting-rows)
fields; only calls using row selection add `selection` to the result.
Formula arguments can quote a column name, e.g. `sum('net amount')`.
Quoted names are literal keys and never evaluated as expressions.
Wide CSV files or unusually long headers can now return `calculate_limit`:
the expanded table is bounded to 262,144 data cells and 4 MiB of copied column names.
Older catalogs can reopen with these optional arguments available on the
host. `--slm` keeps the two-argument calculator view. Add `--slm-rows`
to advertise the row arguments and keep that flag when reopening those
sessions. A saved `ask` session keeps the catalog it started with.
The CLI accepts edits to an unbound tool argument's `description`
when its schema is otherwise identical. Tools with `x-mue-capability-id`
still require the saved property definitions and source binding.
In `--slm` mode, child reports can omit accounting fields and a shared
read-only workspace path. Use `agent_result` for the complete saved result.

## File write permissions

[`--write-path`](../usage.md#limit-writes-to-named-files) is opt-in. A
fresh session can restrict the three native file mutation tools to a
specific set of files. Existing grants keep their original scope. Start a
new session to add, remove or change the restriction. A read-only session
keeps its saved tool set even when reopened with additional tools installed.

To continue a restricted task, supply the original workspace, tools and
paths. Order is immaterial. Each restricted tool schema carries its
`path.enum` and an `x-mue-capability-id` derived from the canonical
workspace and path set. Supervised runs also save this binding in the
optional runtime metadata field `write_scope` so it survives a turn
with no visible tools. Older hosts can reject these checkpoints. Engine
and database versions remain 3, Flow and C ABIs remain 1.

## Pinned input tables

Version-1 contracts can specify [`rows`](ACCEPTANCE.md#checking-a-table)
on a source artifact with a pinned SHA-256. Successful selections add counts
to `verification.artifact_hashes.<id>.selection`. Older hosts reject this
optional field in a contract. Existing contracts keep their serialized form
and hash. Rust `ArtifactRequirement` literals need `rows: None` for the
previous behavior. The runtime exports `RowSelection` and `RowFormat`.
`TaskContract::verify` and `verify_reply` now reject invalid contracts supplied
directly by Rust hosts as well as those loaded through `from_json`.

## Required workflows

`flow_cancel` now rejects a required program with `flow_required`. Set
`required: false` when installing work that an agent should be allowed to
stop. A new model-installed reporter cannot take over an existing required
report (`flow_report`). When an unfinished run resumes with a previously
disabled or cancelled required program, that state prevents success and
blocks native Git publication. Inspect the saved effects before starting
over; the host does not repeat completed work or revise historical results.
Flow syntax stays at version 1 and no stored field changes.

## Optional final answer checks

Version-1 acceptance contracts can now specify
[`reply_pattern`](ACCEPTANCE.md#checking-the-final-answer), with or without
artifacts. With this field, `task_check` can return `pending` before the
model answers. Only a completed run with a verified final receipt establishes
acceptance. Older hosts reject this field; reopen such runs on a current host.
Contracts omitting the field retain their serialized form and hash. Rust
callers using `TaskContract` struct literals should set `reply_pattern: None`
to keep the previous checks. CLI validation runs before creating a new
run database or Git worktree.
