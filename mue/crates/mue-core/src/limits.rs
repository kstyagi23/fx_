use crate::{Error, Result};
use serde::{Deserialize, Serialize};

pub const MAX_SNAPSHOT_BYTES: usize = 16 * 1024 * 1024;
pub const MAX_INSTRUCTIONS_BYTES: usize = 64 * 1024;
pub const MAX_TOOL_SCHEMA_BYTES: usize = 16 * 1024;
pub const MAX_TOOLS: usize = 128;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Limits {
    pub max_steps: u32,
    pub max_output_tokens: u32,
    pub max_prompt_bytes: usize,
    pub max_output_bytes: usize,
    pub max_tool_result_bytes: usize,
    pub max_context_bytes: usize,
    pub max_history_bytes: usize,
    pub max_messages: usize,
    pub max_tool_calls: usize,
    pub max_recovery_attempts: u32,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            max_steps: 32,
            max_output_tokens: 4096,
            max_prompt_bytes: 64 * 1024,
            max_output_bytes: 256 * 1024,
            max_tool_result_bytes: 64 * 1024,
            max_context_bytes: 256 * 1024,
            max_history_bytes: 8 * 1024 * 1024,
            max_messages: 4096,
            max_tool_calls: 16,
            max_recovery_attempts: 3,
        }
    }
}

impl Limits {
    pub fn validate(&self) -> Result<()> {
        if self.max_steps == 0
            || self.max_steps > 10_000
            || self.max_output_tokens == 0
            || self.max_tool_calls == 0
            || self.max_tool_calls > 128
            || self.max_messages == 0
            || self.max_messages > 65_536
            || self.max_recovery_attempts == 0
            || self.max_recovery_attempts > 100
        {
            return Err(Error::new(
                "invalid_limits",
                "invalid step or collection limit",
            ));
        }
        let byte_limits = [
            self.max_prompt_bytes,
            self.max_output_bytes,
            self.max_tool_result_bytes,
            self.max_context_bytes,
            self.max_history_bytes,
        ];
        if byte_limits
            .iter()
            .any(|&limit| limit == 0 || limit > MAX_SNAPSHOT_BYTES / 2)
            || self.max_context_bytes > self.max_history_bytes
        {
            return Err(Error::new("invalid_limits", "invalid byte limit"));
        }
        Ok(())
    }
}
