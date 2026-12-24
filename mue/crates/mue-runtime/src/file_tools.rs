use crate::{
    Tool, ToolContext, ToolFuture, ToolRegistry, store::atomic_write, write_scope::FileWrites,
};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    io::Read,
    path::{Path, PathBuf},
};

const MAX_ENTRIES: usize = 10_000;
const MAX_FILE: usize = 4 * 1024 * 1024;
const MAX_SCAN: usize = 64 * 1024 * 1024;

pub(crate) fn install(registry: &mut ToolRegistry) -> Result<()> {
    for kind in [Kind::Glob, Kind::Search, Kind::Patch] {
        registry.register(FileTool(kind, registry.file_writes.clone()))?;
    }
    Ok(())
}

pub(crate) fn definitions() -> Vec<ToolDefinition> {
    [Kind::Glob, Kind::Search, Kind::Patch]
        .into_iter()
        .map(|kind| FileTool(kind, FileWrites::default()).definition())
        .collect()
}

#[derive(Clone, Copy)]
enum Kind {
    Glob,
    Search,
    Patch,
}
struct FileTool(Kind, FileWrites);

impl Tool for FileTool {
    fn strict_json_arguments(&self) -> bool {
        matches!(self.0, Kind::Patch) && self.1.binding().is_some()
    }

    fn definition(&self) -> ToolDefinition {
        let (name, description, properties, required, writes) = match self.0 {
            Kind::Glob => (
                "glob_files",
                "Find files by name. Set path to the requested directory and pattern to the glob, e.g. path=src, pattern=*.rs. Open returned paths as-is.",
                json!({"pattern":{"type":"string"},"path":{"type":"string"},"max_results":{"type":"integer","minimum":1,"maximum":200},"hidden":{"type":"boolean"}}),
                vec!["pattern"],
                false,
            ),
            Kind::Search => (
                "search_files",
                "Search file contents. Set path to the given file or directory. Set pattern to the text or Rust regex to find inside it. Returns matching lines.",
                json!({"pattern":{"type":"string"},"path":{"type":"string"},"include":{"type":"string"},"literal":{"type":"boolean"},"case_sensitive":{"type":"boolean"},"max_results":{"type":"integer","minimum":1,"maximum":200},"hidden":{"type":"boolean"}}),
                vec!["pattern"],
                false,
            ),
            Kind::Patch => (
                "apply_patch",
                "Atomically apply standard unified line hunks to one existing UTF-8 file. Example patch: '@@ -1,1 +1,1 @@\\n-old\\n+new\\n'. Numeric old/new ranges are required; bare @@ and Begin/End Patch wrappers are not this format. Every context/deletion line and count is checked before writing.",
                json!({"path":{"type":"string"},"patch":{"type":"string"}}),
                vec!["path", "patch"],
                true,
            ),
        };
        let mut input_schema = json!({"type":"object","properties":properties,"required":required,"additionalProperties":false});
        if matches!(self.0, Kind::Patch) {
            self.1.describe(&mut input_schema);
        }
        ToolDefinition {
            name: name.into(),
            description: description.into(),
            writes,
            idempotent: !writes,
            input_schema,
        }
    }
    fn execute<'a>(
        &'a self,
        _id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        let context = context.clone();
        let kind = self.0;
        let writes = self.1.clone();
        Box::pin(async move {
            tokio::task::spawn_blocking(move || match kind {
                Kind::Glob => find(input, &context, false),
                Kind::Search => find(input, &context, true),
                Kind::Patch => patch(input, &context, &writes),
            })
            .await
            .map_err(|_| Error::new("file_worker", "file worker stopped"))?
        })
    }
}

fn dot() -> String {
    ".".into()
}
fn fifty() -> usize {
    50
}
fn yes() -> bool {
    true
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Search {
    pattern: String,
    #[serde(default = "dot")]
    path: String,
    include: Option<String>,
    #[serde(default)]
    literal: bool,
    #[serde(default = "yes")]
    case_sensitive: bool,
    #[serde(default = "fifty")]
    max_results: usize,
    #[serde(default)]
    hidden: bool,
}

fn find(input: Value, context: &ToolContext, search: bool) -> Result<ToolOutput> {
    if !search
        && input.as_object().is_some_and(|o| {
            o.keys()
                .any(|k| !matches!(k.as_str(), "pattern" | "path" | "max_results" | "hidden"))
        })
    {
        return Err(Error::new("tool_arguments", "unknown glob argument"));
    }
    let args: Search =
        serde_json::from_value(input).map_err(|e| Error::new("tool_arguments", e.to_string()))?;
    if args.pattern.is_empty()
        || args.pattern.len() > 4096
        || args.include.as_ref().is_some_and(|s| s.len() > 4096)
        || !(1..=200).contains(&args.max_results)
    {
        return Err(Error::new(
            "search_limit",
            "pattern or result bound is invalid",
        ));
    }
    let root = context.resolve(&args.path, false)?;
    let glob = globset::Glob::new(if search {
        args.include.as_deref().unwrap_or("**/*")
    } else {
        &args.pattern
    })
    .map_err(|e| Error::new("glob_pattern", e.to_string()))?
    .compile_matcher();
    let regex = if search {
        let pattern = if args.literal {
            regex::escape(&args.pattern)
        } else {
            args.pattern.clone()
        };
        Some(
            regex::RegexBuilder::new(&pattern)
                .case_insensitive(!args.case_sensitive)
                .size_limit(1024 * 1024)
                .dfa_size_limit(1024 * 1024)
                .build()
                .map_err(|e| Error::new("search_pattern", e.to_string()))?,
        )
    } else {
        None
    };
    let (files, mut truncated, mut skipped) = walk(&root, args.hidden, &context.cancel)?;
    let base = if root.is_file() {
        root.parent().unwrap_or(&root)
    } else {
        &root
    };
    let mut results = Vec::new();
    let mut scanned = 0usize;
    'files: for file in files {
        if context.cancel.is_cancelled() {
            return Err(Error::new("cancelled", "file search cancelled"));
        }
        // Patterns are relative to the selected search root. A returned path
        // must work unchanged in the next read_file or edit_file call.
        if !glob.is_match(file.strip_prefix(base).unwrap_or(&file)) {
            continue;
        }
        let path = match file.strip_prefix(context.workspace.as_path()) {
            Ok(relative) => relative
                .to_string_lossy()
                .replace(std::path::MAIN_SEPARATOR, "/"),
            Err(_) => file.to_string_lossy().into_owned(), // --system-paths
        };
        if let Some(regex) = &regex {
            let size = std::fs::metadata(&file)
                .map_err(|e| crate::io_error("inspect search file", e))?
                .len() as usize;
            if size > MAX_FILE || scanned.saturating_add(size) > MAX_SCAN {
                skipped += 1;
                truncated = true;
                continue;
            }
            scanned += size;
            let bytes = match read_bounded(&file) {
                Ok(v) => v,
                Err(_) => {
                    skipped += 1;
                    continue;
                }
            };
            if bytes.contains(&0) {
                skipped += 1;
                continue;
            }
            let Ok(text) = std::str::from_utf8(&bytes) else {
                skipped += 1;
                continue;
            };
            for (line, text) in text.lines().enumerate() {
                if context.cancel.is_cancelled() {
                    return Err(Error::new("cancelled", "file search cancelled"));
                }
                if let Some(found) = regex.find(text) {
                    if results.len() >= args.max_results {
                        truncated = true;
                        break 'files;
                    }
                    results.push(
                        json!({"path":path,"line":line+1,"text":preview(text,found.range(),512)}),
                    );
                }
            }
        } else {
            if results.len() >= args.max_results {
                truncated = true;
                break;
            }
            results.push(json!({"path":path}));
        }
    }
    while serde_json::to_vec(&results).map_or(usize::MAX, |v| v.len())
        > context.max_output_bytes.saturating_sub(256)
    {
        truncated = true;
        if results.pop().is_none() {
            break;
        }
    }
    Ok(ToolOutput::success(
        json!({"results":results,"truncated":truncated,"skipped":skipped,"scanned_bytes":scanned})
            .to_string(),
    ))
}

fn walk(
    root: &Path,
    hidden: bool,
    cancel: &crate::CancellationToken,
) -> Result<(Vec<PathBuf>, bool, usize)> {
    if root.is_file() {
        return Ok((vec![root.to_owned()], false, 0));
    }
    if !root.is_dir() {
        return Err(Error::new(
            "search_path",
            "search path must be a file or directory",
        ));
    }
    let mut pending = vec![(root.to_owned(), 0usize)];
    let mut visited = BTreeSet::new();
    let mut files = Vec::new();
    let mut entries = 0;
    let mut skipped = 0;
    let mut limited = false;
    while let Some((path, depth)) = pending.pop() {
        if cancel.is_cancelled() {
            return Err(Error::new("cancelled", "file traversal cancelled"));
        }
        if depth > 32 {
            limited = true;
            continue;
        }
        let canonical = match path.canonicalize() {
            Ok(p) => p,
            Err(_) => {
                skipped += 1;
                continue;
            }
        };
        if !canonical.starts_with(root) || !visited.insert(canonical) {
            skipped += 1;
            continue;
        }
        let directory = match std::fs::read_dir(&path) {
            Ok(d) => d,
            Err(_) => {
                skipped += 1;
                continue;
            }
        };
        for entry in directory {
            entries += 1;
            if entries > MAX_ENTRIES {
                limited = true;
                break;
            }
            let entry = match entry {
                Ok(e) => e,
                Err(_) => {
                    skipped += 1;
                    continue;
                }
            };
            let name = entry.file_name().to_string_lossy().into_owned();
            if matches!(
                name.as_str(),
                ".git" | ".mue" | "target" | "node_modules" | "__pycache__"
            ) || (!hidden && name.starts_with('.'))
            {
                continue;
            }
            let kind = entry
                .file_type()
                .map_err(|e| crate::io_error("inspect search entry", e))?;
            if kind.is_symlink() {
                skipped += 1;
                continue;
            }
            if kind.is_dir() {
                pending.push((entry.path(), depth + 1));
            } else if kind.is_file() {
                files.push(entry.path());
            }
        }
        if limited && entries > MAX_ENTRIES {
            break;
        }
    }
    files.sort();
    Ok((files, limited, skipped))
}

pub(super) fn read_bounded(path: &Path) -> Result<Vec<u8>> {
    let mut bytes = Vec::new();
    std::fs::File::open(path)
        .map_err(|e| crate::io_error("open file", e))?
        .take(MAX_FILE as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| crate::io_error("read file", e))?;
    if bytes.len() > MAX_FILE {
        return Err(Error::new("file_limit", "file exceeds 4 MiB"));
    }
    Ok(bytes)
}

pub(super) fn preview(text: &str, found: std::ops::Range<usize>, max: usize) -> &str {
    // Leave room after the match for the value in a key=value record. A
    // match late in a long line must not return an unrelated prefix.
    let before = (max / 4).min(max.saturating_sub(found.len()));
    let mut start = found
        .start
        .saturating_sub(before)
        .min(text.len().saturating_sub(max));
    while !text.is_char_boundary(start) {
        start += 1;
    }
    let mut end = (start + max).min(text.len());
    while !text.is_char_boundary(end) {
        end -= 1;
    }
    &text[start..end]
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Patch {
    path: String,
    patch: String,
}

fn patch(input: Value, context: &ToolContext, writes: &FileWrites) -> Result<ToolOutput> {
    let args: Patch =
        serde_json::from_value(input).map_err(|e| Error::new("tool_arguments", e.to_string()))?;
    let path = writes.resolve(context, &args.path, false)?;
    let bytes = read_bounded(&path)?;
    let original = String::from_utf8(bytes)
        .map_err(|_| Error::new("patch_utf8", "patching requires a UTF-8 file"))?;
    let (updated, hunks) = apply_unified(&original, &args.patch)?;
    if updated.len() > MAX_FILE {
        return Err(Error::new("file_limit", "patched file exceeds 4 MiB"));
    }
    if context.cancel.is_cancelled() {
        return Err(Error::new("cancelled", "patch cancelled before writing"));
    }
    atomic_write(&path, updated.as_bytes())?;
    Ok(ToolOutput::success(
        json!({"hunks":hunks,"written_bytes":updated.len()}).to_string(),
    ))
}

fn apply_unified(original: &str, patch: &str) -> Result<(String, usize)> {
    let header = regex::Regex::new(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
        .expect("constant hunk expression");
    let source: Vec<_> = original
        .split_inclusive('\n')
        .map(|line| {
            if let Some(text) = line.strip_suffix("\r\n") {
                (text, "\r\n")
            } else if let Some(text) = line.strip_suffix('\n') {
                (text, "\n")
            } else {
                (line, "")
            }
        })
        .collect();
    let lines: Vec<_> = patch.lines().collect();
    let newline = if original.contains("\r\n") {
        "\r\n"
    } else {
        "\n"
    };
    let mut result = Vec::<(String, &str)>::new();
    let mut cursor = 0usize;
    let mut index = 0usize;
    let mut hunks = 0usize;
    while index < lines.len() {
        let line = lines[index];
        if hunks == 0 && (line.starts_with("--- ") || line.starts_with("+++ ")) {
            index += 1;
            continue;
        }
        let captures = header
            .captures(line)
            .ok_or_else(|| Error::new("patch_header", "expected a unified @@ hunk header"))?;
        let number = |n: usize, default: usize| -> Result<usize> {
            captures
                .get(n)
                .map(|m| {
                    m.as_str()
                        .parse()
                        .map_err(|_| Error::new("patch_header", "invalid hunk range"))
                })
                .unwrap_or(Ok(default))
        };
        let start = number(1, 0)?;
        let old_count = number(2, 1)?;
        let new_start = number(3, 0)?;
        let new_count = number(4, 1)?;
        let at = if old_count == 0 {
            start
        } else {
            start
                .checked_sub(1)
                .ok_or_else(|| Error::new("patch_header", "line numbers start at one"))?
        };
        if at < cursor || at > source.len() {
            return Err(Error::new(
                "patch_range",
                "hunks overlap or exceed the file",
            ));
        }
        result.extend(
            source[cursor..at]
                .iter()
                .map(|(text, newline)| ((*text).to_owned(), *newline)),
        );
        if new_start
            != if new_count == 0 {
                result.len()
            } else {
                result.len() + 1
            }
        {
            return Err(Error::new(
                "patch_range",
                "new hunk position does not match prior edits",
            ));
        }
        cursor = at;
        index += 1;
        let mut old_seen = 0;
        let mut new_seen = 0;
        let mut previous = None;
        let mut previous_old_newline = false;
        while index < lines.len() && !lines[index].starts_with("@@ ") {
            let line = lines[index];
            if line == "\\ No newline at end of file" {
                if matches!(previous, Some(b'-') | Some(b' ')) && previous_old_newline {
                    return Err(Error::new(
                        "patch_marker",
                        "old newline marker does not match the file",
                    ));
                }
                if matches!(previous, Some(b'+') | Some(b' ')) {
                    if let Some(last) = result.last_mut() {
                        last.1 = "";
                    }
                } else if previous != Some(b'-') {
                    return Err(Error::new(
                        "patch_marker",
                        "newline marker lacks a prior line",
                    ));
                }
                index += 1;
                continue;
            }
            let (&kind, content) = line.as_bytes().split_first().ok_or_else(|| {
                Error::new("patch_line", "empty patch line needs a context prefix")
            })?;
            let content = std::str::from_utf8(content)
                .map_err(|_| Error::new("patch_utf8", "invalid patch text"))?;
            match kind {
                b' ' | b'-' => {
                    if source.get(cursor).map(|s| s.0) != Some(content) {
                        return Err(Error::new(
                            "patch_context",
                            "context/deletion does not match; file left intact",
                        ));
                    }
                    let ending = source[cursor].1;
                    previous_old_newline = !ending.is_empty();
                    cursor += 1;
                    old_seen += 1;
                    if kind == b' ' {
                        result.push((content.into(), ending));
                        new_seen += 1;
                    }
                }
                b'+' => {
                    result.push((content.into(), newline));
                    new_seen += 1;
                }
                _ => {
                    return Err(Error::new(
                        "patch_line",
                        "expected context, addition or deletion prefix",
                    ));
                }
            }
            previous = Some(kind);
            index += 1;
        }
        if old_seen != old_count || new_seen != new_count {
            return Err(Error::new(
                "patch_count",
                "hunk counts do not match their bodies",
            ));
        }
        hunks += 1;
    }
    if hunks == 0 {
        return Err(Error::new("patch_empty", "no patch hunks supplied"));
    }
    result.extend(
        source[cursor..]
            .iter()
            .map(|(text, newline)| ((*text).to_owned(), *newline)),
    );
    if result
        .iter()
        .take(result.len().saturating_sub(1))
        .any(|(_, newline)| newline.is_empty())
    {
        return Err(Error::new(
            "patch_newline",
            "an unterminated line must remain last",
        ));
    }
    let mut text = String::new();
    for (line, ending) in result {
        text.push_str(&line);
        text.push_str(ending);
    }
    Ok((text, hunks))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unified_hunks_validate_all_context_before_writing_and_preserve_crlf() {
        let source = "alpha\r\nbeta\r\ngamma\r\n";
        let patch = "@@ -1,3 +1,3 @@\n alpha\n-beta\n+BETA\n gamma\n";
        assert_eq!(
            apply_unified(source, patch).unwrap().0,
            "alpha\r\nBETA\r\ngamma\r\n"
        );
        assert!(apply_unified(source, "@@ -1,1 +1,1 @@\n-wrong\n+new\n").is_err());
        assert!(apply_unified(source, "@@ -1,2 +1,1 @@\n-alpha\n+new\n").is_err());
        assert_eq!(
            apply_unified("a\nb", "@@ -1,1 +1,1 @@\n-a\n+A\n")
                .unwrap()
                .0,
            "A\nb"
        );
        assert_eq!(
            apply_unified(
                "a\nb",
                "@@ -2,1 +1,0 @@\n-b\n\\ No newline at end of file\n"
            )
            .unwrap()
            .0,
            "a\n"
        );
    }

    #[test]
    fn scoped_search_results_reopen_from_the_workspace_and_include_late_matches() {
        let dir = tempfile::tempdir().unwrap();
        let sub = dir.path().join("logs");
        std::fs::create_dir(&sub).unwrap();
        let file = sub.join("events.txt");
        let text = format!("{}job=paused reason=drain\n", "中".repeat(500));
        std::fs::write(&file, &text).unwrap();
        let mut context = ToolContext::new(dir.path(), crate::CancellationToken::new()).unwrap();
        context.max_output_bytes = 1024;
        for (input, search) in [
            (json!({"path":"logs","pattern":"events.*"}), false),
            (
                json!({"path":"logs","pattern":"job=","include":"events.txt"}),
                true,
            ),
            (json!({"path":"logs/events.txt","pattern":"job="}), true),
        ] {
            let output = find(input, &context, search).unwrap();
            assert!(output.content.len() <= context.max_output_bytes);
            let value: Value = serde_json::from_str(&output.content).unwrap();
            let entry = &value["results"][0];
            assert_eq!(entry["path"], "logs/events.txt");
            let resolved = context
                .resolve(entry["path"].as_str().unwrap(), false)
                .unwrap();
            assert_eq!(std::fs::read_to_string(resolved).unwrap(), text);
            if search {
                let snippet = entry["text"].as_str().unwrap();
                assert!(snippet.len() <= 512 && snippet.contains("job=paused reason=drain"));
            }
        }
    }

    #[tokio::test]
    async fn search_and_glob_skip_generated_trees_and_patch_failure_leaves_original() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::create_dir_all(dir.path().join("src")).unwrap();
        std::fs::create_dir_all(dir.path().join("target")).unwrap();
        std::fs::write(dir.path().join("src/main.rs"), "fn main() {}\n").unwrap();
        std::fs::write(dir.path().join("target/generated.rs"), "fn hidden() {}\n").unwrap();
        let context = ToolContext::new(dir.path(), crate::CancellationToken::new()).unwrap();
        let mut registry = ToolRegistry::new();
        install(&mut registry).unwrap();
        let result = registry
            .execute("glob_files", "g", r#"{"pattern":"**/*.rs"}"#, &context)
            .await
            .unwrap();
        let value: Value = serde_json::from_str(&result.content).unwrap();
        assert_eq!(value["results"].as_array().unwrap().len(), 1);
        let result = registry
            .execute(
                "search_files",
                "s",
                r#"{"pattern":"fn\\s+main","include":"**/*.rs"}"#,
                &context,
            )
            .await
            .unwrap();
        let value: Value = serde_json::from_str(&result.content).unwrap();
        assert_eq!(value["results"][0]["line"], 1);
        assert!(
            registry
                .execute(
                    "apply_patch",
                    "p",
                    &json!({"path":"src/main.rs","patch":"@@ -1,1 +1,1 @@\n-wrong\n+changed\n"})
                        .to_string(),
                    &context
                )
                .await
                .is_err()
        );
        assert_eq!(
            std::fs::read_to_string(dir.path().join("src/main.rs")).unwrap(),
            "fn main() {}\n"
        );
    }
}
