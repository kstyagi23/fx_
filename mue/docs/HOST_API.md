# Native host API v1

The C API exposes the same state machine used by the Rust CLI. The host owns
model transport, tool execution, authorization, storage, and its user interface.
The interface is declared in [include/mue.h](../include/mue.h). Legacy `ce_*`
exports remain compatible aliases. The separate supervisor/Flow interface is
documented in [CONTROL_API.md](CONTROL_API.md).

## Lifetime and results

`mue_create(data, len)` accepts UTF-8 JSON and returns an opaque handle.
The handle may contain a configuration error; inspect `mue_status` and
`mue_output`, and free it even when creation failed.

`mue_apply(handle, data, len)` applies one JSON operation. Its status is:

| Status | Meaning |
| --- | --- |
| 0 | The operation succeeded |
| 1 | Input or state error; inspect the response |
| 2 | Null handle |
| 3 | Internal panic contained at the ABI boundary |

Status 0 describes the API operation, not necessarily a successful agent task.
A terminal task result has its own `stop_reason`.

`mue_output(handle)` returns borrowed bytes and a length. Decode or copy them
before the next `mue_apply` or `mue_free`. They are not NUL-terminated and must
not be freed by the caller. Serialize access to each handle.

Responses use one of these envelopes:

```json
{"ok":true,"value":null}
```

```json
{"ok":false,"error":{"code":"pending_result","message":"the previous action needs a result"}}
```

Call `mue_free` once when finished. After a status-3 error, discard the handle
and restore from the last host-owned checkpoint.

## Create an engine

```json
{
  "config": {
    "model": "your-model",
    "model_options": {
      "api": "chat_completions",
      "context_window": 131072
    },
    "instructions": "Complete the user's task using the available tools.",
    "limits": {"max_steps": 32, "max_output_tokens": 4096}
  },
  "tools": [{
    "name": "lookup",
    "description": "Look up an application-owned record.",
    "input_schema": {
      "type": "object",
      "properties": {"key": {"type": "string"}},
      "required": ["key"],
      "additionalProperties": false
    },
    "idempotent": true,
    "writes": false
  }]
}
```

The model name is required. Supply the model's actual token capacity through
`model_options.context_window`. Legacy hosts omitting `model_options` use Chat
Completions, no explicit reasoning, and a 32768-token compatibility default.
Instructions default to an empty string. Omitted
limits use `mue_core::Limits::default()`. Tool names must be unique, at most
64 ASCII letters, digits, underscores, or hyphens.

Tool contracts describe capabilities supplied by the host. Validate arguments
and dispatch through the host's installed capability registry. `idempotent`
means an interrupted call may be repeated safely. The v1 core dispatches
sequentially.

## Drive a turn

1. Submit accepted user input:

   ```json
   {"op":"prompt","text":"Look up record example."}
   ```

2. Request the next action:

   ```json
   {"op":"next"}
   ```

   The response value has `type: "model"`, `"tool"`, or `"done"`.

3. Copy the action, then take and durably save a checkpoint before performing
   its effect:

   ```json
   {"op":"snapshot"}
   ```

4. For a model action, map its provider-independent `request` to the chosen
   provider's wire protocol. It contains `model`, `model_options`, `purpose`,
   `instructions`, `messages`, `tools`, `max_output_tokens`, `omitted_messages`,
   and `estimated_input_tokens`. Provider credentials stay in the host.
   `purpose` is `turn` or `compaction`; compaction requests use the same
   `model_result` operation and must not be rendered as the task's answer.
   Supply a complete response:

   ```json
   {
     "op": "model_result",
     "completion": {
       "text": "",
       "tool_calls": [{
         "id": "call-1",
         "name": "lookup",
         "arguments": "{\"key\":\"example\"}"
       }],
       "finish_reason": "tool_calls",
       "usage": {"input_tokens": 100, "output_tokens": 20}
     }
   }
   ```

   `finish_reason` is `stop`, `tool_calls`, `length`, `refused`, or `other`.
   `reasoning`, `tool_calls`, and `usage` are optional. Tool arguments are JSON
   encoded as a string. Incomplete streamed output is not a completion.

   For Chat-compatible reasoning text, also return `reasoning_field` as
   `reasoning_content` or `reasoning`, preserving the field the API used.
   For Responses, return the original ordered output array as `response_items`,
   including opaque encrypted reasoning and assistant `phase`. Extracted
   `tool_calls` must match its function-call identities and arguments.
   Map `model_options` as documented in [MODELS.md](MODELS.md).

5. For a tool action, invoke the registered implementation and return the
   matching identity:

   ```json
   {"op":"tool_result","id":"call-1","output":{"content":"The record's contents.","is_error":false}}
   ```

6. Save the updated checkpoint and request the next action. A final model
   response normally has text and `finish_reason: "stop"`. The subsequent
   `next` returns a `done` action with the task's result.

Calling `next` twice without supplying the pending result returns
`pending_result`, so a host can detect accidental duplicate dispatch.

## Restore and recover

Save the `snapshot` response value without changing its fields. Restore it:

```json
{"op":"restore","snapshot":{"...":"the complete saved snapshot value"}}
```

The object above is a placeholder for the actual snapshot. Hosts should check
that their registered tool implementations still match the saved contracts.
The CLI performs that check when opening a session. Version-1/2 snapshots migrate
to version 3 in memory; the next save writes the new format. See
[COMPACTION.md](COMPACTION.md) for migration and checkpoint semantics.

For an interrupted active turn, apply:

```json
{"op":"recover"}
```

Then drive `next` as usual. Recorded tool results remain in the conversation.
Pending idempotent calls retain their identity when replayed. An ambiguous
non-idempotent call becomes a notice asking the model to inspect its effects.
An interrupted compaction is re-requested without reexecuting recorded tools.

If the provider explicitly rejects the pending request's context length, apply
`{"op":"context_overflow"}`, save a snapshot, and drive `next` again. This
recovery is bounded and only valid while a model request is pending.

## Cancel

Stop and clean up host-owned transport and tool work, then apply:

```json
{"op":"cancel"}
```

The core settles outstanding call identities and ends the turn as `cancelled`.
It does not undo effects already performed by the host.

## Bounds

The ABI accepts at most 16 MiB of JSON per operation. The engine also checks
the configured prompt, output, tool-call, context, history, and step limits.
Snapshot format version 3 and C ABI version 1 are separate version numbers;
`mue_abi_version()` returns the latter.

The additive recovery/continuation operations and persisted deadline contract
are documented in [RECOVERY.md](RECOVERY.md). The pure host still controls time,
transport, tool execution, and persistence.
