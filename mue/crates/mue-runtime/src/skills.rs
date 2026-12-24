//! Opt-in, bounded Agent Skills discovery and progressive disclosure.

use crate::{Tool, ToolContext, ToolFuture, ToolRegistry, io_error, tools::json_tool_output};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    io::Read,
    path::{Component, Path, PathBuf},
    sync::Arc,
};
use tokio::io::{AsyncReadExt, AsyncSeekExt};

const MAX_ROOTS: usize = 64;
const MAX_SKILLS: usize = 64;
const MAX_SKILL_BYTES: usize = 32 * 1024;
const MAX_CATALOG_BYTES: usize = 12 * 1024;
const MAX_DIRECTORIES: usize = 1024;
const MAX_ENTRIES: usize = 4096;
const MAX_DEPTH: usize = 4;
const MAX_RESOURCES: usize = 200;
const MAX_DIAGNOSTICS: usize = 256;

#[derive(Debug, Clone, Serialize)]
pub struct SkillInfo {
    pub name: String,
    pub description: String,
    pub directory: PathBuf,
}

#[derive(Debug, Clone, Serialize)]
pub struct SkillDiagnostic {
    pub path: PathBuf,
    pub message: String,
}

#[derive(Debug, Default, Clone)]
pub struct SkillCatalog {
    skills: BTreeMap<String, SkillInfo>,
    diagnostics: Vec<SkillDiagnostic>,
}

#[derive(Deserialize)]
#[serde(rename_all = "kebab-case")]
struct Frontmatter {
    name: String,
    description: String,
    license: Option<String>,
    compatibility: Option<String>,
    #[serde(default)]
    metadata: BTreeMap<String, String>,
    allowed_tools: Option<String>,
    #[serde(default)]
    disable_model_invocation: bool,
    #[serde(flatten)]
    extra: BTreeMap<String, Value>,
}

#[derive(Default)]
struct ScanBudget {
    directories: usize,
    entries: usize,
}

impl SkillCatalog {
    /// Lower-priority roots come first; later roots override matching names.
    /// Missing roots are normal. Malformed skills are reported and skipped.
    pub fn discover(roots: &[PathBuf]) -> Result<Self> {
        if roots.len() > MAX_ROOTS {
            return Err(Error::new("skill_limit", "too many skill roots"));
        }
        let mut catalog = Self::default();
        let mut budget = ScanBudget::default();
        for root in roots {
            let root = match root.canonicalize() {
                Ok(root) if root.is_dir() => root,
                Ok(_) => {
                    catalog.warn(root, "skill root is not a directory");
                    continue;
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => continue,
                Err(_) => {
                    catalog.warn(root, "could not open skill root");
                    continue;
                }
            };
            catalog.scan(&root, 0, &mut budget);
        }
        Ok(catalog)
    }

    /// Conventional user roots, followed by project roots up to the Git root.
    /// Hosts must explicitly opt in before calling this method.
    pub fn conventional_roots(workspace: &Path) -> Vec<PathBuf> {
        let mut roots = Vec::new();
        let home = if cfg!(windows) {
            std::env::var_os("USERPROFILE")
        } else {
            std::env::var_os("HOME")
        };
        if let Some(home) = home.filter(|home| !home.is_empty()) {
            let home = PathBuf::from(home);
            roots.push(home.join(".agents/skills"));
            roots.push(home.join(".mue/skills"));
        }
        let mut directories = vec![workspace.to_owned()];
        if !workspace.join(".git").exists() {
            for ancestor in workspace.ancestors().skip(1).take(15) {
                directories.push(ancestor.to_owned());
                if ancestor.join(".git").exists() {
                    break;
                }
            }
            if !directories.iter().any(|path| path.join(".git").exists()) {
                directories.truncate(1);
            }
        }
        for directory in directories.into_iter().rev() {
            roots.push(directory.join(".agents/skills"));
            roots.push(directory.join(".mue/skills"));
        }
        roots
    }

    pub fn skills(&self) -> Vec<SkillInfo> {
        self.skills.values().cloned().collect()
    }

    pub fn diagnostics(&self) -> &[SkillDiagnostic] {
        &self.diagnostics
    }

    /// Only metadata is disclosed in tool contracts. Bodies load on demand.
    pub fn install(&self, registry: &mut ToolRegistry) -> Result<()> {
        if self.skills.is_empty() {
            return Ok(());
        }
        let catalog = Arc::new(self.clone());
        let mut staged = registry.clone();
        staged.register(SkillTool {
            catalog: catalog.clone(),
            resource: false,
        })?;
        staged.register(SkillTool {
            catalog,
            resource: true,
        })?;
        if staged.definitions().len() > 128 {
            return Err(Error::new(
                "skill_limit",
                "installed tools exceed the engine limit",
            ));
        }
        *registry = staged;
        Ok(())
    }

    fn warn(&mut self, path: &Path, message: &str) {
        if self.diagnostics.len() < MAX_DIAGNOSTICS {
            self.diagnostics.push(SkillDiagnostic {
                path: path.to_owned(),
                message: message.into(),
            });
        }
    }

    fn scan(&mut self, directory: &Path, depth: usize, budget: &mut ScanBudget) {
        if budget.directories >= MAX_DIRECTORIES || budget.entries >= MAX_ENTRIES {
            self.warn(directory, "skill discovery reached its scan limit");
            return;
        }
        budget.directories += 1;
        let path = directory.join("SKILL.md");
        if path.symlink_metadata().is_ok() {
            self.add(directory, &path);
            return;
        }
        if depth >= MAX_DEPTH {
            return;
        }
        let entries = match std::fs::read_dir(directory) {
            Ok(entries) => entries,
            Err(_) => {
                self.warn(directory, "could not list skill directory");
                return;
            }
        };
        let mut children = Vec::new();
        for entry in entries {
            if budget.entries >= MAX_ENTRIES {
                self.warn(directory, "skill discovery reached its entry limit");
                break;
            }
            budget.entries += 1;
            let Ok(entry) = entry else { continue };
            if matches!(
                entry.file_name().to_str(),
                Some(".git" | "node_modules" | "target")
            ) {
                continue;
            }
            if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
                children.push(entry.path());
            }
        }
        children.sort();
        for child in children {
            self.scan(&child, depth + 1, budget);
        }
    }

    fn add(&mut self, directory: &Path, path: &Path) {
        let loaded = (|| {
            let metadata = path.symlink_metadata()?;
            if !metadata.file_type().is_file() {
                return Err(std::io::Error::other("not a regular SKILL.md"));
            }
            let mut text = String::new();
            std::fs::File::open(path)?
                .take(MAX_SKILL_BYTES as u64 + 1)
                .read_to_string(&mut text)?;
            Ok(text)
        })();
        let text = match loaded {
            Ok(text) if text.len() <= MAX_SKILL_BYTES => text,
            _ => {
                self.warn(
                    path,
                    "SKILL.md must be a regular UTF-8 file of at most 32 KiB",
                );
                return;
            }
        };
        let (metadata, _) = match parse_skill(&text) {
            Ok(parsed) => parsed,
            Err(error) => {
                self.warn(path, &error.message);
                return;
            }
        };
        if metadata.disable_model_invocation {
            self.skills.remove(&metadata.name);
            self.warn(path, "model invocation is disabled; skill omitted");
            return;
        }
        if directory.file_name().and_then(|name| name.to_str()) != Some(&metadata.name) {
            self.warn(path, "skill name differs from its directory name");
        }
        if !metadata.extra.is_empty() {
            self.warn(path, "unsupported frontmatter fields are ignored");
        }
        let info = SkillInfo {
            name: metadata.name,
            description: metadata.description,
            directory: directory.to_owned(),
        };
        let previous = self.skills.insert(info.name.clone(), info.clone());
        let bytes = serde_json::to_vec(&self.skills()).map_or(usize::MAX, |json| json.len());
        if self.skills.len() > MAX_SKILLS || bytes > MAX_CATALOG_BYTES {
            self.skills.remove(&info.name);
            if let Some(previous) = previous {
                self.skills.insert(previous.name.clone(), previous);
            }
            self.warn(
                path,
                "skill omitted because the catalog budget is exhausted",
            );
        } else if previous.is_some() {
            self.warn(path, "skill overrides an earlier skill with the same name");
        }
    }
}

fn parse_skill(text: &str) -> Result<(Frontmatter, &str)> {
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    let first = text
        .find('\n')
        .ok_or_else(|| Error::new("skill_format", "missing YAML frontmatter"))?;
    if text[..first].trim_end_matches('\r') != "---" {
        return Err(Error::new(
            "skill_format",
            "SKILL.md must start with YAML frontmatter",
        ));
    }
    let rest = &text[first + 1..];
    let mut offset = 0;
    let mut closing = None;
    for line in rest.split_inclusive('\n') {
        if line.trim_end_matches(['\r', '\n']) == "---" {
            closing = Some((offset, offset + line.len()));
            break;
        }
        offset += line.len();
    }
    let (end, body) =
        closing.ok_or_else(|| Error::new("skill_format", "unterminated YAML frontmatter"))?;
    let options = serde_saphyr::options! {
        budget: serde_saphyr::budget! {
            max_depth: 16,
            max_documents: 1,
            max_nodes: 2048,
            max_events: 4096,
            max_aliases: 64,
            max_anchors: 64,
            max_total_scalar_bytes: MAX_SKILL_BYTES,
        },
        duplicate_keys: serde_saphyr::DuplicateKeyPolicy::Error,
        reject_unsupported_tags: true,
        with_snippet: false,
    };
    let metadata: Frontmatter = serde_saphyr::from_str_with_options(&rest[..end], options)
        .map_err(|_| {
            Error::new(
                "skill_format",
                "invalid YAML frontmatter or required fields",
            )
        })?;
    if metadata.name.is_empty()
        || metadata.name.chars().count() > 64
        || metadata.name.starts_with('-')
        || metadata.name.ends_with('-')
        || metadata.name.contains("--")
        || !metadata
            .name
            .chars()
            .all(|ch| ch == '-' || ch.is_lowercase() || ch.is_numeric())
        || metadata.description.trim().is_empty()
        || metadata.description.chars().count() > 1024
        || metadata
            .compatibility
            .as_ref()
            .is_some_and(|text| text.is_empty() || text.chars().count() > 500)
    {
        return Err(Error::new(
            "skill_format",
            "invalid skill name, description, or compatibility",
        ));
    }
    Ok((metadata, rest[body..].trim()))
}

struct SkillTool {
    catalog: Arc<SkillCatalog>,
    resource: bool,
}

impl Tool for SkillTool {
    fn definition(&self) -> ToolDefinition {
        let names: Vec<_> = self.catalog.skills.keys().collect();
        let locations: Vec<_> = self
            .catalog
            .skills
            .values()
            .map(|skill| (&skill.name, &skill.directory))
            .collect();
        let binding = format!(
            "{:x}",
            Sha256::digest(serde_json::to_vec(&locations).expect("serializable skill locations"))
        );
        let (name, description, properties, required) = if self.resource {
            (
                "skill_read",
                "Read a UTF-8 resource inside an explicitly installed skill, without granting general filesystem access. Paths are relative to that skill's directory.".into(),
                json!({"name":{"type":"string","enum":names},"path":{"type":"string"},"offset":{"type":"integer","minimum":0},"max_bytes":{"type":"integer","minimum":1,"maximum":32768}}),
                vec!["name", "path"],
            )
        } else {
            (
                "skill",
                format!(
                    "Load an installed Agent Skill when the task matches its description. Load relevant skills before working; reload if their instructions were compacted. Use skill_read for supporting resources. Skills do not grant new tool permissions or automatically execute scripts.\nAvailable skills (metadata only):\n{}",
                    serde_json::to_string(&self.catalog.skills())
                        .expect("serializable skill metadata")
                ),
                json!({"name":{"type":"string","enum":names}}),
                vec!["name"],
            )
        };
        ToolDefinition {
            name: name.into(),
            description,
            input_schema: json!({"type":"object","properties":properties,"required":required,"additionalProperties":false,"x-mue-capability-id":binding}),
            idempotent: true,
            writes: false,
        }
    }

    fn execute<'a>(
        &'a self,
        _id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            tokio::select! {
                biased;
                _ = context.cancel.cancelled() => Err(Error::new("cancelled", "skill loading cancelled")),
                result = tokio::time::timeout(context.timeout, async {
                    if self.resource {
                        self.read_resource(input, context).await
                    } else {
                        self.activate(input, context).await
                    }
                }) => result.map_err(|_| Error::new("tool_timeout", "skill loading exceeded its deadline"))?,
            }
        })
    }
}

impl SkillTool {
    fn find(&self, name: &str) -> Result<&SkillInfo> {
        self.catalog
            .skills
            .get(name)
            .ok_or_else(|| Error::new("skill_missing", "skill is not installed"))
    }

    async fn activate(&self, input: Value, context: &ToolContext) -> Result<ToolOutput> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            name: String,
        }
        let args: Args = serde_json::from_value(input)
            .map_err(|_| Error::new("tool_arguments", "skill requires a name"))?;
        let info = self.find(&args.name)?;
        let path = info.directory.join("SKILL.md");
        let metadata = tokio::fs::symlink_metadata(&path)
            .await
            .map_err(|error| io_error("open skill", error))?;
        if !metadata.file_type().is_file() {
            return Err(Error::new(
                "skill_format",
                "SKILL.md is no longer a regular file",
            ));
        }
        let mut text = String::new();
        tokio::fs::File::open(&path)
            .await
            .map_err(|error| io_error("open skill", error))?
            .take(MAX_SKILL_BYTES as u64 + 1)
            .read_to_string(&mut text)
            .await
            .map_err(|error| io_error("read UTF-8 skill", error))?;
        if text.len() > MAX_SKILL_BYTES {
            return Err(Error::new("skill_limit", "SKILL.md exceeds 32 KiB"));
        }
        let (metadata, body) = parse_skill(&text)?;
        if metadata.name != info.name || metadata.disable_model_invocation {
            return Err(Error::new(
                "skill_changed",
                "skill metadata changed; rediscover skills",
            ));
        }
        let (resources, truncated) = resources(&info.directory).await?;
        json_tool_output(
            &json!({
                "name":metadata.name,
                "description":metadata.description,
                "instructions":body,
                "directory":info.directory,
                "license":metadata.license,
                "compatibility":metadata.compatibility,
                "metadata":metadata.metadata,
                "allowed_tools":metadata.allowed_tools,
                "resources":resources,
                "resources_truncated":truncated,
                "guidance":"Resolve relative paths inside this skill directory. Read supporting files with skill_read. Listed scripts are not executed; the existing capability allowlist still applies."
            }),
            false,
            context.max_output_bytes,
        )
    }

    async fn read_resource(&self, input: Value, context: &ToolContext) -> Result<ToolOutput> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            name: String,
            path: String,
            #[serde(default)]
            offset: u64,
            max_bytes: Option<usize>,
        }
        let args: Args = serde_json::from_value(input).map_err(|_| {
            Error::new(
                "tool_arguments",
                "skill_read requires a name and relative path",
            )
        })?;
        let info = self.find(&args.name)?;
        let relative = args.path.replace('\\', "/");
        let path = Path::new(&relative);
        if relative.is_empty()
            || relative.contains(':')
            || path
                .components()
                .any(|component| !matches!(component, Component::Normal(_) | Component::CurDir))
        {
            return Err(Error::new(
                "path_denied",
                "skill resource path must be relative without traversal",
            ));
        }
        let path = tokio::fs::canonicalize(info.directory.join(path))
            .await
            .map_err(|error| io_error("resolve skill resource", error))?;
        if !path.starts_with(&info.directory) {
            return Err(Error::new(
                "path_denied",
                "resource is outside the installed skill",
            ));
        }
        let limit = args.max_bytes.unwrap_or(16 * 1024);
        if !(1..=MAX_SKILL_BYTES).contains(&limit) {
            return Err(Error::new(
                "tool_arguments",
                "max_bytes must be between 1 and 32768",
            ));
        }
        let size = tokio::fs::metadata(&path)
            .await
            .map_err(|error| io_error("inspect skill resource", error))?;
        if !size.is_file() {
            return Err(Error::new(
                "skill_resource",
                "resource is not a regular file",
            ));
        }
        let mut file = tokio::fs::File::open(&path)
            .await
            .map_err(|error| io_error("open skill resource", error))?;
        file.seek(std::io::SeekFrom::Start(args.offset))
            .await
            .map_err(|error| io_error("seek skill resource", error))?;
        let mut bytes = Vec::new();
        file.take(limit as u64 + 4)
            .read_to_end(&mut bytes)
            .await
            .map_err(|error| io_error("read skill resource", error))?;
        let mut end = bytes.len().min(limit);
        if end < bytes.len() {
            while end > 0
                && std::str::from_utf8(&bytes[..end])
                    .is_err_and(|error| error.error_len().is_none())
            {
                end -= 1;
            }
        }
        let content = std::str::from_utf8(&bytes[..end])
            .map_err(|_| Error::new("skill_resource", "resource or offset is not UTF-8"))?;
        if end == 0 && !bytes.is_empty() {
            return Err(Error::new(
                "tool_arguments",
                "max_bytes is too small for the next UTF-8 character",
            ));
        }
        json_tool_output(
            &json!({
                "name":args.name, "path":relative, "offset":args.offset,
                "content":content, "next_offset":args.offset.saturating_add(end as u64),
                "truncated":args.offset.saturating_add(end as u64) < size.len()
            }),
            false,
            context.max_output_bytes,
        )
    }
}

async fn resources(root: &Path) -> Result<(Vec<String>, bool)> {
    let mut pending = vec![(root.to_owned(), 0)];
    let mut files = Vec::new();
    let mut entries = 0;
    let mut truncated = false;
    while let Some((directory, depth)) = pending.pop() {
        let mut children = tokio::fs::read_dir(&directory)
            .await
            .map_err(|error| io_error("list skill resources", error))?;
        let mut sorted = Vec::new();
        while let Some(entry) = children
            .next_entry()
            .await
            .map_err(|error| io_error("list skill resource", error))?
        {
            entries += 1;
            if entries > MAX_ENTRIES {
                truncated = true;
                break;
            }
            sorted.push(entry);
        }
        sorted.sort_by_key(|entry| entry.file_name());
        let mut directories = Vec::new();
        for entry in sorted {
            if entry.file_name() == ".git" || entry.path() == root.join("SKILL.md") {
                continue;
            }
            let kind = entry
                .file_type()
                .await
                .map_err(|error| io_error("inspect skill resource", error))?;
            if kind.is_dir() {
                if depth < MAX_DEPTH {
                    directories.push((entry.path(), depth + 1));
                } else {
                    truncated = true;
                }
            } else if kind.is_file() {
                let path = entry.path();
                if let Ok(relative) = path.strip_prefix(root) {
                    files.push(relative.to_string_lossy().replace('\\', "/"));
                }
            }
        }
        pending.extend(directories.into_iter().rev());
        if entries > MAX_ENTRIES {
            break;
        }
    }
    files.sort();
    if files.len() > MAX_RESOURCES {
        files.truncate(MAX_RESOURCES);
        truncated = true;
    }
    Ok((files, truncated))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::CancellationToken;

    fn write_skill(root: &Path, name: &str, description: &str, body: &str) -> PathBuf {
        let directory = root.join(name);
        std::fs::create_dir_all(&directory).unwrap();
        std::fs::write(
            directory.join("SKILL.md"),
            format!("---\nname: {name}\ndescription: {description}\n---\n{body}"),
        )
        .unwrap();
        directory
    }

    #[test]
    fn catalog_is_metadata_only_and_later_roots_override() {
        let temp = tempfile::tempdir().unwrap();
        let user = temp.path().join("user");
        let project = temp.path().join("project");
        write_skill(&user, "review", "User review.", "USER_BODY");
        write_skill(&project, "review", "Project review.", "PRIVATE_BODY");
        let catalog = SkillCatalog::discover(&[user, project]).unwrap();
        assert_eq!(catalog.skills()[0].description, "Project review.");
        assert_eq!(catalog.diagnostics().len(), 1);
        let mut registry = ToolRegistry::new();
        catalog.install(&mut registry).unwrap();
        let contracts = serde_json::to_string(&registry.definitions()).unwrap();
        assert!(contracts.contains("Project review."));
        assert!(!contracts.contains("PRIVATE_BODY"));
        assert_eq!(registry.definitions().len(), 2);
    }

    #[test]
    fn parses_crlf_bom_folded_metadata_and_rejects_malformed_names() {
        let text = "\u{feff}---\r\nname: review\r\ndescription: >-\r\n  Review code\r\n  when requested.\r\nmetadata:\r\n  author: fixture\r\n---\r\nBODY\r\n";
        let (metadata, body) = parse_skill(text).unwrap();
        assert_eq!(metadata.description, "Review code when requested.");
        assert_eq!(metadata.metadata["author"], "fixture");
        assert_eq!(body, "BODY");
        for name in ["Invalid", "-review", "review--code", "../review", ""] {
            let text = format!("---\nname: '{name}'\ndescription: Test.\n---\n");
            assert!(parse_skill(&text).is_err(), "{name}");
        }
        assert!(parse_skill("---\nname: review\nname: other\ndescription: Test.\n---\n").is_err());
        assert!(parse_skill("---\nname: review\ndescription: !include secrets\n---\n").is_err());
    }

    #[test]
    fn malformed_oversized_and_disabled_skills_do_not_block_valid_ones() {
        let temp = tempfile::tempdir().unwrap();
        write_skill(temp.path(), "valid", "Valid.", "BODY");
        write_skill(temp.path(), "huge", "Huge.", &"x".repeat(MAX_SKILL_BYTES));
        let disabled = write_skill(temp.path(), "disabled", "Disabled.", "BODY");
        std::fs::write(
            disabled.join("SKILL.md"),
            "---\nname: disabled\ndescription: Disabled.\ndisable-model-invocation: true\n---\n",
        )
        .unwrap();
        let catalog = SkillCatalog::discover(&[temp.path().into()]).unwrap();
        assert_eq!(catalog.skills().len(), 1);
        assert_eq!(catalog.skills()[0].name, "valid");
        assert_eq!(catalog.diagnostics().len(), 2);
        let mut registry = ToolRegistry::new();
        SkillCatalog::default().install(&mut registry).unwrap();
        assert!(registry.definitions().is_empty());
    }

    #[test]
    fn a_project_opt_out_hides_an_earlier_user_skill_with_the_same_name() {
        let temp = tempfile::tempdir().unwrap();
        let user = temp.path().join("user");
        let project = temp.path().join("project");
        write_skill(&user, "review", "User review.", "USER_BODY");
        let directory = write_skill(&project, "review", "Project review.", "PROJECT_BODY");
        std::fs::write(directory.join("SKILL.md"),
            "---\nname: review\ndescription: Project review.\ndisable-model-invocation: true\n---\n").unwrap();
        let catalog = SkillCatalog::discover(&[user, project]).unwrap();
        assert!(catalog.skills().is_empty());
        assert_eq!(catalog.diagnostics().len(), 1);
    }

    #[tokio::test]
    async fn activation_and_external_resources_are_bounded_without_broadening_file_access() {
        let temp = tempfile::tempdir().unwrap();
        let workspace = temp.path().join("workspace");
        std::fs::create_dir(&workspace).unwrap();
        let root = temp.path().join("skills");
        let directory = write_skill(&root, "review", "Review code.", "ONLY_ON_ACTIVATION");
        std::fs::create_dir(directory.join("references")).unwrap();
        std::fs::write(directory.join("references/guide.md"), "RESOURCE_CONTENT").unwrap();
        let catalog = SkillCatalog::discover(&[root]).unwrap();
        let mut registry = ToolRegistry::new();
        registry.register_builtins().unwrap();
        catalog.install(&mut registry).unwrap();
        let context = ToolContext::new(&workspace, CancellationToken::new()).unwrap();
        let output = registry
            .execute("skill", "load", r#"{"name":"review"}"#, &context)
            .await
            .unwrap();
        let value: Value = serde_json::from_str(&output.content).unwrap();
        assert_eq!(value["instructions"], "ONLY_ON_ACTIVATION");
        assert_eq!(value["resources"][0], "references/guide.md");
        assert!(!output.content.contains("RESOURCE_CONTENT"));
        let output = registry
            .execute(
                "skill_read",
                "read",
                r#"{"name":"review","path":"references/guide.md","max_bytes":8}"#,
                &context,
            )
            .await
            .unwrap();
        let value: Value = serde_json::from_str(&output.content).unwrap();
        assert_eq!(value["content"], "RESOURCE");
        assert_eq!(value["next_offset"], 8);
        assert_eq!(value["truncated"], true);
        let input = json!({"path":directory.join("references/guide.md")}).to_string();
        assert_eq!(
            registry
                .execute("read_file", "denied", &input, &context)
                .await
                .unwrap_err()
                .code,
            "path_denied"
        );
        for path in ["../outside", "..\\outside", "/absolute", "C:\\outside"] {
            let input = json!({"name":"review","path":path}).to_string();
            assert_eq!(
                registry
                    .execute("skill_read", "denied", &input, &context)
                    .await
                    .unwrap_err()
                    .code,
                "path_denied"
            );
        }
        let mut small = context.clone();
        small.max_output_bytes = 32;
        assert_eq!(
            registry
                .execute("skill", "small", r#"{"name":"review"}"#, &small)
                .await
                .unwrap_err()
                .code,
            "tool_output_limit"
        );
        context.cancel.cancel();
        assert_eq!(
            registry
                .execute("skill", "cancel", r#"{"name":"review"}"#, &context)
                .await
                .unwrap_err()
                .code,
            "cancelled"
        );
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn symlinks_cannot_escape_installed_skill_directories() {
        let temp = tempfile::tempdir().unwrap();
        let directory = write_skill(temp.path(), "review", "Review.", "BODY");
        let outside = temp.path().join("outside.txt");
        std::fs::write(&outside, "SECRET").unwrap();
        std::os::unix::fs::symlink(&outside, directory.join("escape")).unwrap();
        let catalog = SkillCatalog::discover(&[directory]).unwrap();
        let mut registry = ToolRegistry::new();
        catalog.install(&mut registry).unwrap();
        let context = ToolContext::new(temp.path(), CancellationToken::new()).unwrap();
        assert_eq!(
            registry
                .execute(
                    "skill_read",
                    "denied",
                    r#"{"name":"review","path":"escape"}"#,
                    &context
                )
                .await
                .unwrap_err()
                .code,
            "path_denied"
        );
    }
}
