use crate::io_error;
use mue_core::{Error, Result};
#[cfg(windows)]
use process_wrap::tokio::JobObject;
#[cfg(unix)]
use process_wrap::tokio::ProcessGroup;
use process_wrap::tokio::{CommandWrap, KillOnDrop};
use serde::Serialize;
use std::{io, path::Path, process::Stdio, time::Duration};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio_util::sync::CancellationToken;

const STOP_TIMEOUT: Duration = Duration::from_secs(5);
pub(crate) const PROVIDER_ENV_KEYS: &[&str] = &[
    "LLM_API_KEY",
    "CE_API_KEY",
    "MUE_API_KEY",
    "OPENAI_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "AI_GATEWAY_API_KEY",
    "ANTHROPIC_API_KEY",
];

#[derive(Serialize)]
pub(crate) struct ProcessOutput {
    pub exit_code: Option<i32>,
    pub success: bool,
    pub stdout: String,
    pub stderr: String,
}

pub(crate) async fn run_process(
    program: &str,
    args: &[String],
    workspace: &Path,
    input: Option<Vec<u8>>,
    output_limit: usize,
    deadline: Duration,
    cancel: &CancellationToken,
) -> Result<ProcessOutput> {
    run_configured(ProcessInvocation {
        program,
        args,
        workspace,
        input,
        output_limit,
        deadline,
        cancel,
        environment: &[],
        isolated_environment: false,
        guard_lock: None,
    })
    .await
}

pub(crate) async fn run_process_with_env(
    program: &str,
    args: &[String],
    workspace: &Path,
    input: Option<Vec<u8>>,
    environment: &[(String, String)],
    context: &crate::ToolContext,
) -> Result<ProcessOutput> {
    let mut environment = environment.to_vec();
    if let Some(run) = &context.run_id {
        environment.push(("MUE_MANAGED_RUN".into(), run.clone()));
        environment.push(("MUE_MANAGED_AGENT".into(), context.actor.clone()));
    }
    run_configured(ProcessInvocation {
        program,
        args,
        workspace,
        input,
        output_limit: context.max_output_bytes,
        deadline: context.timeout,
        cancel: &context.cancel,
        environment: &environment,
        isolated_environment: true,
        guard_lock: context.run_directory.as_ref().map(|p| {
            p.join("processes")
                .join(crate::git::digest(context.operation_namespace.as_bytes()))
                .with_extension("lock")
        }),
    })
    .await
}

struct ProcessInvocation<'a> {
    program: &'a str,
    args: &'a [String],
    workspace: &'a Path,
    input: Option<Vec<u8>>,
    output_limit: usize,
    deadline: Duration,
    cancel: &'a CancellationToken,
    environment: &'a [(String, String)],
    isolated_environment: bool,
    guard_lock: Option<std::path::PathBuf>,
}

async fn run_configured(invocation: ProcessInvocation<'_>) -> Result<ProcessOutput> {
    let ProcessInvocation {
        program,
        args,
        workspace,
        input,
        output_limit,
        deadline,
        cancel,
        environment,
        isolated_environment,
        guard_lock,
    } = invocation;
    #[cfg(unix)]
    if let Some(guard) = crate::process_guard::executable() {
        return crate::process_guard::run(
            guard,
            crate::process_guard::Request {
                program: program.into(),
                args: args.to_vec(),
                workspace: workspace.to_owned(),
                input,
                environment: environment.to_vec(),
                limit: output_limit,
                timeout_ms: deadline.as_millis().min(u64::MAX as u128) as u64,
                lock: guard_lock,
            },
            cancel,
        )
        .await;
    }
    #[cfg(not(unix))]
    let _ = guard_lock;
    if cancel.is_cancelled() {
        return Err(Error::new(
            "cancelled",
            "command cancelled before it started",
        ));
    }
    let mut command = CommandWrap::with_new(program, |command| {
        // cmd.exe parses a command string, not a CRT argv array. Escaping its
        // /C payload with Command::args changes embedded quotes into literals.
        #[cfg(windows)]
        let shell = args.len() == 4
            && args[..3] == ["/D", "/S", "/C"]
            && Path::new(program)
                .file_name()
                .and_then(|n| n.to_str())
                .is_some_and(|n| {
                    n.eq_ignore_ascii_case("cmd.exe") || n.eq_ignore_ascii_case("cmd")
                });
        #[cfg(not(windows))]
        let shell = false;
        #[cfg(windows)]
        if shell {
            command.args(&args[..3]).raw_arg(format!("\"{}\"", args[3]));
        }
        if !shell {
            command.args(args.iter().map(|arg| {
                if program == "git" {
                    git_argument(arg)
                } else {
                    arg.clone()
                }
            }));
        }
        command
            .current_dir(workspace)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        for key in PROVIDER_ENV_KEYS {
            command.env_remove(key);
        }
        if program == "git" || isolated_environment {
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
            command.env("GIT_TERMINAL_PROMPT", "0");
        }
        for (key, value) in environment {
            command.env(
                key,
                if key == "GIT_INDEX_FILE" {
                    git_argument(value)
                } else {
                    value.clone()
                },
            );
        }
    });
    command.wrap(KillOnDrop);
    #[cfg(windows)]
    command.wrap(JobObject);
    #[cfg(unix)]
    command.wrap(ProcessGroup::leader());
    let mut child = command
        .spawn()
        .map_err(|error| io_error("start command", error))?;
    let stdin = child.stdin().take();
    let stdout = child
        .stdout()
        .take()
        .ok_or_else(|| Error::new("command_pipe", "missing stdout pipe"))?;
    let stderr = child
        .stderr()
        .take()
        .ok_or_else(|| Error::new("command_pipe", "missing stderr pipe"))?;
    let operation = async {
        let input_write = async move {
            if let Some(mut pipe) = stdin {
                if let Some(input) = input {
                    pipe.write_all(&input).await?;
                }
                pipe.shutdown().await?;
            }
            Ok::<_, io::Error>(())
        };
        let (status, stdout, stderr, ()) = tokio::try_join!(
            child.wait(),
            read_limited(stdout, output_limit),
            read_limited(stderr, output_limit),
            input_write,
        )?;
        Ok::<_, io::Error>(ProcessOutput {
            exit_code: status.code(),
            success: status.success(),
            stdout: String::from_utf8_lossy(&stdout).into_owned(),
            stderr: String::from_utf8_lossy(&stderr).into_owned(),
        })
    };
    let result = tokio::select! {
        biased;
        _ = cancel.cancelled() => Err(Error::new("cancelled", "command cancelled")),
        result = tokio::time::timeout(deadline, operation) => match result {
            Err(_) => Err(Error::new("tool_timeout", "command exceeded its time limit")),
            Ok(Err(error)) if error.kind() == io::ErrorKind::FileTooLarge =>
                Err(Error::new("tool_output_limit", "command exceeded its output limit")),
            Ok(Err(error)) => Err(io_error("run command", error)),
            Ok(Ok(output)) => Ok(output),
        },
    };
    if result.is_err() {
        child
            .start_kill()
            .map_err(|error| io_error("stop command group", error))?;
        tokio::time::timeout(STOP_TIMEOUT, child.wait())
            .await
            .map_err(|_| {
                Error::new(
                    "command_cleanup",
                    "command group did not exit after termination",
                )
            })?
            .map_err(|error| io_error("reap command group", error))?;
    }
    result
}

fn git_argument(value: &str) -> String {
    #[cfg(windows)]
    {
        if let Some(rest) = value.strip_prefix(r"\\?\UNC\") {
            return format!(r"\\{rest}");
        }
        if let Some(rest) = value.strip_prefix(r"\\?\") {
            return rest.to_owned();
        }
    }
    value.to_owned()
}

async fn read_limited(reader: impl AsyncRead + Unpin, limit: usize) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    reader
        .take(limit as u64 + 1)
        .read_to_end(&mut bytes)
        .await?;
    if bytes.len() > limit {
        return Err(io::Error::new(
            io::ErrorKind::FileTooLarge,
            "command output limit",
        ));
    }
    Ok(bytes)
}

pub(crate) fn shell_command(command: &str) -> (String, Vec<String>) {
    #[cfg(windows)]
    {
        (
            std::env::var("COMSPEC").unwrap_or_else(|_| "cmd.exe".into()),
            vec!["/D".into(), "/S".into(), "/C".into(), command.into()],
        )
    }
    #[cfg(not(windows))]
    {
        ("/bin/sh".into(), vec!["-c".into(), command.into()])
    }
}

#[cfg(all(test, windows))]
mod shell_tests {
    use super::*;

    #[tokio::test]
    async fn cmd_preserves_quoted_paths_metacharacters_and_exit_status() {
        let root = tempfile::tempdir().unwrap();
        let directory = root.path().join("path with spaces");
        std::fs::create_dir(&directory).unwrap();
        let text = format!(
            "cd /D \"{}\" && echo \"alpha & beta\" && exit /B 7",
            directory.display()
        );
        let (program, args) = shell_command(&text);
        let result = run_process(
            &program,
            &args,
            root.path(),
            None,
            4096,
            Duration::from_secs(5),
            &CancellationToken::new(),
        )
        .await
        .unwrap();
        assert_eq!(result.exit_code, Some(7));
        assert_eq!(result.stdout.trim(), "\"alpha & beta\"");
        assert!(result.stderr.is_empty());
    }
}
