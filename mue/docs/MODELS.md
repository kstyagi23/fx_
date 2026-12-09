# Model configuration and reasoning

μe supports exactly two HTTP model protocols: OpenAI-compatible
**Chat Completions** (`/chat/completions`) and **Responses** (`/responses`).
It supports streamed SSE and complete JSON replies, text, and function tools.
Model names are opaque identifiers; μe does not guess capabilities from them.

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

Replace `131072` with the model's documented **total token capacity**, including
input, reasoning and output. The CLI requires this value. `--max-output-tokens`
(default 4096) reserves room for generated reasoning and visible output together;
it must leave space for input and a safety margin. It is not a separate allowance
for final-answer tokens.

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
nonempty alias in each row wins:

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

## Reasoning parameters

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

See [COMPACTION.md](COMPACTION.md). Both protocols use the same native compactor,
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
