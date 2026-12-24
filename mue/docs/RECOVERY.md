# Recovery and bounded completion (0.3)

μe schedules retries on native async timers. The model is inactive during a
wait. Retry counters and absolute deadlines are saved with the checkpoint.

## Defaults and configuration

| Setting | CLI | Default |
| --- | --- | ---: |
| Model retries after the initial attempt | `--retries` | 5 |
| First retry delay | `--retry-delay-ms` | 10000 |
| Added delay per retry | `--retry-increment-ms` | 5000 |
| Local backoff cap | `--retry-max-delay-ms` | 30000 |
| Soft turn-limit extensions | `--limit-retries` | 5 |
| Additional model steps per extension | `--step-increment` | 5 |
| Root/finalizer request reserve | `--reserve-requests` | 8 |
| Root/finalizer token reserve | `--reserve-tokens` | 32768 |
| Per-child model request allowance | `--child-max-requests` | 12 |
| Concurrent children per parent | `--max-children` | 2 |
| Identical recent-effect threshold | `--no-progress-limit` | 3 |
| Provider request deadline | `--request-timeout-seconds` | 120 |
| Provider stream idle deadline | `--idle-timeout-seconds` | 45 |

For new sessions `--slm` selects 12 normal steps, one retry after 500 ms,
zero soft extensions and a two-step warning. The supervised defaults become
one model slot, four agents including root, 32 requests, 262,144 tokens and
four reserved finalization requests. Unlisted bounds are unchanged. Explicit
profile fields, environment settings and flags override the corresponding
defaults; partial `recovery.retry` and `run_limits` objects preserve the
other preset values. `--ollama` skips provider environment files and variables.
With the shortcut and a window above 32,768 tokens the [deadline defaults](../usage.md#budgets-deadlines-and-retries)
allow more time to process the initial prompt. Any explicit deadline still applies.

Default waits are **10, 15, 20, 25, 30 seconds**. The provider's `Retry-After`
minimum takes precedence over a shorter local delay. Integer seconds,
HTTP dates, `retry-after-ms`, and `x-ms-retry-after-ms` are supported. Values
over one day are rejected rather than retried earlier than requested.

Transport failures, malformed transport responses, HTTP 408/429/5xx are
retryable. Authentication failures, refusals, and ordinary HTTP 400 responses
do not become repeated requests. Explicit context-overflow responses compact
before retry. A rejected/overlong checkpoint is retried with a tighter summary
target and a bounded output allowance, preserving the original history.

Turn extensions preserve steps already used, usage, accepted input, and
completed tool results. They have their own count limit; `--limit-retries 0`
disables extensions. `--max-steps 32` with five five-step extensions permits
at most 57 model steps in that task. Transport/compaction requests still
consume the supervised run's global admission budget.

## Budget-aware swarms

The request and token reserves protect root integration and root-created
report-flow finalizers. Effective reserves are bounded by one quarter of the
corresponding run ceiling, so small explicitly bounded runs remain usable.
Children receive remaining-budget/finish guidance before their allowance ends.
A child cannot enlarge the run's authority, depth, or budget.

Ordinary supervised prompts include the workspace and shell. Small-model
prompts favor relative paths and show only relevant controls between complete
tool exchanges. An identical call and result twice in a row, or two repeats
of a sequence of two to four read-only calls with the same arguments and
outputs, trigger a reminder to use the evidence or try another approach.
This looks only at complete calls since the most recent user input or
checkpoint. Batches and individual calls can match. Each call still executes
and retains its own result and identity. The separate
supervised repetition threshold closes further delegation for that agent.
`agent_spawn` accepts an optional stable `task_key`: repeated keys under the same
creator, ownership generation, and mutation revision reuse the existing child.
Different work items and Flow activations retain their own identities.

`agent_wait` gives bounded report excerpts; `agent_result` retains access to
complete recorded results. Failed agents also retain a small visible-evidence
excerpt. Parent continuation preserves the same task's counters and original
accepted prompt.

## Hard ceilings and resume

`--max-requests` and `--max-tokens` remain absolute run-wide ceilings. Waiting
does not refill them. When a root/finalizer cannot be admitted, μe drains
active work and pauses with the unstarted request preserved.

```text
mue resume --run-file task.sqlite --max-requests 128 --max-tokens 1000000
mue resume --run-file task.sqlite --max-steps 64
mue resume --run-file task.sqlite --retries 8 --retry-delay-ms 10000
```

Resume retains saved limits/policies by default. Explicit limit/recovery CLI
flags can update them, without resetting consumed usage or shortening a
committed retry deadline. A reduction cannot erase already consumed or
reserved capacity. A stopped run returns a partial-progress message and
incomplete-agent identities.

Interrupted non-idempotent tool effects are reconciled under the existing
replay contract; retrying a model never automatically repeats a completed write.

## Profiles and environment

Model JSON profiles accept `recovery` and `run_limits`. The retry structure uses
`max_attempts` including the initial request; six attempts means five retries.
See [the example profile](../examples/recovery-profile.json).

Environment equivalents:

```dotenv
MUE_RETRIES=5
MUE_RETRY_DELAY_MS=10000
MUE_RETRY_INCREMENT_MS=5000
MUE_RETRY_MAX_DELAY_MS=30000
MUE_LIMIT_RETRIES=5
MUE_STEP_INCREMENT=5
MUE_FINALIZATION_REQUESTS=8
MUE_FINALIZATION_TOKENS=32768
MUE_CHILD_MAX_REQUESTS=12
MUE_MAX_CHILDREN=2
MUE_NO_PROGRESS_LIMIT=3
MUE_REQUEST_TIMEOUT_SECONDS=120
MUE_IDLE_TIMEOUT_SECONDS=45
```

For child request/concurrent-child/repetition limits, zero disables that
particular restriction; global request/token/agent/depth bounds still apply.

## Embedding

Pure `Engine` methods include `schedule_model_retry`, `retry_compaction`,
`context_overflow_at`, `extend_step_limit`, `raise_step_limit`,
`retry_ready_at_ms`, `set_recovery`, and `continue_task`. Hosts supply the clock
and honor the saved deadline. `recover` reconciles interrupted effects;
resuming an already-ready delayed request consumes no crash-recovery attempt.

The ABI-1 JSON dispatcher adds `retry_model`, `retry_compaction`,
`retry_ready_at`, `extend_steps`, `raise_step_limit`, `set_recovery`, and
`continue_task`. Retry operations accept host `now_ms` and return a delay or
null when the policy admits no retry. `context_overflow` also accepts `now_ms`.
