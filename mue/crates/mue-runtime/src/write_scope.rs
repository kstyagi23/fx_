//! Optional, exact destinations for the three native file mutation tools.
//! The path enum guides tool selection. The writer enforces it independently.
use crate::ToolContext;
use mue_core::{Error, Result};
use serde_json::{Value, json};
use std::{collections::BTreeSet, fs, path::PathBuf, sync::Arc};

#[derive(Default, Clone)]
pub(crate) struct FileWrites(Option<Arc<Allowed>>);

struct Allowed {
    workspace: Arc<PathBuf>,
    paths: BTreeSet<String>,
    binding: String,
}

impl FileWrites {
    pub(crate) fn restricted(context: &ToolContext, paths: &[String]) -> Result<Self> {
        if context.allow_system_paths
            || !(1..=32).contains(&paths.len())
            || paths.iter().any(|p| p.len() > 512)
            || paths.iter().map(String::len).sum::<usize>() > 4096
        {
            return Err(Error::new(
                "write_scope",
                "use 1 to 32 workspace file paths, up to 512 bytes each and 4096 bytes total",
            ));
        }
        let mut names = BTreeSet::new();
        for path in paths {
            if path.starts_with('-')
                || path.chars().any(char::is_control)
                || path.contains(['\\', ':', '*', '?', '"', '<', '>', '|'])
                || path.split('/').any(invalid_component)
                || !names.insert(path.clone())
            {
                return Err(Error::new(
                    "write_scope",
                    "list distinct relative files using / without . or .. components or wildcards",
                ));
            }
            // A destination can be created later. Reject existing directories
            // and links now, then validate the path again at each dispatch.
            checked_target(context, path, true)?;
        }
        // Bind the workspace too: the same relative paths in a different
        // project are different capabilities. Keep the host path off the wire.
        let mut bytes = context.workspace.as_os_str().as_encoded_bytes().to_vec();
        for name in &names {
            bytes.push(0);
            bytes.extend_from_slice(name.as_bytes());
        }
        Ok(Self(Some(Arc::new(Allowed {
            workspace: context.workspace.clone(),
            paths: names,
            binding: crate::git::digest(&bytes),
        }))))
    }

    pub(crate) fn binding(&self) -> Option<&str> {
        self.0.as_ref().map(|scope| scope.binding.as_str())
    }

    pub(crate) fn check_context(&self, context: &ToolContext) -> Result<()> {
        if let Some(scope) = &self.0
            && (context.allow_system_paths || scope.workspace != context.workspace)
        {
            return Err(Error::new("write_denied", "write workspace changed"));
        }
        Ok(())
    }

    pub(crate) fn describe(&self, schema: &mut Value) {
        if let Some(scope) = &self.0 {
            schema["properties"]["path"]["enum"] = json!(scope.paths);
            schema["x-mue-capability-id"] = json!(scope.binding);
        }
    }

    pub(crate) fn resolve(
        &self,
        context: &ToolContext,
        input: &str,
        new_file: bool,
    ) -> Result<PathBuf> {
        let Some(scope) = &self.0 else {
            return context.resolve(input, new_file);
        };
        self.check_context(context)?;
        if !scope.paths.contains(input) {
            let choices = json!(scope.paths).to_string();
            let hint = if choices.len() <= 512 {
                format!("Use one of these paths: {choices}")
            } else {
                "Use an exact path from this tool's path enum.".into()
            };
            return Err(Error::new(
                "write_denied",
                format!("No file changed. {hint}"),
            ));
        }
        checked_target(context, input, new_file)
    }
}

// Portable spellings avoid drive-relative paths, streams, device names
// and implicit trimming on Windows. Split on / before any OS normalization.
fn invalid_component(component: &str) -> bool {
    if component.is_empty() || component.ends_with(['.', ' ']) {
        return true;
    }
    let stem = component
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end()
        .to_ascii_uppercase();
    matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
    ) || ["LPT", "COM"].iter().any(|prefix| {
        stem.strip_prefix(prefix)
            .is_some_and(|s| s.chars().count() == 1 && "123456789¹²³".contains(s))
    })
}

fn checked_target(context: &ToolContext, path: &str, new_file: bool) -> Result<PathBuf> {
    let mut target = context.workspace.as_ref().clone();
    let mut parts = path.split('/').peekable();
    while let Some(part) = parts.next() {
        target.push(part);
        let metadata = match fs::symlink_metadata(&target) {
            Ok(info) => info,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                target.extend(parts);
                break;
            }
            Err(e) => return Err(crate::io_error("inspect write path", e)),
        };
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
            if metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
                return Err(Error::new(
                    "write_denied",
                    "write path contains a reparse point",
                ));
            }
        }
        if (parts.peek().is_some() && !metadata.is_dir())
            || (parts.peek().is_none() && !metadata.is_file())
        {
            return Err(Error::new(
                "write_denied",
                "use a regular file and directories without links",
            ));
        }
    }
    let resolved = context.resolve(path, new_file)?;
    if resolved != target {
        return Err(Error::new(
            "write_denied",
            "write path resolves to another name",
        ));
    }
    Ok(resolved)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{CancellationToken, ToolRegistry, compatible_tool};

    fn context(dir: &tempfile::TempDir) -> ToolContext {
        ToolContext::new(dir.path(), CancellationToken::new()).unwrap()
    }

    fn registry(ctx: &ToolContext, paths: &[&str]) -> ToolRegistry {
        let paths = paths.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        let mut tools = ToolRegistry::with_write_paths(ctx, &paths).unwrap();
        tools.register_slm_builtins().unwrap();
        tools
    }

    #[test]
    fn permissions_are_bounded_and_name_exact_files() {
        let dir = tempfile::tempdir().unwrap();
        let mut ctx = context(&dir);
        fs::create_dir(dir.path().join("src")).unwrap();
        fs::write(dir.path().join("input"), b"text").unwrap();
        for path in [
            "",
            "src",
            "src/",
            "./file",
            "a//b",
            "a/./b",
            "../file",
            "/root",
            r"dir\file",
            "input/output",
            "a:b",
            "dir/*.txt",
            "file?",
            "line\nbreak",
            "CON.txt",
            "com1",
            "sub/nul.log",
            "file.",
            "file ",
            "--slm",
        ] {
            assert!(
                FileWrites::restricted(&ctx, &[path.to_owned()]).is_err(),
                "{path}"
            );
        }
        for paths in [
            vec![],
            vec!["out".into(), "out".into()],
            vec!["f".repeat(513)],
            (1..=33).map(|i| format!("f{i}")).collect(),
            (1..=24)
                .map(|i| format!("{i}/{}", "f".repeat(200)))
                .collect(),
        ] {
            assert!(FileWrites::restricted(&ctx, &paths).is_err());
        }
        ctx.allow_system_paths = true;
        assert!(FileWrites::restricted(&ctx, &["f".into()]).is_err());
    }

    #[test]
    fn saved_capabilities_pin_the_folder_and_set_of_destinations() {
        let root = tempfile::tempdir().unwrap();
        let ctx = context(&root);
        let other = tempfile::tempdir().unwrap();
        let folders = [&ctx, &context(&other)];
        let saved = registry(&ctx, &["one", "two"]).definitions();
        for (i, folder) in folders.iter().enumerate() {
            let candidates = [
                registry(folder, &["two", "one"]),
                registry(folder, &["one"]),
                registry(folder, &["one", "two", "three"]),
            ];
            for (j, new) in candidates.iter().enumerate() {
                for (old, current) in saved.iter().zip(new.definitions()) {
                    assert_eq!(
                        compatible_tool(old, &current),
                        !old.writes || (i == 0 && j == 0)
                    );
                }
            }
        }
        let ordinary = crate::builtin_definitions();
        assert_eq!(saved.iter().filter(|d| d.writes).count(), 3);
        for def in saved {
            let path = &def.input_schema["properties"]["path"];
            if def.writes {
                assert_eq!(path["enum"], json!(["one", "two"]));
                let old = ordinary.iter().find(|d| d.name == def.name).unwrap();
                assert!(!compatible_tool(&def, old));
                assert!(!compatible_tool(old, &def));
            } else {
                assert!(path.get("enum").is_none());
                assert!(def.input_schema.get("x-mue-capability-id").is_none());
            }
        }
    }

    #[tokio::test]
    async fn all_native_mutations_enforce_the_same_paths_and_leave_reads_alone() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = context(&dir);
        fs::write(dir.path().join("source.h"), "old\n").unwrap();
        let allowed = "sub/new/费用.txt";
        let tools = registry(&ctx, &[allowed, "second"]);
        let read = tools
            .execute("read_file", "read", r#"{"path":"source.h"}"#, &ctx)
            .await
            .unwrap();
        assert_eq!(read.content, "old\n");
        for (name, mut args, expected) in [
            ("write_file", json!({"content":"old\n"}), "old\n"),
            (
                "edit_file",
                json!({"old_text":"old","new_text":"new"}),
                "new\n",
            ),
            (
                "apply_patch",
                json!({"patch":"@@ -1 +1 @@\n-new\n+final\n"}),
                "final\n",
            ),
        ] {
            for unlisted in ["source.h", "other/file", "./second", "sub/new/other"] {
                args["path"] = json!(unlisted);
                let error = tools
                    .execute(name, "no", &args.to_string(), &ctx)
                    .await
                    .unwrap_err();
                assert_eq!(error.code, "write_denied");
                assert!(error.message.contains(allowed));
            }
            args["path"] = json!(allowed);
            let result = tools
                .execute(name, "yes", &args.to_string(), &ctx)
                .await
                .unwrap();
            assert!(!result.is_error);
            assert_eq!(
                fs::read_to_string(dir.path().join(allowed)).unwrap(),
                expected
            );
            assert_eq!(
                fs::read_to_string(dir.path().join("source.h")).unwrap(),
                "old\n"
            );
            assert!(!dir.path().join("other").exists());
        }
        let ambiguous = r#"{"path":"source.h","path":"second","content":"unsafe"}"#;
        let error = tools
            .execute("write_file", "bad", ambiguous, &ctx)
            .await
            .unwrap_err();
        assert_eq!(error.code, "tool_arguments");
        assert!(!dir.path().join("second").exists());
        let different = tempfile::tempdir().unwrap();
        let input = r#"{"path":"second","content":"x"}"#;
        let error = tools
            .execute("write_file", "no", input, &context(&different))
            .await
            .unwrap_err();
        assert_eq!(error.code, "write_denied");
        assert!(!different.path().join("second").exists());
    }

    #[cfg(unix)]
    #[test]
    fn recheck_parents_and_targets_after_registration() {
        use std::os::unix::fs::symlink;
        let dir = tempfile::tempdir().unwrap();
        let ctx = context(&dir);
        let names = ["out/x".into(), "later".into()];
        let scope = FileWrites::restricted(&ctx, &names).unwrap();
        fs::create_dir(dir.path().join("sub")).unwrap();
        symlink("sub", dir.path().join("out")).unwrap();
        symlink("missing", dir.path().join("later")).unwrap();
        for name in names {
            assert_eq!(
                scope.resolve(&ctx, &name, true).unwrap_err().code,
                "write_denied"
            );
            assert!(FileWrites::restricted(&ctx, &[name]).is_err());
        }
    }
}
