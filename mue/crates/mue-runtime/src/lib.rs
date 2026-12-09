//! Native effects for the shared μe state machine.

mod config;
mod process;
mod provider;
mod responses;
mod runner;
mod sse;
mod store;
mod toolkit;
mod tools;

pub use config::{Environment, ProviderConfig};
pub use provider::{ModelFuture, ModelProvider, OpenAiProvider, ProviderFailure};
pub use runner::{RunOptions, run_turn};
pub use store::SessionStore;
pub use tokio_util::sync::CancellationToken;
pub use toolkit::ToolkitManifest;
pub use tools::{Tool, ToolContext, ToolFuture, ToolRegistry, builtin_definitions};

pub(crate) fn io_error(context: &str, error: std::io::Error) -> mue_core::Error {
    mue_core::Error::new("io", format!("{context}: {error}"))
}
