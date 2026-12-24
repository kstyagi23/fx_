# Model configuration and reasoning

μe supports OpenAI-compatible **Chat Completions** (`/chat/completions`),
**Responses** (`/responses`) and native **Ollama** (`/api/chat`).
The first two stream SSE; Ollama streams newline-delimited JSON. All three
support complete JSON replies, text and function tools. Model names are
opaque identifiers. Choose the protocol and small-model settings explicitly.

## Native Ollama

With Ollama running and a tool-capable model already installed:

```sh
mue ask --ollama lfm3:latest --slm --ephemeral --tools calculate "Use calculate for (15.6 - 3.2) * 7."
mue ask --ollama lfm3:latest --slm --context-window 4096 --ephemeral --tools read_file "Read README.md and summarize the introduction."
```

`--ollama <model>` uses `http://127.0.0.1:11434/api/chat`. It accepts a
loopback `--base-url` (server root, `/api`, or `/api/chat`), bypasses proxies
and redirects, and skips provider environment variables and dotenv discovery.
It sends no bearer credential. Omit `--config`, `--env-file`, `--api`,
`--model` and `--api-key` with this shortcut. It requests 16,384 tokens unless
`--context-window` overrides that value. The server must have enough memory
and support that allocation. Inspect the actual runner with `ollama ps`.

For a configured endpoint use `--api ollama` or `MUE_API=ollama`, set the
model and context window, or use this profile with `--config`:

```json
{
  "api": "ollama",
  "base_url": "http://127.0.0.1:11434",
  "model": "lfm3:latest",
  "context_window": 16384,
  "parameters": {"seed": 42}
}
```

This form uses normal configuration precedence. With an explicit native
protocol, the default base is the local server and `OPENAI_BASE_URL` is
ignored. Native requests only use explicitly configured `MUE_API_KEY` /
`CE_API_KEY`, `--api-key` or profile credentials. Use HTTPS for remote
servers. Ollama's `/v1` endpoint uses `chat_completions` and requires a
separately configured server window.

On `/api/chat`, μe sends `options.num_ctx` and `options.num_predict` for
the context and output limits on each request, plus `truncate: false` and
`shift: false`. This lets the engine handle explicit context errors and
preserve complete tool exchanges. These options were exercised on Ollama
0.40.25; check support on other server versions.

Native Ollama passes tool arguments as JSON objects. μe rejects response
frames containing duplicate keys or numbers that change decimal value on
decoding, before any tool can use the ambiguous data. This check starts
at the server's JSON response; use strings for high-precision numbers.

Some models, including LFM3, emit XML for tool calls. If Ollama reports
`malformed XML` over HTTP 500 or during a stream, μe discards that response
and retains the earlier completed calls. The diagnostic omits the server's
raw text. Check the tool schema, try a smaller tool selection or enable
thinking. Retrying a fixed seed can reproduce the same malformed call.

**Thinking.** Native `--thinking enabled|disabled` maps to a boolean `think`.
Alternatively, `--reasoning none` sends `false` and positive efforts send the
named level. Use a level only if the model advertises it in `/api/show`.
Combining an effort and a thinking toggle is rejected. The ordinary native
default leaves thinking to the model. `--slm` defaults to `think: false` on
Ollama only. An explicit selection takes precedence on turns and compactions.

**Parameters.** Native `--model-param` accepts `temperature`, `top_k`, `top_p`,
`min_p`, `seed`, `repeat_last_n`, `repeat_penalty`, `presence_penalty`,
`frequency_penalty`, `stop` (an array of nonempty strings) and `format` (the
JSON string `"json"` or a schema object). `format` is top-level; the other
values go into `options`. The harness validates names, ranges and JSON types.
Allocation, transport and output ceilings have dedicated settings. Leave
sampling parameters unset to use the model's configured values.

For machine-consumed JSON, pass a schema as `parameters.format` in a profile,
describe the fields in your request, and validate the result in the caller.
Use `--tools none` when the task only requires producing JSON. A schema
constrains structure; a request for particular whitespace is still a separate
requirement. μe returns the model's text unchanged.

For example, this Python caller passes the schema as a single CLI argument
on Windows, macOS or Linux, with `mue` on `PATH`:

```python
import json
import subprocess

schema = {
    "type": "object",
    "properties": {"region": {"type": "string"}, "count": {"type": "integer"}},
    "required": ["region", "count"],
    "additionalProperties": False,
}
reply = subprocess.run([
    "mue", "ask", "--ollama", "lfm3:latest", "--slm", "--ephemeral",
    "--tools", "none", "--model-param", "format=" + json.dumps(schema),
    "Return JSON containing the region and count from this warehouse note: "
    "North has 28 crates. Use keys region and count.",
], capture_output=True, check=True, timeout=85)
record = json.loads(reply.stdout)
if (type(record) is not dict or set(record) != {"region", "count"}
        or type(record["region"]) is not str or type(record["count"]) is not int):
    raise ValueError("unexpected warehouse record")
print(record["region"], record["count"])
```

This checks field names and types. Validate the extracted values against
your source before relying on them. For tasks that produce files, see
[host verification](ACCEPTANCE.md#user-pinned-acceptance-contracts).

See [the small-model preset](../usage.md#local-ollama-and-small-models) for
the independent `--slm` tool, instruction and budget changes.

References checked December 22, 2026: [Ollama chat](https://docs.ollama.com/api/chat),
[streaming tool calls](https://docs.ollama.com/capabilities/tool-calling),
[structured outputs](https://docs.ollama.com/capabilities/structured-outputs),
[context length](https://docs.ollama.com/context-length),
[OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility),
the [0.40.25 request types](https://github.com/ollama/ollama/blob/v0.40.25/api/types.go),
[Liquid AI's agent guide](https://docs.liquid.ai/examples/agent-harnesses)
and the [LFM3 model card](https://huggingface.co/LiquidAI/LFM3-1.7B).

## Supply a model

```dotenv
LLM_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=your-key
LLM_MODEL_ID=your-model
MUE_API=chat_completions
MUE_CONTEXT_WINDOW=131072
# Optional, only if this model supports this value:
MUE_REASONING=medium
```

Replace `131072` with the deployment's **served total token capacity**, including
input, reasoning and output. The CLI requires this value outside the `--ollama`
shortcut. New CLI sessions reserve one quarter of the window, capped at 4096
tokens (2048 with `--slm`). For example a 4096-token window reserves 1024.
`--max-output-tokens` overrides this amount for reasoning and visible output
together. An explicit value must leave space for input and a safety margin.

```sh
mue ask --env-file settings.env "Inspect this project and run its tests."
mue ask --api responses --context-window 131072 --reasoning low "Explain this code."
```

`--api-key` accepts a key directly. `--model-id` is an alias for `--model`.
`--base-url` accepts a base path or a full endpoint URL. A full URL infers the API;
an explicit conflicting `--api` is rejected. Base paths default to Chat
Completions. Authentication uses an HTTP Bearer key; keys remain in the runtime
and are excluded from engine configuration, snapshots and diagnostics.

## JSON profile

Pass `--config model.json`:

```json
{
  "base_url": "https://api.openai.com/v1",
  "api": "responses",
  "model_id": "your-model",
  "context_window": 131072,
  "reasoning": {
    "effort": "low",
    "summary": "auto"
  }
}
```

The optional `api_key` field is accepted; a key from the environment overrides
it. Unknown profile fields are rejected. Optional `temperature` is omitted by
default. `output_limit_field` is a Chat-only compatibility option.

Precedence is **CLI → environment / `.env` → JSON profile → defaults**.
The process environment overrides the same variable in `.env`. The first
nonempty alias in each row wins, subject to the Ollama exceptions above:

| Setting | Environment variables | CLI |
| --- | --- | --- |
| Base URL | `MUE_BASE_URL`, `LLM_BASE_URL`, `OPENAI_BASE_URL` | `--base-url` |
| API key | `MUE_API_KEY`, `LLM_API_KEY`, `OPENAI_API_KEY`, `AZURE_OPENAI_API_KEY` | `--api-key` |
| Model | `MUE_MODEL`, `MUE_MODEL_ID`, `LLM_MODEL_ID`, `LLM_MODEL`, `OPENAI_MODEL` | `--model` / `--model-id` |
| Protocol | `MUE_API`, `LLM_API` | `--api` |
| Context capacity | `MUE_CONTEXT_WINDOW`, `LLM_CONTEXT_WINDOW` | `--context-window` |
| Reasoning effort | `MUE_REASONING`, `LLM_REASONING` | `--reasoning` |
| Reasoning summary | `MUE_REASONING_SUMMARY` | `--reasoning-summary` |
| Reasoning mode | `MUE_REASONING_MODE` | `--reasoning-mode` |
| Reasoning context | `MUE_REASONING_CONTEXT` | `--reasoning-context` |
| Thinking extension | `MUE_THINKING` | `--thinking` |
| Chat output-limit key | `MUE_OUTPUT_LIMIT_FIELD` | `--output-limit-field` |
| Temperature | `MUE_TEMPERATURE` | profile / environment |

`MUE_API` is a protocol selector; `MUE_API_KEY` is the credential.
Corresponding legacy `CE_*` aliases are also accepted, below `MUE_*`.

## OpenAI-compatible reasoning parameters

| Setting | Chat Completions request | Responses request |
| --- | --- | --- |
| Effort | `reasoning_effort` | `reasoning.effort` |
| Visible summary | — | `reasoning.summary` |
| Standard/pro execution | — | `reasoning.mode` |
| Prior-turn reasoning scope | — | `reasoning.context` |
| Compatible thinking toggle | `thinking.type` | — |
| Output + reasoning budget | `max_completion_tokens` | `max_output_tokens` |

- Effort values: `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`.
- Summary values: `auto`, `concise`, `detailed`.
- Mode values: `standard`, `pro`.
- Context values: `auto`, `current_turn`, `all_turns`.
- Thinking extension values: `enabled`, `disabled`.

All are opt-in. **Supported values depend on the selected model and server.**
Omitting reasoning sends no reasoning parameters. `--reasoning default` clears
profile reasoning; `--reasoning none` sends the literal effort `none`, which
some reasoning models reject. μe does not silently change requested settings
or retry unsupported parameters as a different configuration.

For a Chat-compatible server that documents a thinking toggle and the legacy
output key, for example:

```sh
mue ask --thinking enabled --reasoning high --output-limit-field max_tokens \
  "Find and explain the failing test."
```

The thinking toggle is a Chat Completions extension, not an OpenAI-native
parameter. Only enable it on a compatible server that documents it. Temperature
support is also model-dependent; it is safest to leave it unspecified when the
model requires its own defaults.

## Reasoning state and tool calls

**Chat Completions:** streamed `reasoning_content` and `reasoning` text is
collected separately from the answer. The returned field name and its complete
contents are retained and replayed on assistant messages, including tool-call
messages and earlier turns. No reasoning field is invented for a provider that
returns none.

**Ollama:** μe accumulates `message.thinking` separately, preserves assistant
content, and replays the current history with object-valued function arguments.
Tool results include both `tool_name` and `tool_call_id`. Missing call IDs
are assigned once and saved with the exchange. Calls are accepted only after
`done: true` with `done_reason: "stop"`. `length`, a disconnect, invalid
arguments or an unrecognized finish reason cannot authorize an unfinished
call. Input, output and cache usage come from `prompt_eval_count`, `eval_count`
and `prompt_eval_cached_count` when available.

**Responses:** μe uses `store: false`, requests
`include: ["reasoning.encrypted_content"]` for compatibility, and replays the
ordered output items. This preserves encrypted reasoning, item IDs, assistant
`phase`, function `call_id`, and the following function outputs across requests
and process restarts. It does not depend on a server-side response ID chain.
Encrypted reasoning is opaque; μe neither decrypts nor renders it.

OpenAI does not return raw internal reasoning. Requested reasoning summaries
are provider-visible summaries, not the full reasoning tokens. Compatible Chat
servers may expose their own reasoning text. `reasoning_delta` events carry
only text returned by the API; ordinary terminal output and `RunResult.text`
contain the answer, not reasoning. Usage records input, output, reasoning and
cached input tokens separately, without double-counting reasoning in output.

Only terminal Responses objects authorize function execution. Disconnected
streams retry within the request budget. Incomplete/max-output replies cannot
dispatch or replay their unfinished calls.

## Context compaction

See [COMPACTION.md](COMPACTION.md). All three protocols use the same native compactor,
the same configured model and reasoning settings, and the same effect/recovery
rules. Responses uses `truncation: "disabled"` so the server cannot silently
discard conversation items on μe's behalf.

## References checked December 9, 2026

- [OpenAI reasoning models](https://developers.openai.com/api/docs/guides/reasoning):
  effort, mode, reasoning context, inclusive output budgets, summaries and
  encrypted reasoning replay.
- [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create):
  `reasoning_effort`, `max_completion_tokens`, message and tool wire formats.
- [OpenAI Responses](https://platform.openai.com/docs/api-reference/responses/create):
  input/output items, reasoning parameters, streaming and usage.
- [OpenAI unchanged prefixes](https://developers.openai.com/api/docs/guides/keep-prefix-unchanged):
  prefix changes can cause the provider to discard earlier opaque reasoning.
- [DeepSeek thinking mode](https://api-docs.deepseek.com/guides/thinking_mode):
  the Chat-compatible `thinking` extension and complete `reasoning_content`
  replay for tool use.

Parameter support remains the server/model's contract, not a universal capability
implied by an OpenAI-compatible URL.

## Custom provider parameters (0.3)

Use a `parameters` JSON object in the model profile, `MUE_MODEL_PARAMETERS`
(JSON), or repeat `--model-param key=JSON`:

```text
mue ask --model-param top_p=0.9 --model-param seed=42 "Complete the task."
```

CLI parameter entries override environment entries, which override profile
entries. Values retain their JSON types and are forwarded to the selected API.
Transport, message/tool wiring, output ceilings, authentication, and reasoning
protocol fields are reserved; use their dedicated options. Parameter maps are
bounded to 64 keys/16 KiB and are saved in credential-free engine configuration.
Choose parameter names/values supported by the actual endpoint.

Structured-answer format and stop parameters are omitted for plain-text
compaction requests. Retry/run policy configuration is documented in
[RECOVERY.md](RECOVERY.md).
