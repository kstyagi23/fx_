# Context compaction and snapshot migration

The shared core compacts context inside a long tool-using turn and across
user turns. It cuts history at complete exchanges, creates a checkpoint
and preserves the original evidence.

## Budget and trigger

The usable token budget is:

```text
context_window - max_output_tokens - max(128, context_window / 100)
```

The output reserve includes internal reasoning. μe also enforces the
independent `--context-bytes` memory/request budget (normally 256 KiB).
For new CLI sessions using the native Ollama API the default is the larger
of 256 KiB and three bytes per configured token, capped at 1 MiB. An explicit
byte limit still takes precedence. See [input limits](../usage.md#context-window-and-output).
For a new CLI session, `max_output_tokens` defaults to a quarter of the window
up to 4,096 tokens, or 2,048 with `--slm`. For example, a 4,096-token window
reserves 1,024 for generation and 128 for safety, leaving 2,944 for input.

Token counts are **estimates**, not a model-specific tokenizer. The initial
estimate is approximately one token per three UTF-8 bytes plus message/tool
overhead. Reported input usage can raise the estimate conservatively. The
smaller token-derived or byte budget controls compaction. Instructions and
tool definitions consume that budget too.

Automatic compaction normally starts above 80% of usable input. In new
native Ollama `--slm` sessions of at least 16,384 tokens the default is
95% so a follow-up question can reuse a long document. Larger histories may
still need a summary, which can omit critical facts. Keep the source
available to `search_files` or explicitly [retrieve relevant lines](../usage.md#retrieve-evidence-from-one-file)
for each new question.
`--compact-percent 50..95` changes this threshold; `--no-compact` disables it.
The target after compaction is approximately half the usable input, subject to
whole-exchange boundaries and batch sizes.

With `--slm`, when the automatic trigger is crossed, μe first tries to fit
the existing conversation by folding long runs of identical tool output lines.
If that alone gets the request back under the trigger, it keeps the original
roles, call identities and result order. This changes only the outbound view.
It consumes no checkpoint or extra model call. `--no-compact` disables it;
forced recovery from a provider context rejection still requires a checkpoint.

In `--slm` mode the checkpoint target percentage applies to the space left after the
instructions, schemas, prompt and checkpoint overhead. The result is capped
at the trigger. This leaves room to keep recent results verbatim when the
fixed inputs alone would reach the ordinary target. A short word target
guides summary generation. The hard byte bound and progress checks still
apply. When the checkpoint covers work from the active turn, the model sees
the original prompt followed by the checkpoint and a reminder to use completed
results. On later turns the checkpoint precedes the new prompt.

If the server explicitly rejects context length, μe reduces the effective
budget and compacts before retrying. The configured retry count bounds these
recoveries per turn (five normally, one with `--slm`, zero with `--retries 0`).
Native Ollama requests set `truncate: false` and `shift: false`. Arbitrary
HTTP 400 errors, including unsupported reasoning parameters, do not trigger
this behavior.

## Transaction and retained evidence

1. Complete all outstanding calls and record their results.
2. Choose a prefix boundary that cannot split calls from their results.
3. For automatic `--slm` compaction the core can retain the selected visible
   transcript and previous checkpoint directly. Together they must fit the
   configured checkpoint maximum, save at least half of the replaced bytes
   and leave the next request at or below the trigger. This is useful when
   most of the space went to reasoning. The core charges one compaction and
   continues without an extra model call. A clipped transcript, forced
   compaction or pending retry cannot take this path.
4. Otherwise save a pending compaction and send a bounded transcript of visible
   messages, calls and results, plus the previous checkpoint, to the configured
   model. It receives no tools.
5. Accept only a complete, nonempty, bounded text summary that reduces context.
6. Atomically save the new checkpoint and continue the original task.

Records have stable `M1`, `M2`, … references into the original message history.
In small-model transcripts `M2.1` identifies the first call in message 2 and
links it to its result. Long runs of adjacent byte-identical lines in tool
output can be represented by the first line and a count of additional
copies in both the request and summary views. The saved history keeps
the original lines and wire IDs.
The latest accepted user prompt is kept verbatim even when earlier work in the
same turn is summarized. Recent complete exchanges remain intact when they fit.
Large backlogs use bounded batches. Oversized summary inputs use marked,
UTF-8-safe head/tail excerpts; the full source record remains saved.

The checkpoint preserves goals, constraints, evidence, effects already
performed, outstanding work, and next steps. It is historical user-role data,
not new system instructions. Reasoning text and encrypted reasoning items are
not used as summary material. Retained Responses exchanges preserve their
ordered wire items, although the provider may discard opaque reasoning when
compaction changes its preceding prefix.

**Original messages are not deleted or rewritten.** The checkpoint changes the
request view; the full bounded history remains in memory and in the saved
snapshot. The default history cap is still 8 MiB / 4096 messages and snapshots
are capped at 16 MiB. Compaction extends the model's working context; it is not
an unlimited on-disk archive. A session that reaches its separate history cap
must start a new session. Ephemeral sessions have no durable storage.

Failures, cancellation and interruptions leave the previous checkpoint and
original history intact. Recovery may repeat the summary model request but
does not rerun recorded tools. Empty, refused, cut-off, oversized or non-shrinking
summaries report an error; they never replace history with a partial summary.
Instructions, schemas or a single accepted prompt that cannot fit by themselves
produce `context_limit` rather than being silently discarded.

The default is at most 16 compaction actions per turn, subject to the
transport retry policy and whole-turn deadline. Normal model steps have a
separate allowance (32, or 12 with `--slm`, before soft extensions).
Summaries use the configured model and reasoning settings. Generation
normally has an additional ceiling based on the summary's byte limit.
In `--slm` mode a summary may use the turn output allowance up to 2,048
tokens, including reasoning. Each accepted checkpoint must still fit the
visible text budget. Its reported usage contributes to the turn totals.

## Hosts and events

Model-written compaction uses the existing `Action::Model` with
`request.purpose: "compaction"`; normal work uses `"turn"`. Supply results with
the existing `accept_model` / C `model_result` operation. Hosts must persist the
pending action before dispatch exactly as for an ordinary request.

The session runtime emits `compaction_start` and `compaction_end`. Local
checkpoints emit both together before the next turn request. Summary deltas are
not shown as the user's answer. `RunResult.compactions` counts committed
checkpoints for that turn; `model_steps` counts normal agent requests.
`request_metadata` includes summary requests, and total token usage includes
accepted summaries. `context_window.omitted_messages` counts messages represented by the
checkpoint, not silently dropped messages.

Custom transport hosts call `Engine::context_overflow()` (C operation
`{"op":"context_overflow"}`) only for an explicit provider context-length
rejection, then persist and drive `next` again.

## Saved format

Version 2 adds:

- Credential-free `config.model_options`: API, context capacity and reasoning.
- `config.compaction` and compaction/retry counters.
- A `checkpoint` with summary, sequence and exclusive `through` message offset.
- Pending `phase.state: "compact"` transactions.
- Assistant `reasoning_field` and ordered `response_items`.
- Token-estimate calibration and inclusive output reservations.

Version-1/2 snapshots are migrated in memory on load. Their history, tool IDs,
pending effects and results remain intact; the next atomic save writes version
3. Version 3 adds persistent retry deadlines/counters and step-extension policy.
Missing legacy settings use Chat Completions, no explicit reasoning, and a
32768-token compatibility window. The CLI requires the actual configured
window and applies it on reopen. Unknown future versions remain rejected
without overwriting the file.

The saved model, API, `slm` selection, reasoning settings and tool contracts must match when
reopening. The context window can be corrected without changing those
contracts. Other engine limits and compaction policy remain session settings;
CLI limit/policy flags select them when creating a new session. Supervised
resumes accept explicit budget/recovery updates as described in
[RECOVERY.md](RECOVERY.md).

The C function signatures, ownership rules and ABI version remain **1**.
The model action and completion JSON have additive fields; hosts using the
runtime adapter gain transport support directly. Hosts implementing transport
must map the selected protocol and retain the new reasoning fields.
