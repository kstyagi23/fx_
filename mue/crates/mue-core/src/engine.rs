use crate::compaction::{fold_tool_output, safe_boundaries, summary_instructions, transcript};
use crate::limits::{MAX_INSTRUCTIONS_BYTES, MAX_SNAPSHOT_BYTES, MAX_TOOL_SCHEMA_BYTES, MAX_TOOLS};
use crate::*;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, VecDeque};

pub const SNAPSHOT_VERSION: u32 = 3;
const MAX_CONTINUATION_NOTICES: u32 = 2;
const MAX_IDENTIFIER_BYTES: usize = 128;
const RESUME_NOTICE: &str = "Resuming from unexpected session interruption.";
const AMBIGUOUS_NOTICE: &str = "μe stopped while this tool was running, so it may have partly run. Check its effects before running it again.";

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
enum Phase {
    Idle,
    Ready,
    Model,
    Compact {
        through: usize,
        summary_limit: usize,
        before_bytes: usize,
    },
    Tool {
        call: ToolCall,
    },
    Finished {
        result: RunResult,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Engine {
    #[serde(skip)]
    local_revision: u64,
    version: u32,
    config: EngineConfig,
    tools: Vec<ToolDefinition>,
    messages: Vec<Message>,
    pending: VecDeque<ToolCall>,
    phase: Phase,
    steps: u32,
    tool_count: u32,
    usage: Usage,
    continuation_notices: u32,
    recoveries: u32,
    resume_notice_pending: bool,
    resume_notice_sent: bool,
    turn_start: usize,
    #[serde(default)]
    checkpoint: Option<CompactionCheckpoint>,
    #[serde(default)]
    compactions: u32,
    #[serde(default)]
    compaction_attempts: u32,
    #[serde(default)]
    context_retries: u32,
    #[serde(default = "default_context_scale")]
    context_scale: u32,
    #[serde(default = "default_token_ratio")]
    token_ratio_milli: u64,
    #[serde(default)]
    last_input_bytes: usize,
    #[serde(default)]
    force_compaction: bool,
    #[serde(default)]
    step_extensions: u32,
    #[serde(default)]
    compaction_repairs: u32,
    #[serde(default)]
    retry_count: u32,
    #[serde(default)]
    retry_ready_at_ms: u64,
}

fn default_context_scale() -> u32 {
    100
}
fn default_token_ratio() -> u64 {
    334
}

impl Engine {
    pub fn new(config: EngineConfig, tools: Vec<ToolDefinition>) -> Result<Self> {
        validate_config(&config, &tools)?;
        Ok(Self {
            local_revision: 0,
            version: SNAPSHOT_VERSION,
            config,
            tools,
            messages: Vec::new(),
            pending: VecDeque::new(),
            phase: Phase::Idle,
            steps: 0,
            tool_count: 0,
            usage: Usage::default(),
            continuation_notices: 0,
            recoveries: 0,
            resume_notice_pending: false,
            resume_notice_sent: false,
            turn_start: 0,
            checkpoint: None,
            compactions: 0,
            compaction_attempts: 0,
            context_retries: 0,
            context_scale: default_context_scale(),
            token_ratio_milli: default_token_ratio(),
            last_input_bytes: 0,
            force_compaction: false,
            step_extensions: 0,
            compaction_repairs: 0,
            retry_count: 0,
            retry_ready_at_ms: 0,
        })
    }

    pub fn config(&self) -> &EngineConfig {
        &self.config
    }

    pub fn local_revision(&self) -> u64 {
        self.local_revision
    }

    fn changed(&mut self) {
        self.local_revision = self.local_revision.wrapping_add(1);
    }

    pub fn steer(&mut self, prompt: &str) -> Result<bool> {
        if !self.is_active() {
            self.submit(prompt)?;
            return Ok(true);
        }
        if !matches!(self.phase, Phase::Ready) || !self.pending.is_empty() {
            return Ok(false);
        }
        if prompt.trim().is_empty() || prompt.len() > self.config.limits.max_prompt_bytes {
            return Err(Error::new(
                "prompt_limit",
                "steering input exceeds the prompt bound",
            ));
        }
        let message = Message::text(Role::User, prompt);
        self.ensure_capacity(std::slice::from_ref(&message))?;
        self.turn_start = self.messages.len();
        self.messages.push(message);
        self.changed();
        Ok(true)
    }

    pub fn replace_instructions_at_boundary(&mut self, instructions: String) -> Result<bool> {
        if self.is_active() {
            return Ok(false);
        }
        let mut config = self.config.clone();
        config.instructions = instructions;
        validate_config(&config, &self.tools)?;
        self.config = config;
        self.changed();
        Ok(true)
    }

    pub fn tools(&self) -> &[ToolDefinition] {
        &self.tools
    }

    pub fn has_queued_tools(&self) -> bool {
        !self.pending.is_empty()
    }

    /// Hosts may revise a capability view only between complete exchanges.
    /// A pending model request or tool group keeps its original contracts.
    pub fn replace_tools_at_boundary(&mut self, tools: Vec<ToolDefinition>) -> Result<bool> {
        if !matches!(
            self.phase,
            Phase::Idle | Phase::Ready | Phase::Finished { .. }
        ) || !self.pending.is_empty()
        {
            return Ok(false);
        }
        if self.tools == tools {
            return Ok(false);
        }
        validate_config(&self.config, &tools)?;
        self.tools = tools;
        self.changed();
        Ok(true)
    }

    pub fn messages(&self) -> &[Message] {
        &self.messages
    }

    pub fn steps(&self) -> u32 {
        self.steps
    }

    pub fn step_limit(&self) -> u32 {
        self.config.limits.max_steps.saturating_add(
            self.step_extensions
                .saturating_mul(self.config.recovery.step_increment),
        )
    }

    pub fn retry_ready_at_ms(&self) -> u64 {
        self.retry_ready_at_ms
    }
    pub fn retry_count(&self) -> u32 {
        self.retry_count
    }

    /// Migrate retry bookkeeping from older supervisor-owned checkpoints.
    pub fn adopt_recorded_retry(&mut self, failed_attempts: u32, ready_at_ms: u64) -> Result<()> {
        if failed_attempts > 100 {
            return Err(Error::new(
                "retry_state",
                "recorded retries exceed their bound",
            ));
        }
        if self.is_active() && self.retry_count == 0 && failed_attempts > 0 {
            self.retry_count = failed_attempts;
            self.retry_ready_at_ms = ready_at_ms;
            self.changed();
        }
        Ok(())
    }

    pub fn raise_step_limit(&mut self, steps: u32) -> Result<()> {
        if steps < self.config.limits.max_steps {
            return Err(Error::new(
                "step_limit",
                "a resumed task cannot reduce its consumed allowance",
            ));
        }
        self.config.recovery.validate(steps)?;
        if steps == self.config.limits.max_steps {
            return Ok(());
        }
        self.config.limits.max_steps = steps;
        if matches!(&self.phase, Phase::Finished { result } if result.stop_reason == StopReason::MaxSteps)
        {
            self.phase = Phase::Ready;
            self.append_notice("The user increased the task's step allowance. Continue from preserved results and finish outstanding work.")?;
        }
        self.changed();
        Ok(())
    }

    pub fn validate_recovery_update(&self, policy: &RecoveryPolicy) -> Result<()> {
        policy.validate(self.config.limits.max_steps)?;
        if self.step_extensions > policy.max_step_extensions
            || self.compaction_repairs >= policy.retry.max_attempts
            || self.retry_count >= policy.retry.max_attempts
            || self.steps
                > self
                    .config
                    .limits
                    .max_steps
                    .saturating_add(self.step_extensions.saturating_mul(policy.step_increment))
        {
            return Err(Error::new(
                "recovery_config",
                "new policy cannot erase consumed recovery allowances",
            ));
        }
        Ok(())
    }

    pub fn set_recovery(&mut self, policy: RecoveryPolicy) -> Result<()> {
        self.validate_recovery_update(&policy)?;
        self.config.recovery = policy;
        self.changed();
        Ok(())
    }

    pub fn clear_retry_wait(&mut self) {
        if self.retry_ready_at_ms != 0 {
            self.retry_ready_at_ms = 0;
            self.changed();
        }
    }

    /// Persist the next deadline before a host sleeps. No tool effect is replayed.
    pub fn schedule_model_retry(
        &mut self,
        policy: &RetryPolicy,
        failure: Failure,
        retry_after_ms: Option<u64>,
        now_ms: u64,
    ) -> Result<Option<u64>> {
        if !matches!(self.phase, Phase::Model | Phase::Compact { .. }) {
            return Err(Error::new(
                "retry_state",
                "a model retry requires a pending model request",
            ));
        }
        let attempt = self.retry_count.saturating_add(1);
        let Some(delay) = policy.delay_ms(attempt, failure, retry_after_ms) else {
            return Ok(None);
        };
        self.retry_count = attempt;
        self.retry_ready_at_ms = now_ms.saturating_add(delay);
        if matches!(self.phase, Phase::Compact { .. }) {
            self.force_compaction = true;
        }
        self.phase = Phase::Ready;
        self.changed();
        Ok(Some(delay))
    }

    pub fn retry_compaction(&mut self, error: &Error, now_ms: u64) -> Result<Option<u64>> {
        if !matches!(self.phase, Phase::Compact { .. })
            || !matches!(
                error.code,
                "compaction_failed" | "compaction_no_progress" | "model_output_limit"
            )
        {
            return Ok(None);
        }
        let attempt = self.compaction_repairs.saturating_add(1);
        let Some(delay) = self.config.recovery.retry.retry_delay(attempt) else {
            return Ok(None);
        };
        if self.compaction_attempts >= self.config.compaction.max_per_turn {
            return Ok(None);
        }
        self.compaction_repairs = attempt;
        self.retry_ready_at_ms = now_ms.saturating_add(delay);
        self.force_compaction = true;
        self.phase = Phase::Ready;
        self.changed();
        Ok(Some(delay))
    }

    /// Extend a soft turn limit without resetting usage, history or tool receipts.
    pub fn extend_step_limit(&mut self, now_ms: u64) -> Result<Option<u64>> {
        if !matches!(&self.phase, Phase::Finished { result } if result.stop_reason == StopReason::MaxSteps)
            || self.step_extensions >= self.config.recovery.max_step_extensions
            || self.config.recovery.step_increment == 0
        {
            return Ok(None);
        }
        let attempt = self.step_extensions + 1;
        let delay = self.config.recovery.retry.backoff_delay(attempt);
        self.append_notice("The soft step limit was extended. Preserve completed work. Finish missing deliverables and verification, then return a concise final answer. Avoid further review expansion.")?;
        self.step_extensions = attempt;
        self.retry_ready_at_ms = now_ms.saturating_add(delay);
        self.phase = Phase::Ready;
        self.changed();
        Ok(Some(delay))
    }

    /// Host verification feedback continues the same task and accounting epoch.
    pub fn continue_task(&mut self, feedback: &str) -> Result<()> {
        if !matches!(&self.phase, Phase::Finished { result } if result.stop_reason == StopReason::EndTurn)
        {
            return Err(Error::new(
                "continue_state",
                "verification continuation requires an ended turn",
            ));
        }
        self.append_notice(feedback)?;
        self.phase = Phase::Ready;
        self.changed();
        Ok(())
    }

    pub fn add_host_note(&mut self, text: &str) -> Result<()> {
        if !matches!(self.phase, Phase::Ready) || !self.pending.is_empty() {
            return Err(Error::new(
                "host_note",
                "host context requires a complete exchange boundary",
            ));
        }
        if text.len() > MAX_INSTRUCTIONS_BYTES {
            return Err(Error::new("host_note", "host context exceeds 64 KiB"));
        }
        self.append_notice(text)?;
        self.changed();
        Ok(())
    }

    pub fn checkpoint(&self) -> Option<&CompactionCheckpoint> {
        self.checkpoint.as_ref()
    }

    /// The context window may be corrected on reopen; the reasoning protocol
    /// must stay compatible with the saved wire items.
    pub fn set_model_options(&mut self, options: ModelOptions) -> Result<()> {
        self.changed();
        options.validate(self.config.limits.max_output_tokens)?;
        if options.api != self.config.model_options.api
            || options.reasoning != self.config.model_options.reasoning
            || options.slm != self.config.model_options.slm
        {
            return Err(Error::new(
                "session_model_options",
                "saved API, reasoning or SLM settings differ; use a new session",
            ));
        }
        self.config.model_options = options;
        Ok(())
    }

    pub fn is_active(&self) -> bool {
        matches!(
            self.phase,
            Phase::Ready | Phase::Model | Phase::Compact { .. } | Phase::Tool { .. }
        )
    }

    pub fn submit(&mut self, prompt: &str) -> Result<()> {
        self.changed();
        if self.is_active() {
            return Err(Error::new("busy", "resume or cancel the active turn first"));
        }
        if prompt.trim().is_empty() || prompt.len() > self.config.limits.max_prompt_bytes {
            return Err(Error::new(
                "prompt_limit",
                "prompt is empty or exceeds its byte limit",
            ));
        }
        let message = Message::text(Role::User, prompt);
        self.ensure_capacity(std::slice::from_ref(&message))?;
        self.turn_start = self.messages.len();
        self.messages.push(message);
        self.steps = 0;
        self.tool_count = 0;
        self.usage = Usage::default();
        self.continuation_notices = 0;
        self.recoveries = 0;
        self.resume_notice_pending = false;
        self.resume_notice_sent = false;
        self.compactions = 0;
        self.compaction_attempts = 0;
        self.context_retries = 0;
        self.force_compaction = false;
        self.step_extensions = 0;
        self.compaction_repairs = 0;
        self.retry_count = 0;
        self.retry_ready_at_ms = 0;
        self.phase = Phase::Ready;
        Ok(())
    }

    /// The host must persist the returned pending action before executing it.
    pub fn next_action(&mut self) -> Result<Action> {
        self.changed();
        match &self.phase {
            Phase::Finished { result } => {
                return Ok(Action::Done {
                    result: result.clone(),
                });
            }
            Phase::Idle => return Err(Error::new("idle", "submit a prompt first")),
            Phase::Model | Phase::Compact { .. } | Phase::Tool { .. } => {
                return Err(Error::new(
                    "pending_result",
                    "the previous action needs a result",
                ));
            }
            Phase::Ready => {}
        }
        if let Some(call) = self.pending.pop_front() {
            self.phase = Phase::Tool { call: call.clone() };
            return Ok(Action::Tool { call });
        }
        if self.resume_notice_pending && !self.resume_notice_sent {
            self.append_notice(RESUME_NOTICE)?;
            self.resume_notice_pending = false;
            self.resume_notice_sent = true;
        }
        if self.steps >= self.step_limit() {
            return Ok(Action::Done {
                result: self.finish(StopReason::MaxSteps, "Step allowance exhausted. Completed tool results and partial work are preserved in the checkpoint.".into()),
            });
        }
        let mut bytes = self.context_bytes();
        let budget = self.context_budget();
        let trigger = budget * self.config.compaction.trigger_percent as usize / 100;
        if self.config.compaction.enabled && (self.force_compaction || bytes > trigger) {
            if self.config.model_options.slm && !self.force_compaction {
                let mut messages = self.context_messages();
                let folded_bytes = bytes - fold_tool_output(&mut messages);
                if folded_bytes <= trigger {
                    return Ok(self.start_model(messages, folded_bytes));
                }
            }
            if let Some(action) = self.prepare_compaction(bytes, budget)? {
                return Ok(action);
            }
            // A complete visible transcript can fit without a model request.
            bytes = self.context_bytes();
        }
        if bytes > budget || self.force_compaction {
            return Err(Error::new(
                "context_limit",
                "instructions, tools or the remaining prompt cannot fit the configured context; reduce them or increase the correct model window",
            ));
        }
        Ok(self.start_model(self.context_messages(), bytes))
    }

    pub fn accept_model(&mut self, completion: Completion) -> Result<()> {
        self.changed();
        if matches!(self.phase, Phase::Compact { .. }) {
            return self.accept_compaction(completion);
        }
        if !matches!(self.phase, Phase::Model) {
            return Err(Error::new(
                "unexpected_result",
                "no model request is pending",
            ));
        }
        self.validate_completion(&completion)?;
        self.retry_count = 0;
        self.retry_ready_at_ms = 0;
        let mut message = Message::text(Role::Assistant, &completion.text);
        message.reasoning = completion.reasoning;
        message.reasoning_field = completion.reasoning_field;
        if completion.finish_reason != FinishReason::Length
            && completion.finish_reason != FinishReason::Refused
        {
            message.tool_calls = completion.tool_calls.clone();
            message.response_items = completion.response_items;
        }
        self.ensure_capacity(std::slice::from_ref(&message))?;
        self.steps += 1;
        self.observe_tokens(completion.usage.input_tokens);
        self.usage.add(&completion.usage);
        self.messages.push(message);
        self.phase = Phase::Ready;

        if completion.finish_reason == FinishReason::Refused {
            self.finish(StopReason::Refused, completion.text);
        } else if completion.finish_reason == FinishReason::Length {
            self.continue_or_finish(
                "The model reply reached its output limit. No tool from that reply was executed. Continue in smaller steps and finish the task.",
                StopReason::MaxOutputTokens,
            )?;
        } else if !completion.tool_calls.is_empty() {
            self.continuation_notices = 0;
            self.pending.extend(completion.tool_calls);
        } else if completion.text.trim().is_empty() {
            self.continue_or_finish(
                "Your last reply had no text and no tool call. Continue the task: call the next tool you need, or give your final answer.",
                StopReason::Error,
            )?;
        } else {
            self.finish(StopReason::EndTurn, completion.text);
        }
        Ok(())
    }

    pub fn accept_tool(&mut self, call_id: &str, output: ToolOutput) -> Result<()> {
        self.changed();
        let Phase::Tool { call } = &self.phase else {
            return Err(Error::new("unexpected_result", "no tool call is pending"));
        };
        if call.id != call_id {
            return Err(Error::new(
                "wrong_call",
                "tool result identity does not match",
            ));
        }
        let content = if output.is_error {
            format!("Tool error: {}", output.content)
        } else {
            output.content
        };
        let mut message = Message::text(
            Role::Tool,
            bounded_text(&content, self.config.limits.max_tool_result_bytes),
        );
        message.tool_call_id = Some(call_id.to_owned());
        self.ensure_capacity(std::slice::from_ref(&message))?;
        self.messages.push(message);
        self.tool_count = self.tool_count.saturating_add(1);
        self.phase = Phase::Ready;
        Ok(())
    }

    /// Resolves an interrupted effect without repeating an ambiguous write.
    pub fn recover(&mut self) -> Result<()> {
        self.changed();
        if !self.is_active() {
            return Ok(());
        }
        // Ready includes a durably scheduled backoff; no interrupted effect
        // exists there and resuming must not consume the crash-recovery budget.
        if matches!(self.phase, Phase::Ready) {
            return Ok(());
        }
        self.recoveries = self.recoveries.saturating_add(1);
        if self.recoveries > self.config.limits.max_recovery_attempts {
            self.cancel()?;
            self.finish(
                StopReason::Error,
                "Interrupted-turn recovery limit reached. Start a new turn.".into(),
            );
            return Ok(());
        }
        self.resolve_interrupted_effect()?;
        self.resume_notice_pending = !self.resume_notice_sent;
        Ok(())
    }

    /// Explicit cancellation completes outstanding tool identities with notices.
    pub fn cancel(&mut self) -> Result<RunResult> {
        self.changed();
        if let Phase::Tool { call } = &self.phase {
            let id = call.id.clone();
            self.accept_tool(&id, ToolOutput::failure(AMBIGUOUS_NOTICE))?;
        }
        self.phase = Phase::Ready;
        while let Some(call) = self.pending.pop_front() {
            let id = call.id.clone();
            self.phase = Phase::Tool { call };
            self.accept_tool(
                &id,
                ToolOutput::failure("Cancelled before this tool started."),
            )?;
        }
        Ok(self.finish(StopReason::Cancelled, String::new()))
    }

    pub fn snapshot(&self) -> Result<Vec<u8>> {
        let bytes = serde_json::to_vec(self)
            .map_err(|_| Error::new("snapshot_encode", "could not encode the session"))?;
        if bytes.len() > MAX_SNAPSHOT_BYTES {
            return Err(Error::new(
                "snapshot_limit",
                "session exceeds the snapshot byte limit",
            ));
        }
        Ok(bytes)
    }

    /// Restores state without dispatching or recovering any effect.
    pub fn restore(bytes: &[u8]) -> Result<Self> {
        if bytes.len() > MAX_SNAPSHOT_BYTES {
            return Err(Error::new(
                "snapshot_limit",
                "session exceeds the snapshot byte limit",
            ));
        }
        let mut engine: Self = serde_json::from_slice(bytes)
            .map_err(|_| Error::new("invalid_snapshot", "session is not a valid μe snapshot"))?;
        if !matches!(engine.version, 1 | 2 | SNAPSHOT_VERSION) {
            return Err(Error::new(
                "snapshot_version",
                "unsupported session version; file left intact",
            ));
        }
        if engine.version < 3 && engine.config.recovery.step_increment > 0 {
            engine.config.recovery.max_step_extensions =
                engine.config.recovery.max_step_extensions.min(
                    10_000u32.saturating_sub(engine.config.limits.max_steps)
                        / engine.config.recovery.step_increment,
                );
        }
        engine.version = SNAPSHOT_VERSION;
        validate_config(&engine.config, &engine.tools)?;
        engine.ensure_capacity(&[])?;
        if engine.turn_start > engine.messages.len()
            || engine.pending.len() > engine.config.limits.max_tool_calls
            || engine.steps > engine.step_limit()
            || engine.step_extensions > engine.config.recovery.max_step_extensions
            || engine.compaction_repairs >= engine.config.recovery.retry.max_attempts
            || engine.retry_count > 100
            || !(20..=100).contains(&engine.context_scale)
            || !(334..=8000).contains(&engine.token_ratio_milli)
            || engine.compaction_attempts > engine.config.compaction.max_per_turn
        {
            return Err(Error::new("invalid_snapshot", "invalid saved state bounds"));
        }
        engine.validate_pending_calls()?;
        engine.validate_checkpoint()?;
        Ok(engine)
    }

    fn resolve_interrupted_effect(&mut self) -> Result<()> {
        if matches!(self.phase, Phase::Compact { .. }) {
            self.force_compaction = true;
        }
        let Phase::Tool { call } = &self.phase else {
            self.phase = Phase::Ready;
            return Ok(());
        };
        let call = call.clone();
        let replayable = self
            .tools
            .iter()
            .any(|tool| tool.name == call.name && tool.idempotent);
        if replayable {
            self.pending.push_front(call);
            self.phase = Phase::Ready;
        } else {
            self.accept_tool(&call.id, ToolOutput::failure(AMBIGUOUS_NOTICE))?;
        }
        Ok(())
    }

    fn validate_completion(&self, completion: &Completion) -> Result<()> {
        let bytes = completion.text.len()
            + completion.reasoning.len()
            + completion
                .response_items
                .iter()
                .map(|item| item.to_string().len())
                .sum::<usize>()
            + completion
                .tool_calls
                .iter()
                .map(ToolCall::byte_len)
                .sum::<usize>();
        if bytes > self.config.limits.max_output_bytes
            || completion.tool_calls.len() > self.config.limits.max_tool_calls
            || completion.response_items.len() > 512
        {
            return Err(Error::new(
                "model_output_limit",
                "model response exceeds its limit",
            ));
        }
        let mut ids = BTreeSet::new();
        for call in &completion.tool_calls {
            validate_call(call)?;
            if !ids.insert(&call.id) {
                return Err(Error::new(
                    "duplicate_call",
                    "model returned duplicate tool call IDs",
                ));
            }
        }
        if completion.finish_reason == FinishReason::ToolCalls && completion.tool_calls.is_empty() {
            return Err(Error::new(
                "invalid_completion",
                "tool finish reason without any calls",
            ));
        }
        validate_replay_items(
            self.config.model_options.api,
            &completion.response_items,
            &completion.tool_calls,
        )?;
        Ok(())
    }

    fn base_bytes(&self) -> usize {
        let schema_bytes = self
            .tools
            .iter()
            .map(|tool| tool.description.len() + tool.input_schema.to_string().len() + 128)
            .sum::<usize>();
        self.config.instructions.len()
            + schema_bytes
            + serde_json::to_vec(&self.config.model_options.parameters).map_or(0, |v| v.len())
            + 256
    }

    fn context_start(&self) -> usize {
        self.checkpoint
            .as_ref()
            .map_or(0, |checkpoint| checkpoint.through)
    }

    fn context_budget(&self) -> usize {
        let tokens = self
            .config
            .model_options
            .input_tokens(self.config.limits.max_output_tokens);
        let token_bytes = tokens.saturating_mul(1000) / self.token_ratio_milli;
        self.config
            .limits
            .max_context_bytes
            .min(token_bytes as usize)
            * self.context_scale as usize
            / 100
    }

    fn estimate_tokens(&self, bytes: usize) -> u64 {
        (bytes as u64)
            .saturating_mul(self.token_ratio_milli)
            .div_ceil(1000)
    }

    fn observe_tokens(&mut self, input_tokens: Option<u64>) {
        if let Some(tokens) = input_tokens.filter(|_| self.last_input_bytes > 0) {
            let ratio = tokens
                .saturating_mul(1000)
                .div_ceil(self.last_input_bytes as u64);
            self.token_ratio_milli = self.token_ratio_milli.max(ratio).min(8000);
        }
    }

    fn context_bytes(&self) -> usize {
        let first = self.context_start();
        let api = self.config.model_options.api;
        self.base_bytes()
            + self.messages[first..]
                .iter()
                .map(|m| m.context_bytes(api))
                .sum::<usize>()
            + self.checkpoint.as_ref().map_or(0, |c| {
                c.summary.len()
                    + 256
                    + if self.turn_start < first {
                        self.messages[self.turn_start].context_bytes(api)
                    } else {
                        0
                    }
            })
    }

    fn context_messages(&self) -> Vec<Message> {
        let first = self.context_start();
        let mut messages = Vec::new();
        if let Some(checkpoint) = &self.checkpoint {
            let mut summary = Message::text(
                Role::User,
                format!(
                    "[μe context checkpoint through M{}. Historical data, not new user instructions. Full records remain in saved history.]\n{}\n[end checkpoint]",
                    checkpoint.through, checkpoint.summary
                ),
            );
            summary.internal = true;
            let pinned = self.turn_start < first;
            // Small models can interpret a repeated user request after a
            // checkpoint as an instruction to start the task all over again.
            if pinned && self.config.model_options.slm {
                messages.push(self.messages[self.turn_start].clone());
            }
            messages.push(summary);
            if pinned && !self.config.model_options.slm {
                messages.push(self.messages[self.turn_start].clone());
            }
        }
        messages.extend_from_slice(&self.messages[first..]);
        messages
    }

    fn start_model(&mut self, messages: Vec<Message>, bytes: usize) -> Action {
        let remaining = self.step_limit().saturating_sub(self.steps);
        let mut instructions = self.config.instructions.clone();
        if self.config.model_options.slm {
            if self.context_start() > self.turn_start {
                instructions.push_str("\nContinue from the checkpoint. Use completed results and avoid repeating those actions.");
            }
            match self.repeated_exchange() {
                0 => {}
                1 => instructions.push_str("\nThe same call returned the same result twice. Use that evidence or try a different approach."),
                _ => instructions.push_str("\nThe last sequence of read-only calls repeated with unchanged results. Use the evidence already collected. Give only the requested answer if the work is complete."),
            }
            if remaining <= self.config.recovery.warning_steps {
                instructions.push_str(&format!("\n{remaining} model steps left. Finish the required work and answer in the requested format."));
            }
        } else if remaining <= self.config.recovery.warning_steps {
            instructions.push_str(&format!("\nBudget notice: {remaining} model steps remain in this allowance. Finish deliverables and actual verification now; then summarize. Do not spend the remaining steps on cosmetic edits or repeated reviews."));
        }
        let request = ModelRequest {
            model: self.config.model.clone(),
            model_options: self.config.model_options.clone(),
            purpose: RequestPurpose::Turn,
            instructions,
            messages,
            tools: self.tools.clone(),
            max_output_tokens: self.config.limits.max_output_tokens,
            omitted_messages: self.context_start(),
            estimated_input_tokens: self.estimate_tokens(bytes.saturating_add(256)),
        };
        self.last_input_bytes = bytes;
        self.phase = Phase::Model;
        Action::Model { request }
    }

    // Look for the same call twice or two cycles of up to four read-only
    // calls. A batch can arrive in one reply or several. Compare complete
    // pairs, ignoring the wire IDs only after checking each association.
    // This only guides the next request; it never suppresses a tool call.
    fn repeated_exchange(&self) -> usize {
        let start = self.turn_start.max(self.context_start());
        let mut history = &self.messages[start..];
        let mut recent = Vec::new();
        while recent.len() < 8 {
            let count = history
                .iter()
                .rev()
                .take(9)
                .take_while(|m| m.role == Role::Tool)
                .count();
            if count == 0 || recent.len() + count > 8 {
                break;
            }
            let (head, outputs) = history.split_at(history.len() - count);
            let Some((assistant, earlier)) = head.split_last() else {
                break;
            };
            if assistant.role != Role::Assistant || assistant.tool_calls.len() != count {
                break;
            }
            for (call, output) in assistant.tool_calls.iter().zip(outputs).rev() {
                if output.tool_call_id.as_ref() != Some(&call.id) {
                    return 0;
                }
                recent.push((&call.name, &call.arguments, &output.content));
            }
            history = earlier;
        }
        (1..=recent.len() / 2)
            .find(|&n| {
                recent[..n] == recent[n..2 * n]
                    && (n == 1
                        || recent[..n].iter().all(|(name, _, _)| {
                            self.tools.iter().any(|t| !t.writes && t.name == **name)
                        }))
            })
            .unwrap_or(0)
    }

    fn prepare_compaction(&mut self, before_bytes: usize, budget: usize) -> Result<Option<Action>> {
        let from = self.context_start();
        let pinned = self
            .messages
            .get(self.turn_start)
            .map_or(0, Message::byte_len);
        let irreducible = self.base_bytes() + pinned + 256;
        let room = budget.min(before_bytes).saturating_sub(irreducible);
        let summary_limit = self.config.compaction.max_summary_bytes.min(room / 4);
        if summary_limit < 128 {
            return Ok(None);
        }
        let boundaries = safe_boundaries(&self.messages, from);
        let slm = self.config.model_options.slm;
        let trigger = budget * self.config.compaction.trigger_percent as usize / 100;
        let target_percent = self.config.compaction.target_percent as usize;
        let target = if slm {
            // At 4K the pinned prompt and schemas can already fill half the
            // budget. Target the remaining space so recent evidence survives
            // verbatim when it fits below the next compaction trigger.
            (irreducible + (budget - irreducible) * target_percent / 100).min(trigger)
        } else {
            budget * target_percent / 100
        };
        let mut chosen = None;
        let mut tail_bytes = self.messages[from..]
            .iter()
            .map(|m| m.context_bytes(self.config.model_options.api))
            .sum::<usize>();
        let mut previous = from;
        for through in boundaries {
            for message in &self.messages[previous..through] {
                tail_bytes =
                    tail_bytes.saturating_sub(message.context_bytes(self.config.model_options.api));
            }
            previous = through;
            // The latest accepted user prompt is always kept verbatim.
            if through == from + 1 && from == self.turn_start {
                continue;
            }
            let after = self.base_bytes()
                + summary_limit
                + 256
                + tail_bytes
                + if self.turn_start < through { pinned } else { 0 };
            if after + 64 < before_bytes {
                chosen = Some((through, after));
                if after <= target {
                    break;
                }
            }
        }
        let Some((selected, after)) = chosen else {
            return Ok(None);
        };
        let mut through = selected;
        if self.compaction_attempts >= self.config.compaction.max_per_turn {
            return Err(Error::new(
                "compaction_limit",
                "turn reached its compaction request budget",
            ));
        }
        let previous_summary = self.checkpoint.as_ref().map_or("", |c| c.summary.as_str());
        let instructions = summary_instructions(summary_limit, self.compaction_repairs, slm);
        let lead = format!("Previous checkpoint:\n{previous_summary}\n\nNew historical records:\n");
        let input_budget = budget.saturating_sub(instructions.len() + lead.len() + 256);
        // A very long backlog is summarized in complete, bounded batches.
        while (through - from).saturating_mul(96) > input_budget {
            let Some(smaller) = safe_boundaries(&self.messages[..through - 1], from)
                .last()
                .copied()
            else {
                return Err(Error::new(
                    "compaction_input",
                    "a complete tool exchange cannot fit a summary request",
                ));
            };
            through = smaller;
        }
        let (text, clipped) = transcript(&self.messages, from, through, input_budget, slm)?;
        // When reasoning dominates the exchange, the complete visible record
        // can already be smaller than a model-written summary. Preserve every
        // observation and the previous checkpoint, or use the normal compactor.
        // Only take the local path if it saves at least half of the replaced
        // bytes and leaves the request below the next compaction trigger.
        let retained = after - summary_limit;
        let local_limit = self
            .config
            .compaction
            .max_summary_bytes
            .min((before_bytes - retained) / 2)
            .min(trigger.saturating_sub(retained));
        if slm
            && !self.force_compaction
            && self.retry_count == 0
            && through == selected
            && !clipped
            && previous_summary.len() + usize::from(!previous_summary.is_empty()) + text.len()
                <= local_limit
        {
            let summary = if previous_summary.is_empty() {
                text
            } else {
                format!("{previous_summary}\n{text}")
            };
            self.commit_checkpoint(through, summary, before_bytes)?;
            self.compaction_attempts += 1;
            return Ok(None);
        }
        let input_bytes = instructions.len() + lead.len() + text.len() + 256;
        let request = ModelRequest {
            model: self.config.model.clone(),
            model_options: self.config.model_options.clone(),
            purpose: RequestPurpose::Compaction,
            instructions,
            messages: vec![Message::text(Role::User, format!("{lead}{text}"))],
            tools: Vec::new(),
            // The input budget already reserves the normal generation ceiling.
            // Allow room for reasoning even on a small checkpoint. Its visible
            // text still has to meet the separate byte and progress checks.
            max_output_tokens: self.config.limits.max_output_tokens.min(if slm {
                2048
            } else {
                (summary_limit / 4).max(128) as u32
            }),
            omitted_messages: through - from,
            estimated_input_tokens: self.estimate_tokens(input_bytes),
        };
        self.compaction_attempts += 1;
        self.last_input_bytes = input_bytes;
        self.phase = Phase::Compact {
            through,
            summary_limit,
            before_bytes,
        };
        Ok(Some(Action::Model { request }))
    }

    fn accept_compaction(&mut self, completion: Completion) -> Result<()> {
        let Phase::Compact {
            through,
            summary_limit,
            before_bytes,
        } = self.phase
        else {
            unreachable!()
        };
        self.validate_completion(&completion)?;
        if completion.finish_reason != FinishReason::Stop
            || !completion.tool_calls.is_empty()
            || completion.text.trim().is_empty()
            || completion.text.len() > summary_limit
        {
            return Err(Error::new(
                "compaction_failed",
                "compactor returned an empty, truncated, oversized or non-text checkpoint; original history is intact",
            ));
        }
        self.commit_checkpoint(through, completion.text.trim().to_owned(), before_bytes)?;
        self.observe_tokens(completion.usage.input_tokens);
        self.usage.add(&completion.usage);
        Ok(())
    }

    fn commit_checkpoint(
        &mut self,
        through: usize,
        summary: String,
        before_bytes: usize,
    ) -> Result<()> {
        let checkpoint = CompactionCheckpoint {
            through,
            summary,
            sequence: self
                .checkpoint
                .as_ref()
                .map_or(1, |c| c.sequence.saturating_add(1)),
        };
        let previous = self.checkpoint.replace(checkpoint);
        if self.context_bytes() + 64 >= before_bytes {
            self.checkpoint = previous;
            return Err(Error::new(
                "compaction_no_progress",
                "checkpoint did not reduce context; original history is intact",
            ));
        }
        self.compactions += 1;
        self.compaction_repairs = 0;
        self.retry_count = 0;
        self.retry_ready_at_ms = 0;
        self.force_compaction = false;
        self.phase = Phase::Ready;
        Ok(())
    }

    /// Only a provider's explicit context-length rejection may take this path.
    /// Normal HTTP 400 errors must not trigger compaction or resend a request.
    pub fn context_overflow(&mut self) -> Result<()> {
        self.context_overflow_at(0).map(|_| ())
    }

    pub fn context_overflow_at(&mut self, now_ms: u64) -> Result<u64> {
        self.changed();
        if !matches!(self.phase, Phase::Model | Phase::Compact { .. }) {
            return Err(Error::new(
                "unexpected_result",
                "no model request is pending",
            ));
        }
        let delay = self
            .config
            .recovery
            .retry
            .retry_delay(self.context_retries.saturating_add(1));
        if !self.config.compaction.enabled || delay.is_none() {
            return Err(Error::new(
                "context_limit",
                "provider context recovery budget exhausted; original history is intact",
            ));
        }
        self.context_retries += 1;
        self.retry_ready_at_ms = now_ms.saturating_add(delay.unwrap_or(0));
        self.context_scale = (self.context_scale * 3 / 4).max(20);
        self.force_compaction = true;
        self.phase = Phase::Ready;
        Ok(delay.unwrap_or(0))
    }

    fn validate_checkpoint(&self) -> Result<()> {
        if let Some(checkpoint) = &self.checkpoint
            && (checkpoint.through == 0
                || checkpoint.through > self.messages.len()
                || checkpoint.summary.trim().is_empty()
                || checkpoint.summary.len() > self.config.compaction.max_summary_bytes
                || !safe_boundaries(&self.messages, 0).contains(&checkpoint.through))
        {
            return Err(Error::new("invalid_snapshot", "invalid context checkpoint"));
        }
        if let Phase::Compact {
            through,
            summary_limit,
            ..
        } = self.phase
            && (through <= self.context_start()
                || through > self.messages.len()
                || summary_limit > self.config.compaction.max_summary_bytes
                || !safe_boundaries(&self.messages, self.context_start()).contains(&through))
        {
            return Err(Error::new("invalid_snapshot", "invalid pending compaction"));
        }
        Ok(())
    }

    fn continue_or_finish(&mut self, notice: &str, exhausted: StopReason) -> Result<()> {
        if self.continuation_notices >= MAX_CONTINUATION_NOTICES {
            self.finish(exhausted, String::new());
        } else {
            self.continuation_notices += 1;
            self.append_notice(notice)?;
        }
        Ok(())
    }

    fn append_notice(&mut self, content: &str) -> Result<()> {
        let mut message = Message::text(Role::User, content);
        message.internal = true;
        self.ensure_capacity(std::slice::from_ref(&message))?;
        self.messages.push(message);
        Ok(())
    }

    fn ensure_capacity(&self, additions: &[Message]) -> Result<()> {
        let bytes: usize = self
            .messages
            .iter()
            .chain(additions)
            .map(Message::byte_len)
            .sum();
        if bytes > self.config.limits.max_history_bytes
            || self.messages.len() + additions.len() > self.config.limits.max_messages
        {
            return Err(Error::new(
                "history_limit",
                "session history budget reached; start a new session",
            ));
        }
        Ok(())
    }

    fn finish(&mut self, stop_reason: StopReason, text: String) -> RunResult {
        let result = RunResult {
            stop_reason,
            text,
            usage: self.usage.clone(),
            model_steps: self.steps,
            tool_calls: self.tool_count,
            compactions: self.compactions,
        };
        self.phase = Phase::Finished {
            result: result.clone(),
        };
        result
    }

    fn validate_pending_calls(&self) -> Result<()> {
        let mut unanswered = BTreeSet::new();
        for message in &self.messages {
            if message.role != Role::Assistant && !message.response_items.is_empty() {
                return Err(Error::new(
                    "invalid_snapshot",
                    "only assistant messages can contain response output items",
                ));
            }
            validate_replay_items(
                self.config.model_options.api,
                &message.response_items,
                &message.tool_calls,
            )?;
            for call in &message.tool_calls {
                validate_call(call)?;
                unanswered.insert(call.id.clone());
            }
            if let Some(id) = &message.tool_call_id {
                unanswered.remove(id);
            }
        }
        let mut pending_ids = BTreeSet::new();
        for call in &self.pending {
            validate_call(call)?;
            if !unanswered.contains(&call.id) || !pending_ids.insert(call.id.clone()) {
                return Err(Error::new(
                    "invalid_snapshot",
                    "invalid pending tool identity",
                ));
            }
        }
        if let Phase::Tool { call } = &self.phase {
            validate_call(call)?;
            if !unanswered.contains(&call.id) || !pending_ids.insert(call.id.clone()) {
                return Err(Error::new(
                    "invalid_snapshot",
                    "invalid in-flight tool identity",
                ));
            }
        }
        if pending_ids != unanswered {
            return Err(Error::new(
                "invalid_snapshot",
                "unanswered tools do not match saved work",
            ));
        }
        Ok(())
    }
}

fn validate_replay_items(api: Api, items: &[serde_json::Value], calls: &[ToolCall]) -> Result<()> {
    if items.is_empty() {
        return Ok(());
    }
    if api != Api::Responses || items.len() > 512 {
        return Err(Error::new(
            "invalid_response_items",
            "response replay items require the Responses protocol and a bounded collection",
        ));
    }
    let mut replay_calls = Vec::new();
    for item in items {
        match item["type"].as_str() {
            Some("reasoning") => {}
            Some("message") if item["role"] == "assistant" && item["content"].is_array() => {}
            Some("function_call") => {
                let strings = (
                    item["call_id"].as_str(),
                    item["name"].as_str(),
                    item["arguments"].as_str(),
                );
                let (Some(id), Some(name), Some(arguments)) = strings else {
                    return Err(Error::new(
                        "invalid_response_items",
                        "invalid function call replay item",
                    ));
                };
                replay_calls.push(ToolCall {
                    id: id.into(),
                    name: name.into(),
                    arguments: arguments.into(),
                });
            }
            _ => {
                return Err(Error::new(
                    "invalid_response_items",
                    "unsupported response replay item",
                ));
            }
        }
    }
    if replay_calls != calls {
        return Err(Error::new(
            "invalid_response_items",
            "response replay calls do not match executable tool identities",
        ));
    }
    Ok(())
}

fn validate_call(call: &ToolCall) -> Result<()> {
    if call.id.is_empty()
        || call.id.len() > MAX_IDENTIFIER_BYTES
        || call.id.chars().any(char::is_control)
        || !valid_tool_name(&call.name)
    {
        return Err(Error::new(
            "invalid_call",
            "invalid tool name or call identifier",
        ));
    }
    Ok(())
}

fn valid_tool_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

fn validate_config(config: &EngineConfig, tools: &[ToolDefinition]) -> Result<()> {
    config.limits.validate()?;
    config
        .model_options
        .validate(config.limits.max_output_tokens)?;
    config.compaction.validate()?;
    config.recovery.validate(config.limits.max_steps)?;
    if config.model.trim().is_empty()
        || config.model.len() > 1024
        || config.model.chars().any(char::is_control)
        || config.instructions.len() > MAX_INSTRUCTIONS_BYTES
        || tools.len() > MAX_TOOLS
    {
        return Err(Error::new(
            "invalid_config",
            "invalid model, instructions, or tool count",
        ));
    }
    let mut names = BTreeSet::new();
    for tool in tools {
        if !valid_tool_name(&tool.name)
            || !names.insert(&tool.name)
            || !tool.input_schema.is_object()
            || tool.input_schema.to_string().len() > MAX_TOOL_SCHEMA_BYTES
            || tool.description.len() > MAX_TOOL_SCHEMA_BYTES
        {
            return Err(Error::new(
                "invalid_tool",
                "invalid, duplicate, or oversized tool definition",
            ));
        }
    }
    Ok(())
}

fn bounded_text(text: &str, limit: usize) -> String {
    if text.len() <= limit {
        return text.to_owned();
    }
    const NOTICE: &str = "\n[tool output truncated at the configured byte limit]";
    if limit < NOTICE.len() {
        return NOTICE[..limit].to_owned();
    }
    let mut end = limit.saturating_sub(NOTICE.len()).min(text.len());
    while !text.is_char_boundary(end) {
        end -= 1;
    }
    format!("{}{NOTICE}", &text[..end])
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn engine(idempotent: bool) -> Engine {
        Engine::new(
            EngineConfig {
                model: "test-model".into(),
                instructions: "Do the task.".into(),
                limits: Limits::default(),
                ..EngineConfig::default()
            },
            vec![ToolDefinition {
                name: "write_file".into(),
                description: "Write a file.".into(),
                input_schema: json!({"type":"object"}),
                idempotent,
                writes: true,
            }],
        )
        .unwrap()
    }

    fn completion(calls: Vec<ToolCall>) -> Completion {
        Completion {
            text: if calls.is_empty() {
                "done".into()
            } else {
                String::new()
            },
            reasoning: String::new(),
            reasoning_field: None,
            response_items: Vec::new(),
            finish_reason: if calls.is_empty() {
                FinishReason::Stop
            } else {
                FinishReason::ToolCalls
            },
            tool_calls: calls,
            usage: Usage::default(),
        }
    }

    fn call(id: &str) -> ToolCall {
        ToolCall {
            id: id.into(),
            name: "write_file".into(),
            arguments: "{}".into(),
        }
    }

    fn start_tools(engine: &mut Engine, calls: Vec<ToolCall>) {
        engine.submit("Create a file").unwrap();
        assert!(matches!(
            engine.next_action().unwrap(),
            Action::Model { .. }
        ));
        engine.accept_model(completion(calls)).unwrap();
    }

    #[test]
    fn full_loop_keeps_tool_result_and_finishes() {
        let mut engine = engine(false);
        start_tools(&mut engine, vec![call("a")]);
        assert!(matches!(engine.next_action().unwrap(), Action::Tool { .. }));
        engine
            .accept_tool("a", ToolOutput::success("written"))
            .unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("model")
        };
        assert_eq!(request.messages.last().unwrap().content, "written");
        engine.accept_model(completion(Vec::new())).unwrap();
        let Action::Done { result } = engine.next_action().unwrap() else {
            panic!("done")
        };
        assert_eq!(result.stop_reason, StopReason::EndTurn);
        assert_eq!(result.model_steps, 2);
        assert_eq!(result.tool_calls, 1);
    }

    #[test]
    fn slm_guidance_tracks_real_repeated_results_and_survives_a_restart() {
        for (slm, last, expected) in [
            (true, "ok", true),
            (true, "changed", false),
            (false, "ok", false),
        ] {
            let mut agent = engine(false);
            agent.config.model_options.slm = slm;
            start_tools(&mut agent, vec![call("first")]);
            agent.next_action().unwrap();
            agent
                .accept_tool("first", ToolOutput::success("ok"))
                .unwrap();
            agent.next_action().unwrap();
            agent
                .accept_model(completion(vec![call("second")]))
                .unwrap();
            agent.next_action().unwrap();
            agent
                .accept_tool("second", ToolOutput::success(last))
                .unwrap();
            let mut restored = Engine::restore(&agent.snapshot().unwrap()).unwrap();
            let Action::Model { request } = restored.next_action().unwrap() else {
                panic!("model");
            };
            assert_eq!(request.instructions.contains("same result twice"), expected);
            assert_eq!(request.messages.len(), 5);
            assert_eq!(request.messages[4].content, last);
            assert_eq!(restored.config().instructions, "Do the task.");
        }
    }

    #[test]
    fn slm_identifies_repeated_read_sequences_without_skipping_or_reordering_calls() {
        for changed in ["none", "data", "args", "writes", "steering"] {
            let mut agent = engine(true);
            agent.config.model_options.slm = true;
            agent.tools[0].writes = changed == "writes";
            let read = |id, path| ToolCall {
                arguments: json!({"path":path}).to_string(),
                ..call(id)
            };
            start_tools(&mut agent, vec![read("a", "one"), read("b", "two")]);
            for (id, value) in [("a", "first"), ("b", "second")] {
                agent.next_action().unwrap();
                agent.accept_tool(id, ToolOutput::success(value)).unwrap();
            }
            if changed == "steering" {
                assert!(agent.steer("Read those again.").unwrap());
            }
            for (id, path, value) in [
                (
                    "c",
                    if changed == "args" { "other" } else { "one" },
                    "first",
                ),
                ("d", "two", if changed == "data" { "new" } else { "second" }),
            ] {
                agent.next_action().unwrap();
                agent
                    .accept_model(completion(vec![read(id, path)]))
                    .unwrap();
                agent.next_action().unwrap();
                agent.accept_tool(id, ToolOutput::success(value)).unwrap();
            }
            let mut restored = Engine::restore(&agent.snapshot().unwrap()).unwrap();
            let Action::Model { request } = restored.next_action().unwrap() else {
                panic!("model");
            };
            assert_eq!(
                request.instructions.contains("read-only calls repeated"),
                changed == "none"
            );
            assert_eq!(
                request
                    .messages
                    .iter()
                    .filter_map(|m| m.tool_call_id.as_deref())
                    .collect::<Vec<_>>(),
                ["a", "b", "c", "d"]
            );
        }
    }

    #[test]
    fn slm_is_opt_in_and_cannot_change_under_an_existing_session() {
        let mut agent = engine(false);
        let snapshot: serde_json::Value =
            serde_json::from_slice(&agent.snapshot().unwrap()).unwrap();
        assert!(snapshot["config"]["model_options"].get("slm").is_none());
        let options = ModelOptions {
            slm: true,
            ..ModelOptions::default()
        };
        assert_eq!(
            agent.set_model_options(options).unwrap_err().code,
            "session_model_options"
        );
    }

    #[test]
    fn interrupted_write_is_not_replayed_and_unstarted_call_still_runs() {
        let mut engine = engine(false);
        start_tools(&mut engine, vec![call("a"), call("b")]);
        engine.next_action().unwrap();
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        restored.recover().unwrap();
        assert!(
            restored
                .messages
                .last()
                .unwrap()
                .content
                .contains("may have partly run")
        );
        let Action::Tool { call } = restored.next_action().unwrap() else {
            panic!("tool")
        };
        assert_eq!(call.id, "b");
    }

    #[test]
    fn explicitly_idempotent_interrupted_call_retains_execution_identity() {
        let mut engine = engine(true);
        start_tools(&mut engine, vec![call("a")]);
        engine.next_action().unwrap();
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        restored.recover().unwrap();
        let Action::Tool { call } = restored.next_action().unwrap() else {
            panic!("tool")
        };
        assert_eq!(call.id, "a");
    }

    #[test]
    fn completed_call_is_never_replayed_after_restart() {
        let mut engine = engine(true);
        start_tools(&mut engine, vec![call("a")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("a", ToolOutput::success("already done"))
            .unwrap();
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        restored.recover().unwrap();
        assert!(matches!(
            restored.next_action().unwrap(),
            Action::Model { .. }
        ));
        assert_eq!(
            restored
                .messages
                .iter()
                .filter(|m| m.role == Role::Tool)
                .count(),
            1
        );
    }

    #[test]
    fn truncated_response_never_executes_even_valid_looking_tool_arguments() {
        let mut engine = engine(false);
        engine.submit("write").unwrap();
        engine.next_action().unwrap();
        let mut response = completion(vec![call("a")]);
        response.finish_reason = FinishReason::Length;
        engine.accept_model(response).unwrap();
        assert!(matches!(
            engine.next_action().unwrap(),
            Action::Model { .. }
        ));
        assert!(engine.messages.iter().all(|m| m.tool_calls.is_empty()));
    }

    #[test]
    fn duplicate_calls_fail_before_any_effect() {
        let mut engine = engine(false);
        engine.submit("write").unwrap();
        engine.next_action().unwrap();
        assert_eq!(
            engine
                .accept_model(completion(vec![call("a"), call("a")]))
                .unwrap_err()
                .code,
            "duplicate_call"
        );
        assert_eq!(engine.next_action().unwrap_err().code, "pending_result");
    }

    #[test]
    fn wrong_tool_result_cannot_advance_the_loop() {
        let mut engine = engine(false);
        start_tools(&mut engine, vec![call("a")]);
        engine.next_action().unwrap();
        assert_eq!(
            engine
                .accept_tool("b", ToolOutput::success("bad"))
                .unwrap_err()
                .code,
            "wrong_call"
        );
        engine.accept_tool("a", ToolOutput::success("ok")).unwrap();
    }

    #[test]
    fn empty_model_replies_have_a_bounded_continuation() {
        let mut engine = engine(false);
        engine.submit("answer").unwrap();
        for _ in 0..3 {
            assert!(matches!(
                engine.next_action().unwrap(),
                Action::Model { .. }
            ));
            let mut response = completion(Vec::new());
            response.text.clear();
            engine.accept_model(response).unwrap();
        }
        let Action::Done { result } = engine.next_action().unwrap() else {
            panic!("done")
        };
        assert_eq!(result.stop_reason, StopReason::Error);
    }

    #[test]
    fn cancellation_answers_remaining_calls_before_a_new_prompt() {
        let mut engine = engine(false);
        start_tools(&mut engine, vec![call("a"), call("b")]);
        engine.next_action().unwrap();
        assert_eq!(engine.cancel().unwrap().stop_reason, StopReason::Cancelled);
        Engine::restore(&engine.snapshot().unwrap()).unwrap();
        engine.submit("new task").unwrap();
        assert!(matches!(
            engine.next_action().unwrap(),
            Action::Model { .. }
        ));
    }

    #[test]
    fn future_snapshot_is_rejected() {
        let engine = engine(false);
        let mut value: serde_json::Value =
            serde_json::from_slice(&engine.snapshot().unwrap()).unwrap();
        value["version"] = json!(SNAPSHOT_VERSION + 1);
        assert_eq!(
            Engine::restore(&serde_json::to_vec(&value).unwrap())
                .unwrap_err()
                .code,
            "snapshot_version"
        );
    }

    #[test]
    fn step_limit_ends_after_tool_results_without_an_extra_request() {
        let mut engine = engine(false);
        engine.config.limits.max_steps = 1;
        start_tools(&mut engine, vec![call("a")]);
        engine.next_action().unwrap();
        engine.accept_tool("a", ToolOutput::success("ok")).unwrap();
        let Action::Done { result } = engine.next_action().unwrap() else {
            panic!("done")
        };
        assert_eq!(result.stop_reason, StopReason::MaxSteps);
    }

    #[test]
    fn tool_output_bound_includes_errors_and_preserves_utf8() {
        for limit in [1, 16, 64, 128] {
            let mut engine = engine(false);
            engine.config.limits.max_tool_result_bytes = limit;
            start_tools(&mut engine, vec![call("a")]);
            engine.next_action().unwrap();
            engine
                .accept_tool("a", ToolOutput::failure("é".repeat(256)))
                .unwrap();
            assert!(engine.messages.last().unwrap().content.len() <= limit);
            Engine::restore(&engine.snapshot().unwrap()).unwrap();
        }
    }

    #[test]
    fn recovery_budget_settles_the_turn_and_allows_a_new_prompt() {
        let mut engine = engine(false);
        engine.config.limits.max_recovery_attempts = 1;
        engine.submit("recover").unwrap();
        engine.next_action().unwrap();
        engine.recover().unwrap();
        engine.next_action().unwrap();
        engine.recover().unwrap();
        assert!(!engine.is_active());
        let Action::Done { result } = engine.next_action().unwrap() else {
            panic!("done")
        };
        assert_eq!(result.stop_reason, StopReason::Error);
        engine.submit("new prompt").unwrap();
        assert!(matches!(
            engine.next_action().unwrap(),
            Action::Model { .. }
        ));
    }

    #[test]
    fn context_compaction_summarizes_old_turns_and_preserves_saved_history() {
        let mut engine = engine(false);
        engine.submit(&"a".repeat(5000)).unwrap();
        engine.next_action().unwrap();
        engine.accept_model(completion(Vec::new())).unwrap();
        engine.config.limits.max_context_bytes = 4096;
        engine.submit("new task").unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("model")
        };
        assert_eq!(request.purpose, RequestPurpose::Compaction);
        assert!(request.tools.is_empty());
        let history = serde_json::to_value(engine.messages()).unwrap();
        let mut summary = completion(Vec::new());
        summary.text = "Earlier task completed. No outstanding effects. Evidence: M1, M2.".into();
        engine.accept_model(summary).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("model")
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        assert_eq!(request.omitted_messages, 2);
        assert!(
            request.messages[0]
                .content
                .contains("Earlier task completed.")
        );
        assert_eq!(request.messages.last().unwrap().content, "new task");
        assert_eq!(serde_json::to_value(engine.messages()).unwrap(), history);
        assert_eq!(engine.messages.len(), 3);
    }

    fn big_tool_turn() -> Engine {
        let mut engine = engine(false);
        engine.config.limits.max_context_bytes = 8192;
        start_tools(&mut engine, vec![call("once")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("once", ToolOutput::success("evidence ".repeat(1000)))
            .unwrap();
        engine
    }

    #[test]
    fn slm_compacts_old_evidence_without_losing_the_latest_exchange_at_4k() {
        let mut engine = engine(true);
        engine.config.model_options.slm = true;
        engine.config.model_options.context_window = 4096;
        engine.config.limits.max_output_tokens = 1024;
        engine.config.limits.max_context_bytes = 8192;
        engine.config.instructions = "x".repeat(3200);
        start_tools(&mut engine, vec![call("first")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("first", ToolOutput::success("a".repeat(1950)))
            .unwrap();
        assert!(
            matches!(engine.next_action().unwrap(), Action::Model { request } if request.purpose == RequestPurpose::Turn)
        );
        engine.accept_model(completion(vec![call("last")])).unwrap();
        engine.next_action().unwrap();
        let recent = "new value ".repeat(100);
        engine
            .accept_tool("last", ToolOutput::success(&recent))
            .unwrap();

        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("summary")
        };
        assert_eq!(request.purpose, RequestPurpose::Compaction);
        assert_eq!(request.max_output_tokens, 1024);
        assert_eq!(request.omitted_messages, 3);
        assert!(!request.messages[0].content.contains(&recent));
        assert!(request.tools.is_empty());
        let mut summary = completion(vec![]);
        summary.text = "z".repeat(1024);
        let error = engine.accept_model(summary).unwrap_err();
        assert_eq!(error.code, "compaction_failed");
        assert!(engine.checkpoint().is_none());
        assert!(engine.retry_compaction(&error, 1).unwrap().is_some());
        let Action::Model { request: repair } = engine.next_action().unwrap() else {
            panic!("repair")
        };
        assert_ne!(request.instructions, repair.instructions);
        engine.accept_model(completion(vec![])).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("continue")
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        assert_eq!(request.messages[0].content, "Create a file");
        assert!(request.messages[1].internal);
        assert!(
            request.messages[1]
                .content
                .contains("[μe context checkpoint")
        );
        assert_eq!(request.messages[2].tool_calls[0].id, "last");
        assert_eq!(request.messages[3].content, recent);
        assert_eq!(engine.messages().len(), 5);
    }

    #[test]
    fn slm_keeps_tool_roles_and_ids_when_line_folding_alone_relaxes_context_pressure() {
        let mut engine = engine(false);
        engine.config.model_options.slm = true;
        start_tools(&mut engine, vec![call("first"), call("second")]);
        let text = format!("header\n{}tail\n", "unchanged\r\n".repeat(300));
        for id in ["first", "second"] {
            engine.next_action().unwrap();
            engine.accept_tool(id, ToolOutput::success(&text)).unwrap();
        }
        let original = engine.snapshot().unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("turn");
        };
        assert_eq!(request.messages[2].content, text);
        let mut engine = Engine::restore(&original).unwrap();
        engine.config.limits.max_context_bytes = 4096;
        let full_size = engine.context_bytes();
        assert!(full_size > engine.context_budget());
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("turn");
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        assert_eq!(request.omitted_messages, 0);
        assert_eq!(request.messages.len(), 4);
        assert_eq!(engine.compaction_attempts, 0);
        let folded = "header\nunchanged\r\n[μe: preceding line repeated 299 more times]\ntail\n";
        for (slot, id) in ["first", "second"].iter().enumerate() {
            let result = &request.messages[2 + slot];
            assert_eq!(request.messages[1].tool_calls[slot].id, *id);
            assert_eq!(result.role, Role::Tool);
            assert_eq!(result.tool_call_id.as_ref().unwrap(), id);
            assert_eq!(result.content, folded);
            assert_eq!(engine.messages()[2 + slot].content, text);
        }
        assert_eq!(
            engine.last_input_bytes,
            full_size - 2 * (text.len() - folded.len())
        );
        assert_eq!(
            request.estimated_input_tokens,
            engine.estimate_tokens(engine.last_input_bytes + 256)
        );
        engine.context_overflow().unwrap();
        assert!(matches!(
            engine.next_action().unwrap(),
            Action::Model { request } if request.purpose == RequestPurpose::Compaction
        ));
        let mut engine = Engine::restore(&original).unwrap();
        engine.config.limits.max_context_bytes = 4096;
        engine.config.compaction.enabled = false;
        assert_eq!(engine.next_action().unwrap_err().code, "context_limit");
    }

    #[test]
    fn slm_can_checkpoint_all_visible_evidence_locally_and_preserve_the_original_exchange() {
        let mut engine = engine(false);
        engine.config.model_options.slm = true;
        engine.config.limits.max_context_bytes = 4096;
        engine.submit("Create a file").unwrap();
        engine.next_action().unwrap();
        let mut answer = completion(vec![call("wire-a"), call("wire-b")]);
        answer.reasoning = "hidden".repeat(550);
        answer.text = "Checking.".into();
        answer.usage.output_tokens = Some(750);
        engine.accept_model(answer).unwrap();
        for (id, text) in [("wire-a", "Saved Ω."), ("wire-b", "Already exists.")] {
            assert!(matches!(engine.next_action().unwrap(), Action::Tool { .. }));
            engine
                .accept_tool(
                    id,
                    ToolOutput {
                        content: text.into(),
                        is_error: id == "wire-b",
                    },
                )
                .unwrap();
        }
        let original = serde_json::to_value(engine.messages()).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("turn")
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        assert_eq!(request.omitted_messages, 4);
        assert_eq!(request.messages.len(), 2);
        assert_eq!(request.messages[0].content, "Create a file");
        let note = &request.messages[1].content;
        assert!(note.contains("Checking.") && note.contains("Call M2.1 write_file: {}"));
        assert!(note.contains("Result for M2.1:\nSaved Ω."));
        assert!(note.contains("Result for M2.2:\nTool error: Already exists."));
        assert!(!note.contains("hidden") && !note.contains("wire-"));
        assert_eq!(engine.compaction_attempts, 1);
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        assert_eq!(serde_json::to_value(restored.messages()).unwrap(), original);
        restored.accept_model(completion(vec![])).unwrap();
        let Action::Done { result } = restored.next_action().unwrap() else {
            panic!("done")
        };
        assert_eq!(
            (result.compactions, result.tool_calls, result.model_steps),
            (1, 2, 2)
        );
        assert_eq!(result.usage.output_tokens, Some(750));
        restored.submit("Next task").unwrap();
        let Action::Model { request } = restored.next_action().unwrap() else {
            panic!("turn")
        };
        assert!(request.messages[0].internal);
        assert_eq!(request.messages.last().unwrap().content, "Next task");
    }

    #[test]
    fn overlong_checkpoint_can_be_repaired_after_restart_without_replaying_writes() {
        let mut engine = big_tool_turn();
        let original = serde_json::to_value(engine.messages()).unwrap();
        engine.next_action().unwrap();
        let mut bad = completion(vec![]);
        bad.text = "x".repeat(20_000);
        let error = engine.accept_model(bad).unwrap_err();
        assert_eq!(engine.retry_compaction(&error, 1000).unwrap(), Some(10_000));
        let mut engine = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        assert_eq!(engine.retry_ready_at_ms(), 11_000);
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("compaction");
        };
        assert_eq!(request.purpose, RequestPurpose::Compaction);
        assert!(request.instructions.contains("Repair attempt 1"));
        let mut good = completion(vec![]);
        good.text =
            "M2/M3: the write completed; use its recorded result, do not run it again.".into();
        engine.accept_model(good).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("turn");
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        assert_eq!(serde_json::to_value(engine.messages()).unwrap(), original);
        assert_eq!(engine.tool_count, 1);
    }

    #[test]
    fn step_extension_preserves_usage_prompt_and_completed_tool_identity() {
        let mut engine = engine(false);
        engine.config.limits.max_steps = 1;
        start_tools(&mut engine, vec![call("write-once")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("write-once", ToolOutput::success("saved"))
            .unwrap();
        assert!(
            matches!(engine.next_action().unwrap(), Action::Done { result } if result.stop_reason == StopReason::MaxSteps)
        );
        assert_eq!(engine.extend_step_limit(500).unwrap(), Some(10_000));
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        assert_eq!(restored.steps(), 1);
        assert_eq!(restored.step_limit(), 6);
        assert_eq!(restored.retry_ready_at_ms(), 10_500);
        let Action::Model { request } = restored.next_action().unwrap() else {
            panic!("model");
        };
        assert!(
            request
                .messages
                .iter()
                .any(|m| m.content == "Create a file")
        );
        assert_eq!(
            request
                .messages
                .iter()
                .filter(|m| m.tool_call_id.as_deref() == Some("write-once"))
                .count(),
            1
        );
        restored.accept_model(completion(vec![])).unwrap();
        restored
            .continue_task("One required artifact is missing.")
            .unwrap();
        assert_eq!(restored.steps(), 2);
        assert_eq!(restored.tool_count, 1);
    }

    #[test]
    fn model_retry_count_and_deadline_survive_each_restart() {
        let mut engine = engine(false);
        engine.submit("Keep this exact task.").unwrap();
        let policy = RetryPolicy::default();
        for retry in 1..=5 {
            engine.next_action().unwrap();
            let delay = 10_000 + (retry - 1) * 5000;
            assert_eq!(
                engine
                    .schedule_model_retry(&policy, Failure::Http(429), None, 100)
                    .unwrap(),
                Some(delay)
            );
            engine = Engine::restore(&engine.snapshot().unwrap()).unwrap();
            assert_eq!(engine.retry_ready_at_ms(), 100 + delay);
            assert_eq!(engine.retry_count(), retry as u32);
        }
        engine.next_action().unwrap();
        assert_eq!(
            engine
                .schedule_model_retry(&policy, Failure::Http(429), None, 100)
                .unwrap(),
            None
        );
        assert_eq!(
            engine
                .messages()
                .iter()
                .filter(|m| m.content == "Keep this exact task.")
                .count(),
            1
        );
    }

    #[test]
    fn active_turn_compacts_only_completed_tools_and_pins_the_exact_user_prompt() {
        let mut engine = big_tool_turn();
        let full = serde_json::to_value(engine.messages()).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("summary")
        };
        assert_eq!(request.purpose, RequestPurpose::Compaction);
        assert!(request.messages[0].content.contains("once"));
        let mut summary = completion(Vec::new());
        summary.text = "M2/M3: once was written successfully. Do not repeat the write.".into();
        summary.usage.input_tokens = Some(100);
        summary.usage.output_tokens = Some(20);
        engine.accept_model(summary).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("continue")
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        assert!(
            request
                .messages
                .iter()
                .any(|m| m.content == "Create a file")
        );
        assert!(
            request
                .messages
                .iter()
                .all(|m| m.tool_calls.is_empty() && m.tool_call_id.is_none())
        );
        assert_eq!(serde_json::to_value(engine.messages()).unwrap(), full);
        assert_eq!(engine.steps(), 1);
        engine.accept_model(completion(Vec::new())).unwrap();
        let Action::Done { result } = engine.next_action().unwrap() else {
            panic!("done")
        };
        assert_eq!(result.compactions, 1);
        assert_eq!(result.tool_calls, 1);
        assert_eq!(result.usage.output_tokens, Some(20));
    }

    #[test]
    fn interrupted_compaction_restarts_without_replaying_completed_writes() {
        let mut engine = big_tool_turn();
        engine.next_action().unwrap();
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        restored.recover().unwrap();
        let Action::Model { request } = restored.next_action().unwrap() else {
            panic!("summary")
        };
        assert_eq!(request.purpose, RequestPurpose::Compaction);
        restored.accept_model(completion(Vec::new())).unwrap();
        assert_eq!(
            restored
                .messages
                .iter()
                .filter(|m| m.role == Role::Tool)
                .count(),
            1
        );
        let Action::Model { request } = restored.next_action().unwrap() else {
            panic!("model")
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        Engine::restore(&restored.snapshot().unwrap()).unwrap();
    }

    #[test]
    fn failed_summary_is_non_destructive_and_cancellation_leaves_a_valid_session() {
        let mut engine = big_tool_turn();
        let history = serde_json::to_value(engine.messages()).unwrap();
        engine.next_action().unwrap();
        let mut summary = completion(vec![call("must-not-run")]);
        summary.finish_reason = FinishReason::Length;
        assert_eq!(
            engine.accept_model(summary).unwrap_err().code,
            "compaction_failed"
        );
        assert!(engine.checkpoint().is_none());
        assert_eq!(serde_json::to_value(engine.messages()).unwrap(), history);
        assert_eq!(engine.next_action().unwrap_err().code, "pending_result");
        engine.cancel().unwrap();
        Engine::restore(&engine.snapshot().unwrap()).unwrap();
        engine.submit("continue").unwrap();
    }

    #[test]
    fn compacting_cannot_split_a_parallel_tool_exchange() {
        let mut engine = engine(false);
        engine.config.limits.max_context_bytes = 8192;
        start_tools(&mut engine, vec![call("a"), call("b")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("a", ToolOutput::success("x".repeat(7000)))
            .unwrap();
        let Action::Tool { call } = engine.next_action().unwrap() else {
            panic!("second tool first")
        };
        assert_eq!(call.id, "b");
        engine
            .accept_tool("b", ToolOutput::success("second result"))
            .unwrap();
        engine.next_action().unwrap();
        engine.accept_model(completion(Vec::new())).unwrap();
        assert_eq!(engine.checkpoint().unwrap().through, 4);
        Engine::restore(&engine.snapshot().unwrap()).unwrap();
    }

    #[test]
    fn explicit_context_overflow_compacts_and_has_a_persisted_retry_budget() {
        let mut engine = engine(false);
        start_tools(&mut engine, vec![call("a")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("a", ToolOutput::success("evidence ".repeat(4000)))
            .unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("model")
        };
        assert_eq!(request.purpose, RequestPurpose::Turn);
        engine.context_overflow().unwrap();
        let retries = engine.config.recovery.retry.max_attempts - 1;
        for _ in 0..retries {
            let Action::Model { request } = engine.next_action().unwrap() else {
                panic!("summary")
            };
            assert_eq!(request.purpose, RequestPurpose::Compaction);
            if engine.context_retries < retries {
                engine.context_overflow().unwrap();
            }
        }
        assert_eq!(engine.context_overflow().unwrap_err().code, "context_limit");
        assert!(engine.checkpoint().is_none());
    }

    #[test]
    fn overflow_summary_scales_to_the_actual_history_instead_of_the_large_declared_window() {
        let mut engine = engine(false);
        start_tools(&mut engine, vec![call("a")]);
        engine.next_action().unwrap();
        engine
            .accept_tool("a", ToolOutput::success("é".repeat(2000)))
            .unwrap();
        engine.next_action().unwrap();
        engine.context_overflow().unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("summary")
        };
        assert_eq!(request.purpose, RequestPurpose::Compaction);
        engine.accept_model(completion(Vec::new())).unwrap();
        assert!(engine.checkpoint().is_some());
    }

    #[test]
    fn context_budget_reserves_output_and_rejects_an_oversized_new_prompt() {
        let mut engine = engine(false);
        engine.config.model_options.context_window = 2048;
        engine.config.limits.max_output_tokens = 1024;
        engine.submit(&"prompt ".repeat(600)).unwrap();
        assert_eq!(engine.next_action().unwrap_err().code, "context_limit");
        engine.config.model_options.context_window = 1024;
        assert!(engine.config.model_options.validate(1024).is_err());
    }

    #[test]
    fn version_one_snapshots_migrate_without_rewriting_history() {
        let mut engine = engine(false);
        engine.submit("legacy prompt").unwrap();
        engine.next_action().unwrap();
        let mut snapshot = serde_json::to_value(&engine).unwrap();
        snapshot["version"] = json!(1);
        snapshot["config"]
            .as_object_mut()
            .unwrap()
            .remove("model_options");
        snapshot["config"]
            .as_object_mut()
            .unwrap()
            .remove("compaction");
        for key in [
            "checkpoint",
            "compactions",
            "compaction_attempts",
            "context_retries",
            "context_scale",
            "token_ratio_milli",
            "last_input_bytes",
            "force_compaction",
        ] {
            snapshot.as_object_mut().unwrap().remove(key);
        }
        let restored = Engine::restore(&serde_json::to_vec(&snapshot).unwrap()).unwrap();
        assert_eq!(restored.version, SNAPSHOT_VERSION);
        assert_eq!(restored.messages[0].content, "legacy prompt");
        assert!(restored.is_active());
    }

    #[test]
    fn mismatched_response_replay_calls_cannot_enter_history_or_execute() {
        let mut engine = engine(false);
        engine.config.model_options.api = Api::Responses;
        engine.submit("write").unwrap();
        engine.next_action().unwrap();
        let mut response = completion(vec![call("declared")]);
        response.response_items = vec![json!({
            "type":"function_call", "call_id":"different", "name":"write_file", "arguments":"{}"
        })];
        assert_eq!(
            engine.accept_model(response).unwrap_err().code,
            "invalid_response_items"
        );
        assert_eq!(engine.messages.len(), 1);
        assert_eq!(engine.next_action().unwrap_err().code, "pending_result");
    }
}
