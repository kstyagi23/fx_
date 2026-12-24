//! Native effects for the shared μe state machine.

mod agent_tools;
mod calculate;
mod config;
mod contract;
mod control_server;
mod file_tools;
mod flows;
mod frames;
mod git;
mod git_runtime;
mod managed;
mod mcp;
mod ollama;
mod process;
mod process_guard;
mod provider;
mod responses;
mod retrieval;
mod run_store;
mod runner;
mod skills;
mod store;
mod toolkit;
mod tools;
mod write_scope;

pub use agent_tools::agent_definitions;
pub use config::{Environment, ProviderConfig};
pub use contract::{ArtifactRequirement, CalculationCheck, RowFormat, RowSelection, TaskContract};
pub use control_server::{ControlCommand, ControlServer, control_request, watch_run};
pub use flows::{flow_definitions, flow_schema};
pub use git::{CheckCommand, GitBinding, GitPolicy, GitService};
pub use managed::{ManagedConfig, ManagedReport, ManagedRun};
pub use mcp::{McpClients, McpConfig, McpServerConfig, McpToolContract, McpTransport};
pub use process_guard::{configure_process_guard, process_guard_main};
pub use provider::{
    HttpProvider, HttpProvider as OpenAiProvider, ModelFuture, ModelProvider, ProviderFailure,
};
pub use retrieval::{Excerpt, Retrieval, retrieve};
pub use run_store::{
    Commit as RunCommit, EffectRecord, EffectState, RunStore, RunSummary, StoredRun,
};
pub use runner::{RunOptions, run_turn};
pub use skills::{SkillCatalog, SkillDiagnostic, SkillInfo};
pub use store::SessionStore;
pub use tokio_util::sync::CancellationToken;
pub use toolkit::ToolkitManifest;
pub use tools::{
    Tool, ToolContext, ToolFuture, ToolRegistry, builtin_definitions, compatible_tool,
};

pub(crate) fn io_error(context: &str, error: std::io::Error) -> mue_core::Error {
    mue_core::Error::new("io", format!("{context}: {error}"))
}
