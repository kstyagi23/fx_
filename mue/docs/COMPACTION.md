# Context compaction and snapshot migration

The shared core now summarizes context before the model input becomes too
large. This works inside a long tool-using turn as well as across user turns.
The compactor chooses a safe history
window, retain recent work, create a model-written checkpoint, and preserve
the original evidence.

## Budget and trigger

The usable token budget is:

```text
context_window - max_output_tokens - max(128, context_window / 100)
```

The output reserve includes internal reasoning. μe also enforces the
independent `--context-bytes` memory/request budget (default 256 KiB).

Token counts are **estimates**, not a model-specific tokenizer. The initial
estimate is approximately one token per three UTF-8 bytes plus message/tool
overhead. Reported input usage can raise the estimate conservatively. The
smaller token-derived or byte budget controls compaction. Instructions and
tool definitions consume that budget too.

Automatic compaction starts above 80% of usable input by default.
`--compact-percent 50..95` changes this threshold; `--no-compact` disables it.
The target after compaction is approximately half the usable input, subject to
whole-exchange boundaries and batch sizes.

If the server explicitly rejects context length, μe reduces the effective
budget and compacts before retrying. Recovery is limited to three such
rejections per turn. Arbitrary HTTP 400 errors, including unsupported reasoning
parameters, do not trigger this behavior.

## Transaction and retained evidence

1. Complete all outstanding calls and record their results.
2. Choose a prefix boundary that cannot split calls from their results.
3. Save a pending compaction before making the summary request.
4. Send a bounded transcript of visible messages, calls and results, plus the
   previous checkpoint, to the configured model. It receives no tools.
5. Accept only a complete, nonempty, bounded text summary that reduces context.
6. Atomically save the new checkpoint and continue the original task.

Records have stable `M1`, `M2`, … references into the original message history.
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

The default is at most 16 compaction actions per turn, each subject to the normal
bounded transport retry policy, alongside the existing 32 normal model-step
limit and whole-turn deadline. The same configured model,
reasoning settings and output reserve are used for summaries. Summary calls
therefore have real model cost; their usage is included in turn totals.

## Hosts and events

Compaction uses the existing `Action::Model` with
`request.purpose: "compaction"`; normal work uses `"turn"`. Supply results with
the existing `accept_model` / C `model_result` operation. Hosts must persist the
pending action before dispatch exactly as for an ordinary request.

The runtime emits `compaction_start` and `compaction_end`. Summary deltas are
not shown as the user's answer. `RunResult.compactions` counts committed
checkpoints for that turn; `model_steps` counts normal agent requests.
`request_metadata` includes summary requests, and total token usage includes
them. `context_window.omitted_messages` now counts messages represented by the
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

The saved model, API, reasoning settings and tool contracts must match when
reopening. The context window can be corrected without changing those
contracts. Other engine limits and compaction policy remain session settings;
CLI limit/policy flags select them when creating a new session. Supervised
resumes accept explicit budget/recovery updates as described in
[RECOVERY.md](RECOVERY.md).

The C function signatures, ownership rules and ABI version remain **1**.
The model action and completion JSON have additive fields; hosts using the
runtime adapter gain transport support directly. Hosts implementing transport
must map the selected protocol and retain the new reasoning fields.
