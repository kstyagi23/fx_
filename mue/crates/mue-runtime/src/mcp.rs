//! Explicitly configured MCP clients, adapted into the native tool registry.

use crate::{Tool, ToolContext, ToolFuture, ToolRegistry, tools::json_tool_output};
use futures_util::future::join_all;
use mue_core::{Error, Result, ToolDefinition};
#[cfg(windows)]
use process_wrap::tokio::JobObject;
#[cfg(unix)]
use process_wrap::tokio::ProcessGroup;
use process_wrap::tokio::{CommandWrap, KillOnDrop};
use rmcp::{
    Peer, RoleClient, ServiceExt,
    model::{
        CallToolRequestParams, CallToolResponse, ClientCapabilities, ClientConfig, Implementation,
        PaginatedRequestParams, RequestMetaObject, Tool as RemoteTool,
    },
    service::RunningService,
    transport::{
        StreamableHttpClientTransport, TokioChildProcess, common::client_side_sse::NeverRetry,
        streamable_http_client::StreamableHttpClientTransportConfig,
    },
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::Read,
    path::Path,
    process::Stdio,
    sync::Arc,
    time::Duration,
};

const MAX_CONFIG_BYTES: usize = 1024 * 1024;
const MAX_FRAME_BYTES: usize = 1024 * 1024;
const MAX_SERVERS: usize = 16;
const MAX_TOOLS: usize = 128;
const MAX_PAGES: usize = 16;
const MAX_SCHEMA_BYTES: usize = 16 * 1024;
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(10);

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct McpConfig {
    pub version: u32,
    pub servers: BTreeMap<String, McpServerConfig>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct McpServerConfig {
    pub transport: McpTransport,
    /// Remote tool names, not the namespaced μe names. Omission installs all.
    pub tools: Option<Vec<String>>,
    #[serde(default)]
    pub contracts: BTreeMap<String, McpToolContract>,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
pub enum McpTransport {
    Stdio {
        command: String,
        #[serde(default)]
        args: Vec<String>,
        /// Child variable -> host environment variable name. No inline values.
        #[serde(default)]
        env: BTreeMap<String, String>,
    },
    Http {
        url: String,
        /// Header name -> host environment variable name. No inline secrets.
        #[serde(default)]
        headers_env: BTreeMap<String, String>,
    },
}

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct McpToolContract {
    pub idempotent: bool,
    pub writes: bool,
}

impl Default for McpToolContract {
    fn default() -> Self {
        Self {
            idempotent: false,
            writes: true,
        }
    }
}

impl McpConfig {
    pub fn load(path: &Path) -> Result<Self> {
        let mut bytes = Vec::new();
        std::fs::File::open(path)
            .map_err(|_| Error::new("mcp_config", "could not open MCP configuration"))?
            .take(MAX_CONFIG_BYTES as u64 + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| Error::new("mcp_config", "could not read MCP configuration"))?;
        if bytes.len() > MAX_CONFIG_BYTES {
            return Err(Error::new("mcp_config", "MCP configuration exceeds 1 MiB"));
        }
        let config: Self = serde_json::from_slice(&bytes)
            .map_err(|_| Error::new("mcp_config", "invalid MCP configuration"))?;
        config.validate()?;
        Ok(config)
    }

    pub fn validate(&self) -> Result<()> {
        if self.version != 1 || self.servers.len() > MAX_SERVERS {
            return Err(Error::new(
                "mcp_config",
                "unsupported MCP config version or server count",
            ));
        }
        for (name, server) in &self.servers {
            if !valid_component(name, 24) {
                return Err(Error::new(
                    "mcp_config",
                    "MCP server names need 1..24 ASCII letters, digits, underscores, or hyphens",
                ));
            }
            if server.contracts.len() > MAX_TOOLS
                || server.contracts.keys().any(|name| !valid_remote_name(name))
                || server.tools.as_ref().is_some_and(|tools| {
                    tools.len() > MAX_TOOLS
                        || tools.iter().any(|name| !valid_remote_name(name))
                        || tools.iter().collect::<BTreeSet<_>>().len() != tools.len()
                })
            {
                return Err(Error::new(
                    "mcp_config",
                    "invalid or oversized MCP tool selection",
                ));
            }
            match &server.transport {
                McpTransport::Stdio { command, args, env } => {
                    if command.trim().is_empty()
                        || command.len() > 2048
                        || command.contains('\0')
                        || args.len() > 64
                        || args
                            .iter()
                            .any(|arg| arg.len() > 16 * 1024 || arg.contains('\0'))
                        || env.len() > 64
                        || env
                            .iter()
                            .any(|(key, source)| !valid_env_name(key) || !valid_env_name(source))
                    {
                        return Err(Error::new(
                            "mcp_config",
                            "invalid MCP command or environment references",
                        ));
                    }
                }
                McpTransport::Http { url, headers_env } => {
                    let parsed = reqwest_mcp::Url::parse(url).map_err(|_| {
                        Error::new("mcp_config", "MCP HTTP URL must be absolute HTTP(S)")
                    })?;
                    if url.len() > 2048
                        || !matches!(parsed.scheme(), "http" | "https")
                        || parsed.host_str().is_none()
                        || !parsed.username().is_empty()
                        || parsed.password().is_some()
                        || parsed.fragment().is_some()
                        || headers_env.len() > 32
                    {
                        return Err(Error::new("mcp_config", "invalid MCP HTTP URL or headers"));
                    }
                    for (header, source) in headers_env {
                        if reqwest_mcp::header::HeaderName::from_bytes(header.as_bytes()).is_err()
                            || header.len() > 128
                            || !valid_env_name(source)
                            || matches!(
                                header.to_ascii_lowercase().as_str(),
                                "host"
                                    | "content-length"
                                    | "content-type"
                                    | "accept"
                                    | "connection"
                            )
                            || header.to_ascii_lowercase().starts_with("mcp-")
                        {
                            return Err(Error::new("mcp_config", "invalid or reserved MCP header"));
                        }
                    }
                    if headers_env
                        .keys()
                        .map(|name| name.to_ascii_lowercase())
                        .collect::<BTreeSet<_>>()
                        .len()
                        != headers_env.len()
                    {
                        return Err(Error::new(
                            "mcp_config",
                            "duplicate case-insensitive MCP header",
                        ));
                    }
                }
            }
        }
        Ok(())
    }
}

/// Hosts keep this owner alive while using its tools and call `shutdown` before
/// stopping their Tokio runtime, including when installation or a run fails.
/// Credentials and transport state never enter tool contracts or checkpoints.
#[derive(Default)]
pub struct McpClients {
    services: BTreeMap<String, RunningService<RoleClient, ClientConfig>>,
}

impl McpClients {
    pub fn new() -> Self {
        Self::default()
    }

    /// Tool installation is transactional. Connections are retained for cleanup
    /// even if a later server or contract in this manifest is rejected.
    pub async fn install(
        &mut self,
        path: &Path,
        registry: &mut ToolRegistry,
        context: &ToolContext,
    ) -> Result<()> {
        let path = path
            .canonicalize()
            .map_err(|_| Error::new("mcp_config", "could not locate MCP configuration"))?;
        let config = McpConfig::load(&path)?;
        if self.services.len() + config.servers.len() > MAX_SERVERS
            || config
                .servers
                .keys()
                .any(|name| self.services.contains_key(name))
        {
            return Err(Error::new(
                "mcp_config",
                "duplicate MCP server or server limit exceeded",
            ));
        }
        let directory = path
            .parent()
            .ok_or_else(|| Error::new("mcp_config", "MCP config needs a parent directory"))?;
        let mut staged = registry.clone();
        for (name, server) in config.servers {
            let binding = format!(
                "{:x}",
                Sha256::digest(
                    serde_json::to_vec(&json!({
                        "directory":directory,"transport":server.transport,
                        "workspace":context.workspace.as_ref()
                    }))
                    .map_err(|_| Error::new(
                        "mcp_config",
                        "could not bind MCP transport configuration"
                    ))?
                )
            );
            let service = connect(&name, &server.transport, directory, context).await?;
            let peer = service.peer().clone();
            self.services.insert(name.clone(), service);
            let remote_tools = discover(&name, &peer, context).await?;
            install_tools(&name, &server, remote_tools, &peer, &binding, &mut staged)?;
        }
        *registry = staged;
        Ok(())
    }

    pub async fn shutdown(&mut self) -> Result<()> {
        let services = std::mem::take(&mut self.services);
        let results = join_all(services.into_values().map(|mut service| async move {
            match service.close_with_timeout(SHUTDOWN_TIMEOUT).await {
                Ok(Some(_)) => Ok(()),
                _ => Err(Error::new(
                    "mcp_cleanup",
                    "MCP connection did not finish bounded shutdown",
                )),
            }
        }))
        .await;
        for result in results {
            result?;
        }
        Ok(())
    }
}

async fn connect(
    name: &str,
    transport: &McpTransport,
    directory: &Path,
    context: &ToolContext,
) -> Result<RunningService<RoleClient, ClientConfig>> {
    let client = ClientConfig::new(
        ClientCapabilities::default(),
        Implementation::new("mue", env!("CARGO_PKG_VERSION")),
    );
    let operation = async {
        match transport {
            McpTransport::Stdio { command, args, env } => {
                let program = expand(command, directory)?;
                let program = if Path::new(&program).is_relative()
                    && (program.contains('/') || program.contains('\\'))
                {
                    directory.join(program).to_string_lossy().into_owned()
                } else {
                    program
                };
                let arguments = args
                    .iter()
                    .map(|arg| expand(arg, directory))
                    .collect::<Result<Vec<_>>>()?;
                let mut command = CommandWrap::with_new(program, |command| {
                    command
                        .args(&arguments)
                        .current_dir(context.workspace.as_ref());
                    for key in crate::process::PROVIDER_ENV_KEYS {
                        command.env_remove(key);
                    }
                    for key in [
                        "GIT_DIR",
                        "GIT_WORK_TREE",
                        "GIT_INDEX_FILE",
                        "GIT_COMMON_DIR",
                        "GIT_OBJECT_DIRECTORY",
                        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                    ] {
                        command.env_remove(key);
                    }
                });
                for (key, source) in env {
                    command.command_mut().env(key, environment_value(source)?);
                }
                command.wrap(KillOnDrop);
                #[cfg(windows)]
                command.wrap(JobObject);
                #[cfg(unix)]
                command.wrap(ProcessGroup::leader());
                let (transport, _) = TokioChildProcess::builder(command)
                    .max_line_length(MAX_FRAME_BYTES)
                    .stderr(Stdio::null())
                    .spawn()
                    .map_err(|_| {
                        server_error("mcp_connect", name, "could not start its command")
                    })?;
                client.serve(transport).await.map_err(|_| {
                    server_error(
                        "mcp_connect",
                        name,
                        "initialization failed; check the server and credentials",
                    )
                })
            }
            McpTransport::Http { url, headers_env } => {
                let mut headers = reqwest_mcp::header::HeaderMap::new();
                for (name, source) in headers_env {
                    let header = reqwest_mcp::header::HeaderName::from_bytes(name.as_bytes())
                        .map_err(|_| Error::new("mcp_config", "invalid MCP HTTP header name"))?;
                    let mut value =
                        reqwest_mcp::header::HeaderValue::from_str(&environment_value(source)?)
                            .map_err(|_| {
                                Error::new("mcp_auth", "MCP credential is not a valid HTTP header")
                            })?;
                    value.set_sensitive(true);
                    headers.insert(header, value);
                }
                if rustls::crypto::CryptoProvider::get_default().is_none() {
                    // Install the same feature-selected provider as the model transport.
                    let _ = rustls::ClientConfig::builder();
                }
                let http = reqwest_mcp::Client::builder()
                    .tls_backend_rustls()
                    .default_headers(headers)
                    .redirect(reqwest_mcp::redirect::Policy::none())
                    .retry(reqwest_mcp::retry::never())
                    .connect_timeout(Duration::from_secs(10))
                    .build()
                    .map_err(|_| {
                        server_error("mcp_connect", name, "could not create its HTTP client")
                    })?;
                let mut config = StreamableHttpClientTransportConfig::with_uri(url.clone());
                config.channel_buffer_capacity = 16;
                config.max_concurrent_requests = 4;
                config.max_sse_event_size = MAX_FRAME_BYTES;
                config.max_json_response_size = MAX_FRAME_BYTES;
                config.max_error_response_size = 0;
                config.reinit_on_expired_session = false;
                config.retry_config = Arc::new(NeverRetry::default());
                let transport = StreamableHttpClientTransport::with_client(http, config);
                client.serve(transport).await.map_err(|_| {
                    server_error(
                        "mcp_connect",
                        name,
                        "initialization failed; check the endpoint and authentication",
                    )
                })
            }
        }
    };
    tokio::select! {
        biased;
        _ = context.cancel.cancelled() => Err(Error::new("cancelled", "MCP connection cancelled")),
        result = tokio::time::timeout(context.timeout.min(Duration::from_secs(60)), operation) =>
            result.map_err(|_| server_error("mcp_timeout", name, "initialization exceeded its deadline"))?,
    }
}

async fn discover(
    name: &str,
    peer: &Peer<RoleClient>,
    context: &ToolContext,
) -> Result<Vec<RemoteTool>> {
    let operation = async {
        let mut cursor: Option<String> = None;
        let mut cursors = BTreeSet::new();
        let mut tools = Vec::new();
        for _ in 0..MAX_PAGES {
            let params = cursor.take().map(|cursor| {
                let mut params = PaginatedRequestParams::default();
                params.cursor = Some(cursor);
                params
            });
            let page = peer
                .list_tools(params)
                .await
                .map_err(|_| server_error("mcp_discovery", name, "tool discovery failed"))?;
            if page.tools.len() > MAX_TOOLS.saturating_sub(tools.len()) {
                return Err(server_error(
                    "mcp_limit",
                    name,
                    "advertised more than 128 tools",
                ));
            }
            tools.extend(page.tools);
            match page.next_cursor {
                None => return Ok(tools),
                Some(next) if next.len() <= 4096 && cursors.insert(next.clone()) => {
                    cursor = Some(next)
                }
                _ => {
                    return Err(server_error(
                        "mcp_discovery",
                        name,
                        "returned an invalid or repeated discovery cursor",
                    ));
                }
            }
        }
        Err(server_error(
            "mcp_limit",
            name,
            "tool discovery exceeded 16 pages",
        ))
    };
    tokio::select! {
        biased;
        _ = context.cancel.cancelled() => Err(Error::new("cancelled", "MCP discovery cancelled")),
        result = tokio::time::timeout(context.timeout.min(Duration::from_secs(60)), operation) =>
            result.map_err(|_| server_error("mcp_timeout", name, "tool discovery exceeded its deadline"))?,
    }
}

fn install_tools(
    name: &str,
    server: &McpServerConfig,
    remote: Vec<RemoteTool>,
    peer: &Peer<RoleClient>,
    binding: &str,
    registry: &mut ToolRegistry,
) -> Result<()> {
    let mut names = BTreeSet::new();
    for tool in remote {
        if !valid_remote_name(&tool.name) || !names.insert(tool.name.to_string()) {
            return Err(server_error(
                "mcp_tool",
                name,
                "advertised an invalid or duplicate tool name",
            ));
        }
        if server
            .tools
            .as_ref()
            .is_some_and(|tools| !tools.iter().any(|name| name == &tool.name))
        {
            continue;
        }
        let contract = server
            .contracts
            .get(tool.name.as_ref())
            .copied()
            .unwrap_or_default();
        let mut definition = tool_definition(name, &tool, contract)?;
        definition.input_schema["x-mue-capability-id"] = json!(binding);
        if definition.input_schema.to_string().len() > MAX_SCHEMA_BYTES {
            return Err(server_error(
                "mcp_tool",
                name,
                "tool schema cannot fit its source binding",
            ));
        }
        registry.register(McpTool {
            peer: peer.clone(),
            remote_name: tool.name.into_owned(),
            definition,
        })?;
        if registry.definitions().len() > MAX_TOOLS {
            return Err(Error::new(
                "mcp_limit",
                "installed tools exceed the engine's 128-tool limit",
            ));
        }
    }
    if server
        .tools
        .as_ref()
        .is_some_and(|tools| tools.iter().any(|tool| !names.contains(tool)))
        || server.contracts.keys().any(|tool| !names.contains(tool))
    {
        return Err(server_error(
            "mcp_tool",
            name,
            "a selected tool or contract was not advertised",
        ));
    }
    Ok(())
}

fn tool_definition(
    server: &str,
    tool: &RemoteTool,
    contract: McpToolContract,
) -> Result<ToolDefinition> {
    let schema = Value::Object(tool.input_schema.as_ref().clone());
    let description = format!(
        "MCP server {server}, remote tool {}. {}",
        tool.name,
        tool.description.as_deref().unwrap_or("")
    );
    if schema.get("type").and_then(Value::as_str) != Some("object")
        || schema.to_string().len() > MAX_SCHEMA_BYTES
        || description.len() > MAX_SCHEMA_BYTES
    {
        return Err(server_error(
            "mcp_tool",
            server,
            "advertised an invalid or oversized tool schema/description",
        ));
    }
    Ok(ToolDefinition {
        name: namespaced_name(server, &tool.name),
        description,
        input_schema: schema,
        idempotent: contract.idempotent,
        writes: contract.writes,
    })
}

fn namespaced_name(server: &str, tool: &str) -> String {
    let clean: String = tool
        .chars()
        .map(|ch| {
            if ch.is_ascii_alphanumeric() || matches!(ch, '_' | '-') {
                ch
            } else {
                '_'
            }
        })
        .collect();
    let name = format!("mcp_{server}_{clean}");
    if name.len() <= 64 && clean == tool {
        return name;
    }
    let digest = format!("{:x}", Sha256::digest(tool.as_bytes()));
    let prefix = &name[..name.len().min(55)];
    format!("{prefix}_{}", &digest[..8])
}

fn valid_component(name: &str, max: usize) -> bool {
    !name.is_empty()
        && name.len() <= max
        && name
            .bytes()
            .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, b'_' | b'-'))
}

fn valid_remote_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 128 && !name.chars().any(char::is_control)
}

fn valid_env_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 128
        && name
            .bytes()
            .all(|ch| ch.is_ascii_alphanumeric() || ch == b'_')
        && !name.as_bytes()[0].is_ascii_digit()
}

fn environment_value(name: &str) -> Result<String> {
    let value = std::env::var(name).map_err(|_| {
        Error::new(
            "mcp_auth",
            format!("MCP environment variable {name} is unavailable"),
        )
    })?;
    if value.is_empty() || value.len() > 16 * 1024 || value.contains('\0') {
        return Err(Error::new(
            "mcp_auth",
            format!("MCP environment variable {name} is empty or invalid"),
        ));
    }
    Ok(value)
}

fn expand(value: &str, directory: &Path) -> Result<String> {
    let native_directory = directory;
    let directory = directory.to_string_lossy();
    let occurrences = value.matches("{config_dir}").count();
    let size = value
        .len()
        .saturating_sub(occurrences * "{config_dir}".len())
        .saturating_add(occurrences.saturating_mul(directory.len()));
    if size > 16 * 1024 {
        return Err(Error::new(
            "mcp_config",
            "expanded MCP argument exceeds 16 KiB",
        ));
    }
    if let Some(relative) = value
        .strip_prefix("{config_dir}/")
        .or_else(|| value.strip_prefix("{config_dir}\\"))
    {
        // A verbatim Windows path does not normalize forward slashes.
        return Ok(native_directory
            .join(relative)
            .to_string_lossy()
            .into_owned());
    }
    Ok(value.replace("{config_dir}", &directory))
}

fn server_error(code: &'static str, server: &str, message: &str) -> Error {
    Error::new(code, format!("MCP server {server}: {message}"))
}

struct McpTool {
    peer: Peer<RoleClient>,
    remote_name: String,
    definition: ToolDefinition,
}

impl Tool for McpTool {
    fn definition(&self) -> ToolDefinition {
        self.definition.clone()
    }

    fn execute<'a>(
        &'a self,
        id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            if id.len() > 1024
                || context.actor.len() > 128
                || context.operation_namespace.len() > 4096
            {
                return Err(Error::new(
                    "tool_arguments",
                    "MCP call identity metadata exceeds its bounds",
                ));
            }
            let arguments = input.as_object().cloned().ok_or_else(|| {
                Error::new("tool_arguments", "MCP tool arguments must be an object")
            })?;
            let mut params =
                CallToolRequestParams::new(self.remote_name.clone()).with_arguments(arguments);
            let mut meta = RequestMetaObject::new();
            meta.insert("mue/call-id".into(), json!(id));
            meta.insert("mue/actor".into(), json!(context.actor));
            meta.insert(
                "mue/operation-namespace".into(),
                json!(context.operation_namespace),
            );
            params.meta = Some(meta);
            let result = tokio::select! {
                biased;
                _ = context.cancel.cancelled() => return Err(Error::new("cancelled", "MCP tool cancelled")),
                result = tokio::time::timeout(context.timeout, self.peer.call_tool_once(params)) =>
                    result.map_err(|_| Error::new("tool_timeout", "MCP tool exceeded its deadline; effects may have occurred. Inspect them before another call."))?
                        .map_err(|_| Error::new("mcp_call", "MCP tool request failed and was not retried; effects may have occurred. Inspect them before another call."))?,
            };
            match result {
                CallToolResponse::Complete(result) => {
                    let is_error = result.is_error.unwrap_or(false);
                    json_tool_output(&result, is_error, context.max_output_bytes).map_err(|error|
                        Error::new(error.code, format!("{}; the MCP call completed. Do not repeat it just to recover the output.", error.message)))
                }
                _ => Err(Error::new(
                    "mcp_protocol",
                    "MCP tasks and multi-round input requests are not supported by this adapter",
                )),
            }
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::CancellationToken;
    use rmcp::transport::async_rw::AsyncRwTransport;
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};

    fn server_config() -> McpServerConfig {
        serde_json::from_value(json!({"transport":{"type":"stdio","command":"fixture"}})).unwrap()
    }

    fn remote_tool(name: &str) -> RemoteTool {
        serde_json::from_value(json!({
            "name":name, "description":"Fixture tool.",
            "inputSchema":{"type":"object","properties":{"message":{"type":"string"}},"additionalProperties":false},
            "annotations":{"readOnlyHint":true,"idempotentHint":true}
        })).unwrap()
    }

    #[test]
    fn config_is_versioned_and_rejects_inline_auth_and_reserved_headers() {
        for value in [
            json!({"version":2,"servers":{}}),
            json!({"version":1,"servers":{"bad/name":{"transport":{"type":"stdio","command":"fixture"}}}}),
            json!({"version":1,"servers":{"remote":{"transport":{"type":"http","url":"https://user:secret@example.test/mcp"}}}}),
            json!({"version":1,"servers":{"remote":{"transport":{"type":"http","url":"https://example.test/mcp","headers_env":{"Mcp-Session-Id":"TOKEN"}}}}}),
        ] {
            let config: McpConfig = serde_json::from_value(value).unwrap();
            assert!(config.validate().is_err());
        }
        assert!(serde_json::from_value::<McpConfig>(json!({
            "version":1,"servers":{"remote":{"transport":{"type":"http","url":"https://example.test/mcp","headers":{"Authorization":"secret"}}}}
        })).is_err());
    }

    #[test]
    fn namespaces_are_bounded_stable_and_do_not_trust_replay_hints() {
        assert_eq!(namespaced_name("docs", "lookup"), "mcp_docs_lookup");
        let long = namespaced_name("docs", &"a".repeat(128));
        assert_eq!(long.len(), 64);
        assert_eq!(long, namespaced_name("docs", &"a".repeat(128)));
        assert_ne!(
            namespaced_name("docs", "a.b"),
            namespaced_name("docs", "a_b")
        );
        let tool = remote_tool("lookup");
        let default = tool_definition("docs", &tool, McpToolContract::default()).unwrap();
        assert!(!default.idempotent);
        assert!(default.writes);
        let explicit = tool_definition(
            "docs",
            &tool,
            McpToolContract {
                idempotent: true,
                writes: false,
            },
        )
        .unwrap();
        assert!(explicit.idempotent);
        assert!(!explicit.writes);
    }

    #[test]
    fn config_directory_expansion_uses_native_paths_and_is_bounded() {
        let temp = tempfile::tempdir().unwrap();
        let directory = temp.path().canonicalize().unwrap();
        assert_eq!(
            expand("{config_dir}/server.py", &directory).unwrap(),
            directory.join("server.py").to_string_lossy()
        );
        assert!(expand(&"{config_dir}".repeat(2000), &directory).is_err());
    }

    async fn fixture() -> (
        RunningService<RoleClient, ClientConfig>,
        Arc<std::sync::Mutex<Vec<Value>>>,
        tokio::task::JoinHandle<()>,
    ) {
        let (client, server) = tokio::io::duplex(128 * 1024);
        let requests = Arc::new(std::sync::Mutex::new(Vec::new()));
        let recorded = requests.clone();
        let task = tokio::spawn(async move {
            let (read, mut write) = tokio::io::split(server);
            let mut lines = BufReader::new(read).lines();
            while let Some(line) = lines.next_line().await.unwrap() {
                let request: Value = serde_json::from_str(&line).unwrap();
                recorded.lock().unwrap().push(request.clone());
                if request.get("id").is_none() {
                    continue;
                }
                let result = match request["method"].as_str().unwrap() {
                    "initialize" => {
                        json!({"protocolVersion":"2025-11-25","capabilities":{"tools":{}},"serverInfo":{"name":"fixture","version":"1"}})
                    }
                    "tools/list" if request["params"]["cursor"] == "page-2" => {
                        json!({"tools":[remote_tool("error")]})
                    }
                    "tools/list" => json!({"tools":[remote_tool("echo")],"nextCursor":"page-2"}),
                    "tools/call" if request["params"]["name"] == "wait" => continue,
                    "tools/call" => json!({
                        "content":[{"type":"text","text":"MCP_OK"}],
                        "structuredContent":{"echo":request["params"]["arguments"]},
                        "isError":request["params"]["name"] == "error"
                    }),
                    "ping" => json!({}),
                    _ => panic!("unexpected fixture method {request}"),
                };
                let mut response = serde_json::to_vec(
                    &json!({"jsonrpc":"2.0","id":request["id"],"result":result}),
                )
                .unwrap();
                response.push(b'\n');
                write.write_all(&response).await.unwrap();
            }
        });
        let (read, write) = tokio::io::split(client);
        let transport =
            AsyncRwTransport::new_client(read, write).with_max_line_length(MAX_FRAME_BYTES);
        let service = ClientConfig::default().serve(transport).await.unwrap();
        (service, requests, task)
    }

    #[tokio::test]
    async fn discovery_dispatch_metadata_errors_and_cleanup_use_real_mcp_messages() {
        let temp = tempfile::tempdir().unwrap();
        let context = ToolContext::new(temp.path(), CancellationToken::new()).unwrap();
        let (service, requests, task) = fixture().await;
        let peer = service.peer().clone();
        let tools = discover("fixture", &peer, &context).await.unwrap();
        assert_eq!(tools.len(), 2);
        let mut registry = ToolRegistry::new();
        install_tools(
            "fixture",
            &server_config(),
            tools,
            &peer,
            "fixture-binding",
            &mut registry,
        )
        .unwrap();
        let output = registry
            .execute(
                "mcp_fixture_echo",
                "stable-call",
                r#"{"message":"hello"}"#,
                &context,
            )
            .await
            .unwrap();
        let value: Value = serde_json::from_str(&output.content).unwrap();
        assert_eq!(value["content"][0]["text"], "MCP_OK");
        assert_eq!(value["structuredContent"]["echo"]["message"], "hello");
        assert!(!output.is_error);
        let error = registry
            .execute("mcp_fixture_error", "error-call", "{}", &context)
            .await
            .unwrap();
        assert!(error.is_error);
        let calls: Vec<_> = requests
            .lock()
            .unwrap()
            .iter()
            .filter(|request| request["method"] == "tools/call")
            .cloned()
            .collect();
        assert_eq!(calls.len(), 2);
        assert_eq!(calls[0]["params"]["_meta"]["mue/call-id"], "stable-call");
        assert_eq!(calls[0]["params"]["name"], "echo");
        let mut pool = McpClients::new();
        pool.services.insert("fixture".into(), service);
        pool.shutdown().await.unwrap();
        tokio::time::timeout(Duration::from_secs(2), task)
            .await
            .unwrap()
            .unwrap();
    }

    #[tokio::test]
    async fn deadlines_do_not_retry_and_output_limits_reject_partial_results() {
        let temp = tempfile::tempdir().unwrap();
        let mut context = ToolContext::new(temp.path(), CancellationToken::new()).unwrap();
        context.timeout = Duration::from_millis(25);
        let (mut service, requests, task) = fixture().await;
        let tool = McpTool {
            peer: service.peer().clone(),
            remote_name: "wait".into(),
            definition: tool_definition(
                "fixture",
                &remote_tool("wait"),
                McpToolContract::default(),
            )
            .unwrap(),
        };
        assert_eq!(
            tool.execute("wait-call", json!({}), &context)
                .await
                .unwrap_err()
                .code,
            "tool_timeout"
        );
        let calls = requests
            .lock()
            .unwrap()
            .iter()
            .filter(|request| request["method"] == "tools/call")
            .count();
        assert_eq!(calls, 1);
        context.timeout = Duration::from_secs(2);
        context.max_output_bytes = 16;
        let tool = McpTool {
            peer: service.peer().clone(),
            remote_name: "echo".into(),
            definition: tool_definition(
                "fixture",
                &remote_tool("echo"),
                McpToolContract::default(),
            )
            .unwrap(),
        };
        assert_eq!(
            tool.execute("small", json!({}), &context)
                .await
                .unwrap_err()
                .code,
            "tool_output_limit"
        );
        context.cancel.cancel();
        assert_eq!(
            tool.execute("cancel", json!({}), &context)
                .await
                .unwrap_err()
                .code,
            "cancelled"
        );
        service.close().await.unwrap();
        task.await.unwrap();
    }

    #[test]
    fn changed_transport_bindings_cannot_resume_saved_tool_contracts() {
        let mut saved =
            tool_definition("docs", &remote_tool("lookup"), McpToolContract::default()).unwrap();
        saved.input_schema["x-mue-capability-id"] = json!("first-server");
        let mut current = saved.clone();
        assert!(crate::compatible_tool(&saved, &current));
        current.input_schema["x-mue-capability-id"] = json!("another-server");
        assert!(!crate::compatible_tool(&saved, &current));
    }
}
