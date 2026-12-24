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
    /// Native /api/chat, including per-request context allocation and NDJSON.
    Ollama,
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
    /// Chat Completions thinking extension or native Ollama boolean.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub thinking: Option<Thinking>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct ModelOptions {
    pub api: Api,
    pub context_window: u32,
    /// Opt in explicitly. Model identifiers are never used to select a policy.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub slm: bool,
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
            slm: false,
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
            if self.api == Api::Ollama && !valid_ollama_option(key, &self.parameters[key]) {
                return Err(Error::new(
                    "model_parameters",
                    format!("unsupported or invalid Ollama parameter: {key}"),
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
                Api::Ollama => {
                    reasoning.summary.is_some()
                        || reasoning.mode.is_some()
                        || reasoning.context.is_some()
                        || (reasoning.thinking.is_some() && reasoning.effort.is_some())
                }
            };
            if invalid {
                return Err(Error::new(
                    "invalid_reasoning",
                    "summary, mode and context require Responses; use either thinking or effort for Ollama",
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

// Only sampling settings are forwarded into native `options`. In particular a
// parameter map cannot override the runner's allocation or generation ceiling.
fn valid_ollama_option(key: &str, value: &Value) -> bool {
    match key {
        "seed" => value.as_i64().is_some_and(|n| i32::try_from(n).is_ok()),
        "temperature" => value.as_f64().is_some_and(|v| (0.0..=2.0).contains(&v)),
        "top_k" => value.as_u64().is_some_and(|n| n <= 1_000_000),
        "top_p" | "min_p" => value.as_f64().is_some_and(|v| (0.0..=1.0).contains(&v)),
        "repeat_last_n" => value
            .as_i64()
            .is_some_and(|n| (-1..=16_777_216).contains(&n)),
        "repeat_penalty" => value.as_f64().is_some_and(|v| (0.0..=10.0).contains(&v)),
        "presence_penalty" | "frequency_penalty" => {
            value.as_f64().is_some_and(|v| (-2.0..=2.0).contains(&v))
        }
        "stop" => value.as_array().is_some_and(|stops| {
            stops.len() <= 64
                && stops
                    .iter()
                    .all(|s| s.as_str().is_some_and(|s| !s.is_empty()))
        }),
        "format" => value == "json" || value.is_object(),
        _ => false,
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

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn native_parameters_cannot_override_transport_or_allocate_a_runner() {
        let mut options = ModelOptions {
            api: Api::Ollama,
            ..ModelOptions::default()
        };
        for (key, value) in [
            ("seed", json!(42)),
            ("top_k", json!(50)),
            ("repeat_last_n", json!(-1)),
            ("top_p", json!(0.9)),
            ("stop", json!(["done"])),
            ("format", json!("json")),
        ] {
            options.parameters.insert(key.into(), value);
        }
        options.validate(1024).unwrap();
        for (key, value) in [
            ("num_ctx", json!(1024)),
            ("num_predict", json!(-1)),
            ("num_gpu", json!(0)),
            ("truncate", json!(true)),
            ("shift", json!(true)),
            ("think", json!(true)),
            ("options", json!({})),
            ("keep_alive", json!("10h")),
            ("seed", json!("42")),
            ("temperature", json!(-1.0)),
            ("top_p", json!(1.1)),
            ("stop", json!("done")),
            ("format", json!("xml")),
        ] {
            options.parameters = BTreeMap::from([(key.into(), value)]);
            assert_eq!(
                options.validate(1024).unwrap_err().code,
                "model_parameters",
                "{key}"
            );
        }
    }
}
