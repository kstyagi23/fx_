//! c[e]'s host-independent agent state machine.
//!
//! The host checkpoints each returned action before performing its effect, then
//! supplies its result. Behavioral origins in fx are recorded in docs/BASELINE.md.

mod compaction;
mod engine;
mod error;
mod limits;
mod model;
mod recovery;
mod types;

pub use compaction::{CompactionCheckpoint, CompactionConfig};
pub use engine::{Engine, SNAPSHOT_VERSION};
pub use error::{Error, Result};
pub use limits::Limits;
pub use model::*;
pub use recovery::{Failure, RetryPolicy};
pub use types::*;
