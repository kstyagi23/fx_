use crate::{io_error, process::shell_command, store::atomic_write, write_scope::FileWrites};
use futures_util::StreamExt;
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::{Deserialize, Serialize};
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
            joined.canonicalize().map_err(|error| {
                if error.kind() == std::io::ErrorKind::NotFound {
                    Error::new(
                        "io",
                        "file not found. Use the fallback path if the user provided one.",
                    )
                } else {
                    io_error("resolve tool path", error)
                }
            })?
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

pub(crate) fn json_tool_output(
    value: &impl Serialize,
    is_error: bool,
    limit: usize,
) -> Result<ToolOutput> {
    struct BoundedWriter {
        bytes: Vec<u8>,
        limit: usize,
    }
    impl std::io::Write for BoundedWriter {
        fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
            if bytes.len() > self.limit.saturating_sub(self.bytes.len()) {
                return Err(std::io::Error::new(
                    std::io::ErrorKind::FileTooLarge,
                    "tool output limit",
                ));
            }
            self.bytes.extend_from_slice(bytes);
            Ok(bytes.len())
        }

        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
    let mut writer = BoundedWriter {
        bytes: Vec::new(),
        limit,
    };
    serde_json::to_writer(&mut writer, value).map_err(|_| {
        Error::new(
            "tool_output_limit",
            "JSON tool result exceeds its byte limit",
        )
    })?;
    let content = String::from_utf8(writer.bytes)
        .map_err(|_| Error::new("tool_output", "tool result is not UTF-8"))?;
    Ok(ToolOutput { content, is_error })
}

pub trait Tool: Send + Sync {
    fn definition(&self) -> ToolDefinition;
    /// Require unambiguous keys and lossless decimal conversion when the
    /// registry receives the original JSON argument string.
    fn strict_json_arguments(&self) -> bool {
        false
    }
    fn execute<'a>(&'a self, id: &'a str, input: Value, context: &'a ToolContext)
    -> ToolFuture<'a>;
}

#[derive(Default, Clone)]
pub struct ToolRegistry {
    tools: BTreeMap<String, Arc<dyn Tool>>,
    pub(crate) file_writes: FileWrites,
}

impl ToolRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    /// Start an empty registry with exact paths for native file mutations.
    /// Register built-ins and retain the desired subset as usual. This mode
    /// omits the command and HTTP built-ins. Custom tools remain host code.
    pub fn with_write_paths(context: &ToolContext, paths: &[String]) -> Result<Self> {
        Ok(Self {
            tools: BTreeMap::new(),
            file_writes: FileWrites::restricted(context, paths)?,
        })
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
        self.install_builtins(
            crate::calculate::Calculate::Full,
            crate::contract::TaskCheck::Full,
        )
    }

    /// Same native capabilities, with a compact calculator and acceptance checks.
    pub fn register_slm_builtins(&mut self) -> Result<()> {
        self.install_builtins(
            crate::calculate::Calculate::Compact,
            crate::contract::TaskCheck::Compact,
        )
    }

    /// Include row-selection arguments in the compact calculator schema.
    /// This changes the model's catalog only; the tool permissions are identical.
    pub fn register_slm_builtins_with_rows(&mut self) -> Result<()> {
        self.install_builtins(
            crate::calculate::Calculate::CompactRows,
            crate::contract::TaskCheck::Compact,
        )
    }

    fn install_builtins(
        &mut self,
        calculator: crate::calculate::Calculate,
        check: crate::contract::TaskCheck,
    ) -> Result<()> {
        let slm = !matches!(calculator, crate::calculate::Calculate::Full);
        for kind in BuiltinKind::ALL {
            if self.file_writes.binding().is_some()
                && matches!(kind, BuiltinKind::RunCommand | BuiltinKind::HttpRequest)
            {
                continue;
            }
            self.register(Builtin {
                kind,
                slm,
                file_writes: self.file_writes.clone(),
            })?;
        }
        crate::file_tools::install(self)?;
        self.register(calculator)?;
        self.register(check)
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
            if receipt["status"] == "pending" {
                return Err(Error::new(
                    "task_verification",
                    "publication requires completed checks; the final reply check is pending",
                ));
            }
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
        let input: Value = if tool.strict_json_arguments() {
            crate::calculate::checked_json(arguments.as_bytes(), "tool_arguments")?
        } else {
            serde_json::from_str(arguments)
                .map_err(|_| Error::new("tool_arguments", "tool arguments must be valid JSON"))?
        };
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
    slm: bool,
    file_writes: FileWrites,
}

pub fn builtin_definitions() -> Vec<ToolDefinition> {
    BuiltinKind::ALL
        .iter()
        .map(|&kind| {
            Builtin {
                kind,
                slm: false,
                file_writes: FileWrites::default(),
            }
            .definition()
        })
        .chain(crate::file_tools::definitions())
        .chain([crate::calculate::Calculate::Full.definition()])
        .chain([crate::contract::TaskCheck::Full.definition()])
        .collect()
}

/// Optional additions and documentation updates preserve old tool contracts.
/// Required arguments, write authority and replay semantics may not change.
pub fn compatible_tool(saved: &ToolDefinition, current: &ToolDefinition) -> bool {
    saved.name == current.name
        && saved.writes == current.writes
        && saved.idempotent == current.idempotent
        && saved.input_schema["x-mue-capability-id"] == current.input_schema["x-mue-capability-id"]
        && saved.input_schema["required"] == current.input_schema["required"]
        && saved.input_schema["type"] == current.input_schema["type"]
        && saved.input_schema["additionalProperties"]
            == current.input_schema["additionalProperties"]
        && (saved.input_schema == current.input_schema
            || saved.input_schema["properties"]
                .as_object()
                .is_some_and(|properties| {
                    properties.iter().all(|(name, schema)| {
                        current.input_schema["properties"]
                            .get(name)
                            .is_some_and(|now| {
                                schema == now
                                    || saved.input_schema.get("x-mue-capability-id").is_none()
                                        && same_argument_schema(schema, now)
                            })
                    })
                }))
}

// Compare only the immediate argument annotation. A field named "description"
// inside a nested object, enum or literal is part of the argument contract.
fn same_argument_schema(saved: &Value, current: &Value) -> bool {
    let (Some(saved), Some(current)) = (saved.as_object(), current.as_object()) else {
        return false;
    };
    let without_help = |(name, _): &(&String, &Value)| name.as_str() != "description";
    saved
        .iter()
        .filter(without_help)
        .eq(current.iter().filter(without_help))
}

impl Tool for Builtin {
    fn strict_json_arguments(&self) -> bool {
        matches!(self.kind, BuiltinKind::WriteFile | BuiltinKind::EditFile)
            && self.file_writes.binding().is_some()
    }

    fn definition(&self) -> ToolDefinition {
        let (name, description, properties, required, idempotent, writes) = match self.kind {
            BuiltinKind::ReadFile => (
                "read_file",
                "Read a UTF-8 workspace file. For previews set max_lines. Resume a page at the returned byte offset.",
                json!({"path":{"type":"string"},"offset":{"type":"integer","minimum":0},"max_bytes":{"type":"integer","minimum":1},"max_lines":{"type":"integer","minimum":1,"description":"Number of lines to read. Use 1 for just the first line."}}),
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
        let mut input_schema = json!({"type":"object","properties":properties,"required":required,"additionalProperties":false});
        if matches!(self.kind, BuiltinKind::WriteFile | BuiltinKind::EditFile) {
            self.file_writes.describe(&mut input_schema);
        }
        ToolDefinition {
            name: name.into(),
            description: description.into(),
            input_schema,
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
                        BuiltinKind::WriteFile => write_file(input, context, self.slm, &self.file_writes).await,
                        BuiltinKind::EditFile => edit_file(input, context, self.slm, &self.file_writes).await,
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
    max_lines: Option<usize>,
}

async fn read_file(input: Value, context: &ToolContext) -> Result<ToolOutput> {
    let args: ReadArgs = decode(input)?;
    let path = context.resolve(&args.path, false)?;
    let limit = args
        .max_bytes
        .unwrap_or(context.max_output_bytes)
        .min(context.max_output_bytes.saturating_sub(FILE_NOTICE_RESERVE));
    if limit == 0 || args.max_lines == Some(0) {
        return Err(Error::new(
            "tool_arguments",
            "max_bytes and max_lines must be positive",
        ));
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
    let mut end = limit.min(bytes.len());
    if let Some(lines) = args.max_lines
        && let Some((index, _)) = bytes[..end]
            .iter()
            .enumerate()
            .filter(|(_, byte)| **byte == b'\n')
            .nth(lines - 1)
    {
        end = index + 1;
    }
    // Page boundaries must never replace half of a codepoint or skip its bytes
    // on the next read. A requested page too small to make progress is an error.
    let mut text = match std::str::from_utf8(&bytes[..end]) {
        Ok(text) => text.to_owned(),
        Err(err) if err.error_len().is_none() && bytes.len() > end => {
            end = err.valid_up_to();
            if end == 0 {
                return Err(Error::new(
                    "tool_arguments",
                    "increase max_bytes to fit a UTF-8 character",
                ));
            }
            String::from_utf8_lossy(&bytes[..end]).into_owned()
        }
        Err(_) => {
            return Err(Error::new(
                "file_encoding",
                "read_file requires UTF-8 text and a byte offset at a character boundary",
            ));
        }
    };
    if end < bytes.len() {
        text.push_str(&format!(
            "\n[truncated; continue with offset {}]",
            args.offset.saturating_add(end as u64)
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

/// The receipt describes the bytes actually written. A diagnostic is advisory:
/// users can deliberately create invalid fixtures, and a completed write must
/// never be reported as an unsuccessful effect that could be retried.
fn write_receipt(
    path: &Path,
    content: &str,
    mut receipt: Value,
    slm: bool,
    limit: usize,
) -> ToolOutput {
    if slm
        && path
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("json"))
    {
        let data = content.strip_prefix('\u{feff}').unwrap_or(content);
        if crate::calculate::checked_json(data.as_bytes(), "artifact_json").is_err() {
            let saved = receipt.to_string();
            receipt["warning"] = json!(
                "Saved, but failed strict JSON validation. If JSON was requested, correct the file. Use complete values, unique keys and precise numbers. No placeholders."
            );
            let with_warning = receipt.to_string();
            return ToolOutput::success(if with_warning.len() <= limit {
                with_warning
            } else {
                saved
            });
        }
    }
    ToolOutput::success(receipt.to_string())
}

async fn write_file(
    input: Value,
    context: &ToolContext,
    slm: bool,
    writes: &FileWrites,
) -> Result<ToolOutput> {
    let args: WriteArgs = decode(input)?;
    if args.content.len() > MAX_TOOL_INPUT_BYTES {
        return Err(Error::new("tool_input_limit", "file content is too large"));
    }
    let path = writes.resolve(context, &args.path, true)?;
    let limit = context.max_output_bytes;
    tokio::task::spawn_blocking(move || {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)
                .map_err(|error| io_error("create file directory", error))?;
        }
        atomic_write(&path, args.content.as_bytes())?;
        Ok(write_receipt(
            &path,
            &args.content,
            json!({"written_bytes":args.content.len()}),
            slm,
            limit,
        ))
    })
    .await
    .map_err(|_| Error::new("tool_worker", "file worker failed"))?
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct EditArgs {
    path: String,
    old_text: String,
    new_text: String,
}

async fn edit_file(
    input: Value,
    context: &ToolContext,
    slm: bool,
    writes: &FileWrites,
) -> Result<ToolOutput> {
    let args: EditArgs = decode(input)?;
    if args.old_text.is_empty() {
        return Err(Error::new("tool_arguments", "old_text must not be empty"));
    }
    if args.old_text == args.new_text {
        return Err(Error::new(
            "edit_no_change",
            "old_text and new_text are identical. No edit was made.",
        ));
    }
    let path = writes.resolve(context, &args.path, false)?;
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
    let mut content = String::from_utf8(bytes)
        .map_err(|_| Error::new("file_encoding", "edit requires a UTF-8 file"))?;
    // match_indices skips overlapping occurrences. The first and last match
    // must start at the same byte for this replacement to be unambiguous.
    let Some(start) = content
        .find(&args.old_text)
        .filter(|&first| content.rfind(&args.old_text) == Some(first))
    else {
        return Err(Error::new("edit_match", "old_text must match exactly once"));
    };
    if content.len() - args.old_text.len() + args.new_text.len() > MAX_TOOL_INPUT_BYTES {
        return Err(Error::new(
            "tool_input_limit",
            "edited file exceeds the byte limit",
        ));
    }
    content.replace_range(start..start + args.old_text.len(), &args.new_text);
    let limit = context.max_output_bytes;
    tokio::task::spawn_blocking(move || {
        atomic_write(&path, content.as_bytes())?;
        Ok(write_receipt(
            &path,
            &content,
            json!({"replacements":1}),
            slm,
            limit,
        ))
    })
    .await
    .map_err(|_| Error::new("tool_worker", "edit worker failed"))?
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
    let mut remaining = context.max_output_bytes.saturating_sub(64);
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
        let item = json!({
            "name":entry.file_name().to_string_lossy(),
            "kind":if kind.is_dir() {"directory"} else if kind.is_symlink() {"symlink"} else {"file"}
        });
        let size = item.to_string().len() + 1;
        if size > remaining {
            truncated = true;
            break;
        }
        remaining -= size;
        entries.push(item);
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

    #[test]
    fn saved_calculator_keeps_its_argument_contract_across_guidance_updates() {
        let current = crate::calculate::Calculate::CompactRows.definition();
        let mut saved = crate::calculate::Calculate::Compact.definition();
        assert!(saved.input_schema["properties"].get("filter").is_none());
        assert_eq!(
            current.input_schema["properties"]["filter"]["type"],
            "object"
        );
        assert_eq!(
            current.input_schema["properties"]["unique_by"]["type"],
            "string"
        );
        assert!(compatible_tool(&saved, &current));
        assert!(!compatible_tool(&current, &saved));
        for field in ["type", "enum", "pattern"] {
            let mut changed = current.clone();
            changed.input_schema["properties"]["expression"][field] = json!("different");
            assert!(!compatible_tool(&saved, &changed));
        }
        let mut changed = current.clone();
        changed.writes = true;
        assert!(!compatible_tool(&saved, &changed));
        changed = current.clone();
        changed.input_schema["required"] = json!(["expression", "path"]);
        assert!(!compatible_tool(&saved, &changed));
        let mut external = current.clone();
        external.input_schema["x-mue-capability-id"] = json!("source");
        assert!(!compatible_tool(&saved, &external));
        saved.input_schema["x-mue-capability-id"] = json!("source");
        assert!(!compatible_tool(&saved, &external));
        assert!(!same_argument_schema(
            &json!({"properties":{"description":{"type":"string"}}}),
            &json!({"properties":{"description":{"type":"integer"}}})
        ));
    }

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
    async fn json_diagnostics_preserve_written_bytes_and_successful_receipts() {
        let directory = tempfile::tempdir().unwrap();
        let mut context = ToolContext::new(directory.path(), CancellationToken::new()).unwrap();
        let mut tools = ToolRegistry::new();
        tools.register_slm_builtins().unwrap();
        for (path, text, warn) in [
            ("table.JSON", r#"{"field":[12,...]}"#, true),
            ("table.json", r#"{"field":1,"field":2}"#, true),
            ("table.json", r#"{"field":1.0000000000000001}"#, true),
            ("table.txt", "a b ...", false),
            ("table.json", "\u{feff}{\"field\":12}", false),
        ] {
            let args = json!({"path":path,"content":text});
            let result = tools
                .execute("write_file", "write", &args.to_string(), &context)
                .await
                .unwrap();
            assert!(!result.is_error);
            let receipt: Value = serde_json::from_str(&result.content).unwrap();
            assert_eq!(receipt["written_bytes"], text.len());
            assert_eq!(receipt["warning"].is_string(), warn);
            assert!(!result.content.contains("field"));
            assert_eq!(
                std::fs::read(directory.path().join(path)).unwrap(),
                text.as_bytes()
            );
        }
        let args = json!({"path":"table.json","old_text":"12","new_text":"..."});
        let edit = tools
            .execute("edit_file", "edit", &args.to_string(), &context)
            .await
            .unwrap();
        assert!(!edit.is_error);
        let result: Value = serde_json::from_str(&edit.content).unwrap();
        assert_eq!(result["replacements"], 1);
        assert!(result["warning"].is_string());
        let args = json!({"path":"table.json","content":"..."});
        let writes = FileWrites::default();
        let ordinary = write_file(args.clone(), &context, false, &writes)
            .await
            .unwrap();
        assert_eq!(ordinary.content, r#"{"written_bytes":3}"#);
        context.max_output_bytes = 32;
        let short = write_file(args, &context, true, &writes).await.unwrap();
        assert_eq!(short.content, ordinary.content);
    }

    #[tokio::test]
    async fn overlapping_edit_matches_are_ambiguous() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), CancellationToken::new()).unwrap();
        let path = dir.path().join("record");
        std::fs::write(&path, "id=λλλ").unwrap();
        let args = json!({"path":"record","old_text":"λλ","new_text":"x"});
        assert_eq!(
            edit_file(args, &context, false, &FileWrites::default())
                .await
                .unwrap_err()
                .code,
            "edit_match"
        );
        assert_eq!(std::fs::read_to_string(path).unwrap(), "id=λλλ");
    }

    #[tokio::test]
    async fn identical_replacement_does_not_rewrite_a_file() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), CancellationToken::new()).unwrap();
        let path = dir.path().join("setting");
        std::fs::write(&path, "color=red\n").unwrap();
        let file = std::fs::OpenOptions::new().write(true).open(&path).unwrap();
        file.set_modified(std::time::UNIX_EPOCH + Duration::from_secs(1_000_000_000))
            .unwrap();
        drop(file);
        let modified = path.metadata().unwrap().modified().unwrap();
        let args = json!({"path":"setting","old_text":"red","new_text":"red"});
        assert_eq!(
            edit_file(args, &context, false, &FileWrites::default())
                .await
                .unwrap_err()
                .code,
            "edit_no_change"
        );
        assert_eq!(path.metadata().unwrap().modified().unwrap(), modified);
        assert_eq!(std::fs::read_to_string(path).unwrap(), "color=red\n");
    }

    #[tokio::test]
    async fn file_pages_preserve_crlf_and_split_unicode_without_losing_bytes() {
        let directory = tempfile::tempdir().unwrap();
        let context = ToolContext::new(directory.path(), CancellationToken::new()).unwrap();
        std::fs::write(directory.path().join("sample"), "x\r\ny🍏z").unwrap();
        for (input, expected) in [
            (
                json!({"path":"sample","max_lines":1}),
                "x\r\n\n[truncated; continue with offset 3]",
            ),
            (
                json!({"path":"sample","offset":3,"max_bytes":3}),
                "y\n[truncated; continue with offset 4]",
            ),
            (json!({"path":"sample","offset":4,"max_lines":2}), "🍏z"),
        ] {
            assert_eq!(read_file(input, &context).await.unwrap().content, expected);
        }
        for input in [
            json!({"path":"sample","offset":4,"max_bytes":1}),
            json!({"path":"sample","offset":5}),
            json!({"path":"sample","max_lines":0}),
        ] {
            assert!(read_file(input, &context).await.is_err());
        }
    }

    #[tokio::test]
    async fn directory_respects_small_byte_budgets_and_still_returns_json() {
        let directory = tempfile::tempdir().unwrap();
        let mut context = ToolContext::new(directory.path(), CancellationToken::new()).unwrap();
        context.max_output_bytes = 160;
        for i in 0..12 {
            std::fs::write(directory.path().join(format!("file_{i}")), "").unwrap();
        }
        let result = list_directory(json!({}), &context).await.unwrap();
        assert!(result.content.len() <= context.max_output_bytes);
        let page: Value = serde_json::from_str(&result.content).unwrap();
        assert_eq!(page["truncated"], true);
        assert!(!page["entries"].as_array().unwrap().is_empty());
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
