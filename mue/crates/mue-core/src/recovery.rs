use crate::{Error, Result};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Failure {
    Transport,
    Http(u16),
    InvalidResponse,
    ContextLength,
    Cancelled,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct RetryPolicy {
    pub max_attempts: u32,
    pub initial_delay_ms: u64,
    pub max_delay_ms: u64,
    pub increment_ms: u64,
}

impl Default for RetryPolicy {
    fn default() -> Self {
        Self {
            max_attempts: 6,
            initial_delay_ms: 10_000,
            max_delay_ms: 30_000,
            increment_ms: 5_000,
        }
    }
}

impl RetryPolicy {
    pub fn validate(&self) -> Result<()> {
        if !(1..=101).contains(&self.max_attempts)
            || self.initial_delay_ms > self.max_delay_ms
            || self.max_delay_ms > 86_400_000
            || self.increment_ms > 86_400_000
        {
            return Err(Error::new(
                "retry_config",
                "invalid retry attempts or delay bounds",
            ));
        }
        Ok(())
    }

    /// Number of retries already scheduled is persisted by the engine/host.
    pub fn retry_delay(&self, retry: u32) -> Option<u64> {
        if retry == 0 || retry >= self.max_attempts {
            return None;
        }
        Some(self.backoff_delay(retry))
    }

    pub fn backoff_delay(&self, retry: u32) -> u64 {
        self.initial_delay_ms
            .saturating_add(
                self.increment_ms
                    .saturating_mul(u64::from(retry.saturating_sub(1))),
            )
            .min(self.max_delay_ms)
    }

    /// `attempt` includes the request that just failed. The caller owns time.
    pub fn delay_ms(
        &self,
        attempt: u32,
        failure: Failure,
        retry_after_ms: Option<u64>,
    ) -> Option<u64> {
        if attempt == 0 || attempt >= self.max_attempts {
            return None;
        }
        let retryable = matches!(
            failure,
            Failure::Transport | Failure::InvalidResponse | Failure::Http(408 | 429 | 500..=599)
        );
        if !retryable {
            return None;
        }
        let backoff = self.retry_delay(attempt)?;
        // Retry-After is a minimum, never shortened to our local backoff cap.
        // Refuse absurd waits instead of retrying earlier than the server asks.
        let server = retry_after_ms.unwrap_or(0);
        (server <= 86_400_000).then_some(backoff.max(server))
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct RecoveryPolicy {
    pub retry: RetryPolicy,
    pub step_increment: u32,
    pub max_step_extensions: u32,
    pub warning_steps: u32,
}

impl Default for RecoveryPolicy {
    fn default() -> Self {
        Self {
            retry: RetryPolicy::default(),
            step_increment: 5,
            max_step_extensions: 5,
            warning_steps: 5,
        }
    }
}

impl RecoveryPolicy {
    pub fn for_slm() -> Self {
        Self {
            retry: RetryPolicy {
                max_attempts: 2,
                initial_delay_ms: 500,
                ..RetryPolicy::default()
            },
            max_step_extensions: 0,
            warning_steps: 2,
            ..Self::default()
        }
    }

    pub fn validate(&self, steps: u32) -> Result<()> {
        self.retry.validate()?;
        if self.max_step_extensions > 100
            || self.step_increment > 1000
            || self.warning_steps > 1000
            || steps.saturating_add(self.step_increment.saturating_mul(self.max_step_extensions))
                > 10_000
        {
            return Err(Error::new(
                "recovery_config",
                "invalid step recovery bounds",
            ));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_retries_are_bounded_and_never_retry_auth_or_cancel() {
        let policy = RetryPolicy::default();
        assert_eq!(policy.delay_ms(1, Failure::Http(503), None), Some(10000));
        assert_eq!(policy.delay_ms(2, Failure::Transport, None), Some(15000));
        assert_eq!(policy.delay_ms(5, Failure::Transport, None), Some(30000));
        assert_eq!(policy.delay_ms(6, Failure::Transport, None), None);
        assert_eq!(policy.delay_ms(1, Failure::Http(401), None), None);
        assert_eq!(policy.delay_ms(1, Failure::Http(400), None), None);
        assert_eq!(policy.delay_ms(1, Failure::Cancelled, None), None);
        assert_eq!(policy.delay_ms(1, Failure::Http(429), Some(u64::MAX)), None);
        assert_eq!(
            policy.delay_ms(1, Failure::Http(429), Some(60_000)),
            Some(60_000)
        );
    }
}
