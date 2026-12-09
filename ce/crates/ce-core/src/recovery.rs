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
}

impl Default for RetryPolicy {
    fn default() -> Self {
        Self {
            max_attempts: 3,
            initial_delay_ms: 1000,
            max_delay_ms: 30_000,
        }
    }
}

impl RetryPolicy {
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
        let backoff = self
            .initial_delay_ms
            .saturating_mul(1u64 << attempt.saturating_sub(1).min(31));
        Some(retry_after_ms.unwrap_or(backoff).min(self.max_delay_ms))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_retries_are_bounded_and_never_retry_auth_or_cancel() {
        let policy = RetryPolicy::default();
        assert_eq!(policy.delay_ms(1, Failure::Http(503), None), Some(1000));
        assert_eq!(policy.delay_ms(2, Failure::Transport, None), Some(2000));
        assert_eq!(policy.delay_ms(3, Failure::Transport, None), None);
        assert_eq!(policy.delay_ms(1, Failure::Http(401), None), None);
        assert_eq!(policy.delay_ms(1, Failure::Http(400), None), None);
        assert_eq!(policy.delay_ms(1, Failure::Cancelled, None), None);
        assert_eq!(
            policy.delay_ms(1, Failure::Http(429), Some(u64::MAX)),
            Some(30_000)
        );
    }
}
