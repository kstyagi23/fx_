use crate::{io_error, process::shell_command, store::atomic_write};
use futures_util::StreamExt;
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    future::Future,
    path::{Path, PathBuf},
    pin::Pin,
    sync::Arc,
    time::Duration,
};
use tokio::io::{AsyncReadExt, AsyncSeekExt};
use tokio_util::sync::CancellationToken;

const MAX_TOOL_INPUT_BYTES: usize = 256 * 1024;
const MAX_DIRECTORY_ENTRIES: usize = 200;
const FILE_NOTICE_RESERVE: usize = 128;

#[derive(Clone)]
pub struct ToolContext {
    pub workspace: Arc<PathBuf>,
    pub allow_system_paths: bool,
    pub max_output_bytes: usize,
    pub timeout: Duration,
    pub cancel: CancellationToken,
    pub actor: String,
    pub operation_namespace: String,
    pub owned_workspaces: Arc<Vec<PathBuf>>,
    pub mutation_revision: u64,
    pub workset: String,
    pub publish_ready: bool,
    pub run_directory: Option<PathBuf>,
    pub run_id: Option<String>,
    pub contract: Option<Arc<crate::TaskContract>>,
    pub child_tasks_complete: Option<bool>,
}

impl ToolContext {
    pub fn new(workspace: &Path, cancel: CancellationToken) -> Result<Self> {
        let workspace = workspace
            .canonicalize()
            .map_err(|error| io_error("open workspace", error))?;
        if !workspace.is_dir() {
            return Err(Error::new("workspace", "workspace must be a directory"));
        }
        Ok(Self {
            owned_workspaces: Arc::new(vec![workspace.clone()]),
            workspace: Arc::new(workspace),
            allow_system_paths: false,
            max_output_bytes: 64 * 1024,
            timeout: Duration::from_secs(30),
            cancel,
            actor: "standalone".into(),
            operation_namespace: "standalone".into(),
            mutation_revision: 0,
            workset: String::new(),
            publish_ready: false,
            run_directory: None,
            run_id: None,
            contract: None,
            child_tasks_complete: None,
        })
    }

    pub(crate) fn resolve(&self, input: &str, new_file: bool) -> Result<PathBuf> {
        let requested = Path::new(input);
        let joined = if requested.is_absolute() {
            requested.to_owned()
        } else {
            self.workspace.join(requested)
        };
        let resolved = if new_file && !joined.exists() {
            canonical_new_path(&joined)?
        } else {
            joined
                .canonicalize()
                .map_err(|error| io_error("resolve tool path", error))?
        };
        if !self.allow_system_paths && !resolved.starts_with(self.workspace.as_path()) {
            return Err(Error::new(
                "path_denied",
                "file tool path is outside the configured workspace",
            ));
        }
        Ok(resolved)
    }
}

pub type ToolFuture<'a> = Pin<Box<dyn Future<Output = Result<ToolOutput>> + Send + 'a>>;

pub trait Tool: Send + Sync {
    fn definition(&self) -> ToolDefinition;
    fn execute<'a>(&'a self, id: &'a str, input: Value, context: &'a ToolContext)
    -> ToolFuture<'a>;
}

#[derive(Default, Clone)]
pub struct ToolRegistry {
    tools: BTreeMap<String, Arc<dyn Tool>>,
}

impl ToolRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn register(&mut self, tool: impl Tool + 'static) -> Result<()> {
        let definition = tool.definition();
        if self.tools.contains_key(&definition.name) {
            return Err(Error::new(
                "duplicate_tool",
                "tool name is already registered",
            ));
        }
        self.tools.insert(definition.name, Arc::new(tool));
        Ok(())
    }

    pub fn register_builtins(&mut self) -> Result<()> {
        for kind in BuiltinKind::ALL {
            self.register(Builtin { kind })?;
        }
        crate::file_tools::install(self)?;
        self.register(crate::calculate::Calculate)?;
        self.register(crate::contract::TaskCheck)?;
        Ok(())
    }

    pub fn retain(&mut self, names: &[String]) -> Result<()> {
        for name in names {
            if !self.tools.contains_key(name) {
                return Err(Error::new(
                    "unknown_tool",
                    format!("tool is not installed: {name}"),
                ));
            }
        }
        self.tools.retain(|name, _| names.contains(name));
        Ok(())
    }

    pub fn definitions(&self) -> Vec<ToolDefinition> {
        self.tools.values().map(|tool| tool.definition()).collect()
    }

    pub async fn execute(
        &self,
        name: &str,
        id: &str,
        arguments: &str,
        context: &ToolContext,
    ) -> Result<ToolOutput> {
        if context.cancel.is_cancelled() {
            return Err(Error::new("cancelled", "tool cancelled before dispatch"));
        }
        if name == "git_publish"
            && let Some(contract) = &context.contract
        {
            let receipt = contract.verify(context);
            if receipt["status"] != "verified" {
                return Err(Error::new(
                    "task_verification",
                    format!(
                        "Publication acceptance checks failed: {}",
                        receipt["errors"]
                    ),
                ));
            }
        }
        let tool = self.tools.get(name).ok_or_else(|| {
            Error::new(
                "tool_denied",
                "tool is not in this host's capability registry",
            )
        })?;
        if arguments.len() > MAX_TOOL_INPUT_BYTES {
            return Err(Error::new(
                "tool_input_limit",
                "tool arguments exceed the byte limit",
            ));
        }
        let input: Value = serde_json::from_str(arguments)
            .map_err(|_| Error::new("tool_arguments", "tool arguments must be valid JSON"))?;
        if !input.is_object() {
            return Err(Error::new(
                "tool_arguments",
                "tool arguments must be an object",
            ));
        }
        tool.execute(id, input, context).await
    }
}

#[derive(Clone, Copy)]
enum BuiltinKind {
    ReadFile,
    WriteFile,
    EditFile,
    ListDirectory,
    RunCommand,
    HttpRequest,
}

impl BuiltinKind {
    const ALL: [Self; 6] = [
        Self::ReadFile,
        Self::WriteFile,
        Self::EditFile,
        Self::ListDirectory,
        Self::RunCommand,
        Self::HttpRequest,
    ];
}

struct Builtin {
    kind: BuiltinKind,
}

pub fn builtin_definitions() -> Vec<ToolDefinition> {
    BuiltinKind::ALL
        .iter()
        .map(|&kind| Builtin { kind }.definition())
        .chain(crate::file_tools::definitions())
        .chain([crate::calculate::Calculate.definition()])
        .chain([crate::contract::TaskCheck.definition()])
        .collect()
}

/// Optional additions and documentation updates preserve old tool contracts.
/// Required arguments, write authority and replay semantics may not change.
pub fn compatible_tool(saved: &ToolDefinition, current: &ToolDefinition) -> bool {
    saved.name == current.name
        && saved.writes == current.writes
        && saved.idempotent == current.idempotent
        && saved.input_schema["required"] == current.input_schema["required"]
        && saved.input_schema["type"] == current.input_schema["type"]
        && saved.input_schema["additionalProperties"]
            == current.input_schema["additionalProperties"]
        && (saved.input_schema == current.input_schema
            || saved.input_schema["properties"]
                .as_object()
                .is_some_and(|properties| {
                    properties.iter().all(|(name, schema)| {
                        current.input_schema["properties"].get(name) == Some(schema)
                    })
                }))
}

impl Tool for Builtin {
    fn definition(&self) -> ToolDefinition {
        let (name, description, properties, required, idempotent, writes) = match self.kind {
            BuiltinKind::ReadFile => (
                "read_file",
                "Read a UTF-8 file in the workspace. Optional offset is in bytes.",
                json!({"path":{"type":"string"},"offset":{"type":"integer","minimum":0},"max_bytes":{"type":"integer","minimum":1}}),
                vec!["path"],
                true,
                false,
            ),
            BuiltinKind::WriteFile => (
                "write_file",
                "Atomically write UTF-8 content to a workspace file, creating parent directories.",
                json!({"path":{"type":"string"},"content":{"type":"string"}}),
                vec!["path", "content"],
                false,
                true,
            ),
            BuiltinKind::EditFile => (
                "edit_file",
                "Replace exactly one occurrence of old_text in a UTF-8 workspace file.",
                json!({"path":{"type":"string"},"old_text":{"type":"string"},"new_text":{"type":"string"}}),
                vec!["path", "old_text", "new_text"],
                false,
                true,
            ),
            BuiltinKind::ListDirectory => (
                "list_directory",
                "List up to 200 entries in a workspace directory.",
                json!({"path":{"type":"string"}}),
                vec![],
                true,
                false,
            ),
            BuiltinKind::RunCommand => (
                "run_command",
                "Run a command in the workspace using cmd.exe on Windows or /bin/sh on macOS/Linux. Returns exit_code, stdout, and stderr.",
                json!({"command":{"type":"string"}}),
                vec!["command"],
                false,
                true,
            ),
            BuiltinKind::HttpRequest => (
                "http_request",
                "Make an HTTP(S) request and return bounded response text. Redirects are returned to the caller.",
                json!({"url":{"type":"string"},"method":{"type":"string","enum":["GET","POST","PUT","PATCH","DELETE","HEAD"]},"body":{"type":"string"}}),
                vec!["url"],
                false,
                true,
            ),
        };
        ToolDefinition {
            name: name.into(),
            description: description.into(),
            input_schema: json!({"type":"object","properties":properties,"required":required,"additionalProperties":false}),
            idempotent,
            writes,
        }
    }

    fn execute<'a>(
        &'a self,
        _id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            if matches!(self.kind, BuiltinKind::RunCommand) {
                return run_command(input, context).await;
            }
            tokio::select! {
                biased;
                _ = context.cancel.cancelled() => Err(Error::new("cancelled", "tool cancelled")),
                result = tokio::time::timeout(context.timeout, async {
                    match self.kind {
                        BuiltinKind::ReadFile => read_file(input, context).await,
                        BuiltinKind::WriteFile => write_file(input, context).await,
                        BuiltinKind::EditFile => edit_file(input, context).await,
                        BuiltinKind::ListDirectory => list_directory(input, context).await,
                        BuiltinKind::HttpRequest => http_request(input, context).await,
                        BuiltinKind::RunCommand => unreachable!("handled above"),
                    }
                }) => result.map_err(|_| Error::new("tool_timeout", "tool exceeded its time limit"))?,
            }
        })
    }
}

fn decode<T: serde::de::DeserializeOwned>(input: Value) -> Result<T> {
    serde_json::from_value(input).map_err(|error| {
        Error::new(
            "tool_arguments",
            format!("arguments do not match the tool schema: {error}"),
        )
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ReadArgs {
    path: String,
    #[serde(default)]
    offset: u64,
    max_bytes: Option<usize>,
}

async fn read_file(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: ReadArgs = decode(input)?;
    let path = context.resolve(&args.path, false)?;
    let limit = args
        .max_bytes
        .unwrap_or(context.max_output_bytes)
        .min(context.max_output_bytes.saturating_sub(FILE_NOTICE_RESERVE));
    if limit == 0 {
        return Err(Error::new("tool_arguments", "max_bytes must be positive"));
    }
    let mut file = tokio::fs::File::open(path)
        .await
        .map_err(|error| io_error("open file", error))?;
    file.seek(std::io::SeekFrom::Start(args.offset))
        .await
        .map_err(|error| io_error("seek file", error))?;
    let mut bytes = Vec::new();
    file.take(limit as u64 + 1)
        .read_to_end(&mut bytes)
        .await
        .map_err(|error| io_error("read file", error))?;
    let truncated = bytes.len() > limit;
    bytes.truncate(limit);
    let mut text = String::from_utf8_lossy(&bytes).into_owned();
    if truncated {
        text.push_str(&format!(
            "\n[truncated; continue with offset {}]",
            args.offset + bytes.len() as u64
        ));
    }
    Ok(ToolOutput::success(text))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WriteArgs {
    path: String,
    content: String,
}

async fn write_file(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: WriteArgs = decode(input)?;
    if args.content.len() > MAX_TOOL_INPUT_BYTES {
        return Err(Error::new("tool_input_limit", "file content is too large"));
    }
    let path = context.resolve(&args.path, true)?;
    let bytes = args.content.len();
    tokio::task::spawn_blocking(move || {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)
                .map_err(|error| io_error("create file directory", error))?;
        }
        atomic_write(&path, args.content.as_bytes())
    })
    .await
    .map_err(|_| Error::new("tool_worker", "file worker failed"))??;
    Ok(ToolOutput::success(
        json!({"written_bytes":bytes}).to_string(),
    ))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct EditArgs {
    path: String,
    old_text: String,
    new_text: String,
}

async fn edit_file(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: EditArgs = decode(input)?;
    if args.old_text.is_empty() {
        return Err(Error::new("tool_arguments", "old_text must not be empty"));
    }
    let path = context.resolve(&args.path, false)?;
    let file = tokio::fs::File::open(&path)
        .await
        .map_err(|error| io_error("open edit file", error))?;
    let mut bytes = Vec::new();
    file.take(MAX_TOOL_INPUT_BYTES as u64 + 1)
        .read_to_end(&mut bytes)
        .await
        .map_err(|error| io_error("read edit file", error))?;
    if bytes.len() > MAX_TOOL_INPUT_BYTES {
        return Err(Error::new(
            "tool_input_limit",
            "edit file exceeds the byte limit",
        ));
    }
    let content = String::from_utf8(bytes)
        .map_err(|_| Error::new("file_encoding", "edit requires a UTF-8 file"))?;
    if content.match_indices(&args.old_text).count() != 1 {
        return Err(Error::new("edit_match", "old_text must match exactly once"));
    }
    let replacement = content.replacen(&args.old_text, &args.new_text, 1);
    if replacement.len() > MAX_TOOL_INPUT_BYTES {
        return Err(Error::new(
            "tool_input_limit",
            "edited file exceeds the byte limit",
        ));
    }
    tokio::task::spawn_blocking(move || atomic_write(&path, replacement.as_bytes()))
        .await
        .map_err(|_| Error::new("tool_worker", "edit worker failed"))??;
    Ok(ToolOutput::success("{\"replacements\":1}"))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ListArgs {
    #[serde(default = "dot")]
    path: String,
}

fn dot() -> String {
    ".".into()
}

async fn list_directory(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: ListArgs = decode(input)?;
    let path = context.resolve(&args.path, false)?;
    let mut reader = tokio::fs::read_dir(path)
        .await
        .map_err(|error| io_error("list directory", error))?;
    let mut entries = Vec::new();
    let mut truncated = false;
    while let Some(entry) = reader
        .next_entry()
        .await
        .map_err(|error| io_error("read directory entry", error))?
    {
        if entries.len() >= MAX_DIRECTORY_ENTRIES {
            truncated = true;
            break;
        }
        let kind = entry
            .file_type()
            .await
            .map_err(|error| io_error("read entry type", error))?;
        entries.push(json!({
            "name":entry.file_name().to_string_lossy(),
            "kind":if kind.is_dir() {"directory"} else if kind.is_symlink() {"symlink"} else {"file"}
        }));
    }
    entries.sort_by(|left, right| left["name"].as_str().cmp(&right["name"].as_str()));
    Ok(ToolOutput::success(
        json!({"entries":entries,"truncated":truncated}).to_string(),
    ))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CommandArgs {
    command: String,
}

async fn run_command(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: CommandArgs = decode(input)?;
    if args.command.trim().is_empty() {
        return Err(Error::new("tool_arguments", "command must not be empty"));
    }
    let (program, arguments) = shell_command(&args.command);
    let mut bounded = context.clone();
    bounded.max_output_bytes = context.max_output_bytes / 2;
    let output = crate::process::run_process_with_env(
        &program,
        &arguments,
        &context.workspace,
        None,
        &[],
        &bounded,
    )
    .await?;
    let is_error = !output.success;
    let content = serde_json::to_string(&output)
        .map_err(|_| Error::new("tool_encode", "could not encode command result"))?;
    Ok(ToolOutput { content, is_error })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct HttpArgs {
    url: String,
    method: Option<String>,
    body: Option<String>,
}

async fn http_request(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: HttpArgs = decode(input)?;
    let url = reqwest::Url::parse(&args.url)
        .map_err(|_| Error::new("tool_arguments", "invalid HTTP URL"))?;
    if !matches!(url.scheme(), "http" | "https")
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err(Error::new(
            "tool_arguments",
            "use an HTTP(S) URL without embedded credentials",
        ));
    }
    let method = args.method.as_deref().unwrap_or("GET");
    if !matches!(method, "GET" | "POST" | "PUT" | "PATCH" | "DELETE" | "HEAD") {
        return Err(Error::new("tool_arguments", "unsupported HTTP method"));
    }
    let method = reqwest::Method::from_bytes(method.as_bytes())
        .map_err(|_| Error::new("tool_arguments", "invalid HTTP method"))?;
    let client = reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(context.timeout)
        .build()
        .map_err(|_| Error::new("http_client", "could not create tool HTTP client"))?;
    let mut request = client.request(method, url);
    if let Some(body) = args.body {
        request = request.body(body);
    }
    let response = request
        .send()
        .await
        .map_err(|_| Error::new("tool_http", "HTTP tool request failed"))?;
    let status = response.status().as_u16();
    let mut stream = response.bytes_stream();
    let mut bytes = Vec::new();
    let limit = context.max_output_bytes.saturating_sub(256) / 2;
    let mut truncated = false;
    while let Some(chunk) = stream.next().await {
        let chunk = chunk.map_err(|_| Error::new("tool_http", "HTTP response was interrupted"))?;
        let remaining = limit.saturating_sub(bytes.len());
        bytes.extend_from_slice(&chunk[..chunk.len().min(remaining)]);
        if chunk.len() > remaining {
            truncated = true;
            break;
        }
    }
    Ok(ToolOutput {
        content:
            json!({"status":status,"body":String::from_utf8_lossy(&bytes),"truncated":truncated})
                .to_string(),
        is_error: status >= 400,
    })
}

fn canonical_new_path(path: &Path) -> Result<PathBuf> {
    let mut missing = Vec::new();
    let mut ancestor = path;
    while !ancestor.exists() {
        let name = ancestor
            .file_name()
            .ok_or_else(|| Error::new("path_denied", "invalid new file path"))?;
        missing.push(name.to_owned());
        ancestor = ancestor
            .parent()
            .ok_or_else(|| Error::new("path_denied", "new path has no existing ancestor"))?;
    }
    let mut resolved = ancestor
        .canonicalize()
        .map_err(|error| io_error("resolve parent directory", error))?;
    for name in missing.into_iter().rev() {
        resolved.push(name);
    }
    Ok(resolved)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn file_tools_write_read_and_require_an_unambiguous_edit() {
        let directory = tempfile::tempdir().unwrap();
        let context = ToolContext::new(directory.path(), CancellationToken::new()).unwrap();
        let mut tools = ToolRegistry::new();
        tools.register_builtins().unwrap();
        tools
            .execute(
                "write_file",
                "a",
                r#"{"path":"sub/file.txt","content":"hello world"}"#,
                &context,
            )
            .await
            .unwrap();
        tools
            .execute(
                "edit_file",
                "b",
                r#"{"path":"sub/file.txt","old_text":"world","new_text":"Rust"}"#,
                &context,
            )
            .await
            .unwrap();
        let result = tools
            .execute("read_file", "c", r#"{"path":"sub/file.txt"}"#, &context)
            .await
            .unwrap();
        assert_eq!(result.content, "hello Rust");
        assert!(
            tools
                .execute(
                    "edit_file",
                    "d",
                    r#"{"path":"sub/file.txt","old_text":"absent","new_text":"x"}"#,
                    &context
                )
                .await
                .is_err()
        );
        assert!(
            tools
                .execute(
                    "write_file",
                    "e",
                    r#"{"path":"../escape.txt","content":"x"}"#,
                    &context
                )
                .await
                .is_err()
        );
    }

    #[tokio::test]
    async fn command_has_exit_status_and_bounded_output() {
        let directory = tempfile::tempdir().unwrap();
        let context = ToolContext::new(directory.path(), CancellationToken::new()).unwrap();
        let mut tools = ToolRegistry::new();
        tools.register_builtins().unwrap();
        let result = tools
            .execute(
                "run_command",
                "a",
                r#"{"command":"echo ce-process-ok"}"#,
                &context,
            )
            .await
            .unwrap();
        let output: Value = serde_json::from_str(&result.content).unwrap();
        assert_eq!(output["exit_code"], 0);
        assert!(output["stdout"].as_str().unwrap().contains("ce-process-ok"));
    }
}
