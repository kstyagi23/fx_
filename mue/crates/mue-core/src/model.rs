use crate::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

/// Wire protocols, not provider brands. No model-name capability guessing.
#[derive(Debug, Default, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Api {
    #[default]
    #[serde(alias = "chat-completions")]
    ChatCompletions,
    Responses,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReasoningEffort {
    None,
    Minimal,
    Low,
    Medium,
    High,
    Xhigh,
    Max,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReasoningSummary {
    Auto,
    Concise,
    Detailed,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReasoningMode {
    Standard,
    Pro,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReasoningContext {
    Auto,
    CurrentTurn,
    AllTurns,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Thinking {
    Enabled,
    Disabled,
}

#[derive(Debug, Default, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct ReasoningConfig {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub effort: Option<ReasoningEffort>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary: Option<ReasoningSummary>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub mode: Option<ReasoningMode>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub context: Option<ReasoningContext>,
    /// Opt-in Chat Completions extension used by thinking-capable compatible APIs.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub thinking: Option<Thinking>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct ModelOptions {
    pub api: Api,
    pub context_window: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reasoning: Option<ReasoningConfig>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub parameters: BTreeMap<String, Value>,
}

impl Default for ModelOptions {
    fn default() -> Self {
        // Compatibility default for existing C hosts and version-1 snapshots.
        // The CLI requires the user to supply the model's actual window.
        Self {
            api: Api::ChatCompletions,
            context_window: 32_768,
            reasoning: None,
            parameters: BTreeMap::new(),
        }
    }
}

impl ModelOptions {
    pub fn validate(&self, max_output_tokens: u32) -> Result<()> {
        if self.parameters.len() > 64
            || serde_json::to_vec(&self.parameters).map_or(true, |v| v.len() > 16384)
        {
            return Err(Error::new(
                "model_parameters",
                "custom parameters exceed their size bound",
            ));
        }
        for key in self.parameters.keys() {
            let lower = key.to_ascii_lowercase();
            if key.is_empty()
                || key.len() > 128
                || !key.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
                || [
                    "model",
                    "messages",
                    "input",
                    "instructions",
                    "tools",
                    "tool_choice",
                    "stream",
                    "stream_options",
                    "store",
                    "include",
                    "truncation",
                    "max_tokens",
                    "max_completion_tokens",
                    "max_output_tokens",
                    "reasoning",
                    "reasoning_effort",
                    "thinking",
                    "api_key",
                    "authorization",
                    "headers",
                    "previous_response_id",
                    "n",
                ]
                .contains(&lower.as_str())
                || lower.contains("secret")
                || lower.contains("password")
                || lower.ends_with("_api_key")
            {
                return Err(Error::new(
                    "model_parameters",
                    format!("reserved or invalid custom parameter: {key}"),
                ));
            }
        }
        if self.context_window < 1024
            || self.context_window > 16_777_216
            || max_output_tokens == 0
            || u64::from(max_output_tokens) + self.safety_tokens() >= u64::from(self.context_window)
        {
            return Err(Error::new(
                "invalid_context_window",
                "context window must be 1024..16777216 tokens and leave room beyond the output and safety reserves",
            ));
        }
        if let Some(reasoning) = &self.reasoning {
            let invalid = match self.api {
                Api::ChatCompletions => {
                    reasoning.summary.is_some()
                        || reasoning.mode.is_some()
                        || reasoning.context.is_some()
                }
                Api::Responses => reasoning.thinking.is_some(),
            };
            if invalid {
                return Err(Error::new(
                    "invalid_reasoning",
                    "summary, mode and context require Responses; thinking requires Chat Completions",
                ));
            }
            if reasoning.thinking == Some(Thinking::Disabled)
                && reasoning
                    .effort
                    .is_some_and(|effort| effort != ReasoningEffort::None)
            {
                return Err(Error::new(
                    "invalid_reasoning",
                    "disabled thinking cannot request a positive reasoning effort",
                ));
            }
        }
        Ok(())
    }

    pub fn safety_tokens(&self) -> u64 {
        (u64::from(self.context_window) / 100).max(128)
    }

    pub fn input_tokens(&self, max_output_tokens: u32) -> u64 {
        u64::from(self.context_window)
            .saturating_sub(u64::from(max_output_tokens))
            .saturating_sub(self.safety_tokens())
    }
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ChatReasoningField {
    ReasoningContent,
    Reasoning,
}

impl ChatReasoningField {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::ReasoningContent => "reasoning_content",
            Self::Reasoning => "reasoning",
        }
    }
}

#[derive(Debug, Default, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RequestPurpose {
    #[default]
    Turn,
    Compaction,
}
