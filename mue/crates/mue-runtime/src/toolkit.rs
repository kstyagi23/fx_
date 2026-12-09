use crate::{Tool, ToolContext, io_error, process::run_process, tools::ToolFuture};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{io::Read, path::Path};

const TOOLKIT_VERSION: u32 = 1;
const MAX_MANIFEST_BYTES: usize = 1024 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ToolkitManifest {
    pub version: u32,
    pub name: String,
    pub command: String,
    #[serde(default)]
    pub args: Vec<String>,
    pub tools: Vec<ToolDefinition>,
}

impl ToolkitManifest {
    pub fn install(path: &Path, registry: &mut crate::ToolRegistry) -> Result<()> {
        let canonical = path
            .canonicalize()
            .map_err(|error| io_error("open toolkit manifest", error))?;
        let parent = canonical
            .parent()
            .ok_or_else(|| Error::new("toolkit_manifest", "manifest needs a parent directory"))?;
        let mut bytes = Vec::new();
        std::fs::File::open(&canonical)
            .map_err(|error| io_error("open toolkit", error))?
            .take(MAX_MANIFEST_BYTES as u64 + 1)
            .read_to_end(&mut bytes)
            .map_err(|error| io_error("read toolkit", error))?;
        if bytes.len() > MAX_MANIFEST_BYTES {
            return Err(Error::new(
                "toolkit_manifest",
                "toolkit manifest is too large",
            ));
        }
        let manifest: Self = serde_json::from_slice(&bytes)
            .map_err(|_| Error::new("toolkit_manifest", "invalid toolkit manifest"))?;
        if manifest.version != TOOLKIT_VERSION
            || manifest.command.is_empty()
            || manifest.tools.len() > 128
        {
            return Err(Error::new(
                "toolkit_manifest",
                "unsupported version or invalid toolkit command",
            ));
        }
        let mut command = expand_argument(&manifest.command, parent);
        if Path::new(&command).is_relative() && (command.contains('/') || command.contains('\\')) {
            command = parent.join(command).to_string_lossy().into_owned();
        }
        let args: Vec<_> = manifest
            .args
            .iter()
            .map(|arg| expand_argument(arg, parent))
            .collect();
        for definition in manifest.tools {
            registry.register(CommandTool {
                command: command.clone(),
                args: args.clone(),
                definition,
            })?;
        }
        Ok(())
    }
}

struct CommandTool {
    command: String,
    args: Vec<String>,
    definition: ToolDefinition,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ToolkitResponse {
    version: u32,
    id: String,
    #[serde(default, deserialize_with = "present_result")]
    result: Option<Value>,
    error: Option<String>,
}

fn present_result<'de, D: serde::Deserializer<'de>>(
    deserializer: D,
) -> std::result::Result<Option<Value>, D::Error> {
    Value::deserialize(deserializer).map(Some)
}

impl Tool for CommandTool {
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
            let mut request = serde_json::to_vec(&json!({
                "version":TOOLKIT_VERSION, "id":id, "tool":self.definition.name,
                "input":input, "context":{"workspace":context.workspace.as_ref()}
            }))
            .map_err(|_| Error::new("toolkit_request", "could not encode toolkit request"))?;
            request.push(b'\n');
            let output = run_process(
                &self.command,
                &self.args,
                &context.workspace,
                Some(request),
                context.max_output_bytes,
                context.timeout,
                &context.cancel,
            )
            .await?;
            if !output.success {
                return Err(Error::new(
                    "toolkit_exit",
                    format!(
                        "toolkit exited with {:?}: {}",
                        output.exit_code,
                        output.stderr.trim()
                    ),
                ));
            }
            let response: ToolkitResponse = serde_json::from_str(&output.stdout).map_err(|_| {
                Error::new("toolkit_protocol", "toolkit returned invalid protocol JSON")
            })?;
            if response.version != TOOLKIT_VERSION || response.id != id {
                return Err(Error::new(
                    "toolkit_protocol",
                    "toolkit response version or identity does not match",
                ));
            }
            match (response.result, response.error) {
                (Some(result), None) => Ok(ToolOutput::success(match result {
                    Value::String(text) => text,
                    value => value.to_string(),
                })),
                (None, Some(error)) => Ok(ToolOutput::failure(error)),
                _ => Err(Error::new(
                    "toolkit_protocol",
                    "toolkit must return exactly one result or error",
                )),
            }
        })
    }
}

fn expand_argument(argument: &str, directory: &Path) -> String {
    if let Some(suffix) = argument
        .strip_prefix("{toolkit_dir}/")
        .or_else(|| argument.strip_prefix("{toolkit_dir}\\"))
    {
        return directory.join(suffix).to_string_lossy().into_owned();
    }
    argument.replace("{toolkit_dir}", &directory.to_string_lossy())
}
