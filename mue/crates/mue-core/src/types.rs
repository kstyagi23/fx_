use crate::{
    Api, ChatReasoningField, CompactionConfig, Limits, ModelOptions, RecoveryPolicy, RequestPurpose,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EngineConfig {
    pub model: String,
    #[serde(default)]
    pub model_options: ModelOptions,
    #[serde(default)]
    pub instructions: String,
    #[serde(default)]
    pub limits: Limits,
    #[serde(default)]
    pub compaction: CompactionConfig,
    #[serde(default)]
    pub recovery: RecoveryPolicy,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    User,
    Assistant,
    Tool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Message {
    pub role: Role,
    pub content: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub reasoning: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reasoning_field: Option<ChatReasoningField>,
    /// Ordered replayable Responses output, including opaque encrypted reasoning.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub response_items: Vec<Value>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tool_calls: Vec<ToolCall>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tool_call_id: Option<String>,
    #[serde(default)]
    pub internal: bool,
}

impl Message {
    pub fn text(role: Role, content: impl Into<String>) -> Self {
        Self {
            role,
            content: content.into(),
            reasoning: String::new(),
            reasoning_field: None,
            response_items: Vec::new(),
            tool_calls: Vec::new(),
            tool_call_id: None,
            internal: false,
        }
    }

    pub fn byte_len(&self) -> usize {
        self.content.len()
            + self.reasoning.len()
            + self
                .response_items
                .iter()
                .map(|item| item.to_string().len())
                .sum::<usize>()
            + self.tool_call_id.as_ref().map_or(0, String::len)
            + self
                .tool_calls
                .iter()
                .map(ToolCall::byte_len)
                .sum::<usize>()
            + 64
    }

    pub fn context_bytes(&self, api: Api) -> usize {
        if api == Api::Responses && !self.response_items.is_empty() {
            self.response_items
                .iter()
                .map(|item| item.to_string().len())
                .sum::<usize>()
                + 64
        } else {
            self.byte_len()
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ToolCall {
    pub id: String,
    pub name: String,
    pub arguments: String,
}

impl ToolCall {
    pub fn byte_len(&self) -> usize {
        self.id.len() + self.name.len() + self.arguments.len() + 32
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ToolDefinition {
    pub name: String,
    pub description: String,
    pub input_schema: Value,
    pub idempotent: bool,
    #[serde(default = "default_writes")]
    pub writes: bool,
}

fn default_writes() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ToolOutput {
    pub content: String,
    #[serde(default)]
    pub is_error: bool,
}

impl ToolOutput {
    pub fn success(content: impl Into<String>) -> Self {
        Self {
            content: content.into(),
            is_error: false,
        }
    }

    pub fn failure(content: impl Into<String>) -> Self {
        Self {
            content: content.into(),
            is_error: true,
        }
    }
}

#[derive(Debug, Default, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Usage {
    pub input_tokens: Option<u64>,
    pub output_tokens: Option<u64>,
    pub reasoning_tokens: Option<u64>,
    pub cache_read_tokens: Option<u64>,
}

impl Usage {
    pub fn add(&mut self, other: &Self) {
        fn sum(left: &mut Option<u64>, right: Option<u64>) {
            if let Some(value) = right {
                *left = Some(left.unwrap_or_default().saturating_add(value));
            }
        }
        sum(&mut self.input_tokens, other.input_tokens);
        sum(&mut self.output_tokens, other.output_tokens);
        sum(&mut self.reasoning_tokens, other.reasoning_tokens);
        sum(&mut self.cache_read_tokens, other.cache_read_tokens);
    }
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum FinishReason {
    Stop,
    ToolCalls,
    Length,
    Refused,
    Other,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Completion {
    pub text: String,
    #[serde(default)]
    pub reasoning: String,
    #[serde(default)]
    pub reasoning_field: Option<ChatReasoningField>,
    #[serde(default)]
    pub response_items: Vec<Value>,
    #[serde(default)]
    pub tool_calls: Vec<ToolCall>,
    pub finish_reason: FinishReason,
    #[serde(default)]
    pub usage: Usage,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModelRequest {
    pub model: String,
    #[serde(default)]
    pub model_options: ModelOptions,
    #[serde(default)]
    pub purpose: RequestPurpose,
    pub instructions: String,
    pub messages: Vec<Message>,
    pub tools: Vec<ToolDefinition>,
    pub max_output_tokens: u32,
    pub omitted_messages: usize,
    #[serde(default)]
    pub estimated_input_tokens: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum StopReason {
    EndTurn,
    MaxSteps,
    MaxOutputTokens,
    Refused,
    Cancelled,
    Error,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RunResult {
    pub stop_reason: StopReason,
    pub text: String,
    pub usage: Usage,
    pub model_steps: u32,
    pub tool_calls: u32,
    #[serde(default)]
    pub compactions: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Action {
    Model { request: ModelRequest },
    Tool { call: ToolCall },
    Done { result: RunResult },
}

#[derive(Debug, Clone, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Event {
    TurnStart {
        resumed: bool,
    },
    ModelStart {
        step: u32,
    },
    RequestMetadata {
        request_bytes: usize,
        message_count: usize,
        system_bytes: usize,
        tool_names: Vec<String>,
        max_output_tokens: u32,
    },
    TextDelta {
        delta: String,
    },
    ReasoningDelta {
        delta: String,
    },
    TextReset {
        attempt: u32,
    },
    ModelRetry {
        attempt: u32,
        delay_ms: u64,
    },
    ToolStart {
        id: String,
        name: String,
    },
    ToolEnd {
        id: String,
        name: String,
        is_error: bool,
    },
    ContextWindow {
        omitted_messages: usize,
    },
    CompactionStart {
        from_message: usize,
        through_message: usize,
    },
    CompactionEnd {
        through_message: usize,
        summary_bytes: usize,
    },
    Notice {
        message: String,
    },
    TurnEnd {
        result: RunResult,
    },
}
