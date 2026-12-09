//! Unix process-tree lifeline. The small native guardian survives a supervisor
//! crash long enough to observe pipe EOF, cancel the owned process group, and
//! reap it. Embedders can opt in by supplying the installed μe executable.
#[cfg(unix)]
mod unix {
    use crate::process::{ProcessOutput, run_process_with_env};
    use crate::{CancellationToken, ToolContext};
    use mue_core::{Error, Result};
    use serde::{Deserialize, Serialize};
    use std::{
        io::{BufRead, Write},
        path::{Path, PathBuf},
        process::Stdio,
        sync::OnceLock,
        time::Duration,
    };
    use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};

    static GUARD: OnceLock<PathBuf> = OnceLock::new();

    pub fn configure(path: PathBuf) {
        let _ = GUARD.set(path);
    }
    pub fn executable() -> Option<&'static Path> {
        GUARD.get().map(PathBuf::as_path)
    }

    #[derive(Serialize, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Request {
        pub program: String,
        pub args: Vec<String>,
        pub workspace: PathBuf,
        pub input: Option<Vec<u8>>,
        pub environment: Vec<(String, String)>,
        pub limit: usize,
        pub timeout_ms: u64,
        pub lock: Option<PathBuf>,
    }

    pub async fn run(
        path: &Path,
        request: Request,
        cancel: &CancellationToken,
    ) -> Result<ProcessOutput> {
        let mut header = serde_json::to_vec(&request)
            .map_err(|_| Error::new("command_guard", "could not encode guard request"))?;
        if header.len() > 4 * 1024 * 1024 {
            return Err(Error::new("command_guard", "guard request exceeds 4 MiB"));
        }
        header.push(b'\n');
        let mut command = tokio::process::Command::new(path);
        command
            .arg("__mue_process_guard")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        for key in crate::process::PROVIDER_ENV_KEYS {
            command.env_remove(key);
        }
        let mut child = command
            .spawn()
            .map_err(|e| crate::io_error("start process guardian", e))?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| Error::new("command_guard", "missing lifeline"))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| Error::new("command_guard", "missing output"))?;
        let stderr = child
            .stderr
            .take()
            .ok_or_else(|| Error::new("command_guard", "missing error output"))?;
        let operation = async {
            let input = async {
                let mut pipe = stdin;
                pipe.write_all(&header).await?;
                Ok::<_, std::io::Error>(pipe)
            };
            // Keep the returned stdin pipe alive until the guardian exits.
            let (status, stdout, stderr, _lifeline) = tokio::try_join!(
                child.wait(),
                limited(stdout, request.limit),
                limited(stderr, request.limit),
                input,
            )?;
            Ok::<_, std::io::Error>(ProcessOutput {
                exit_code: status.code(),
                success: status.success(),
                stdout: String::from_utf8_lossy(&stdout).into_owned(),
                stderr: String::from_utf8_lossy(&stderr).into_owned(),
            })
        };
        let result = tokio::select! {
            biased;
            _=cancel.cancelled()=>Err(Error::new("cancelled","command cancelled")),
            result=tokio::time::timeout(Duration::from_millis(request.timeout_ms),operation)=>match result {
                Ok(Ok(value))=>Ok(value),
                Ok(Err(error)) if error.kind()==std::io::ErrorKind::FileTooLarge=>Err(Error::new("tool_output_limit","command exceeded its output limit")),
                Ok(Err(error))=>Err(crate::io_error("run guarded command",error)),
                Err(_)=>Err(Error::new("tool_timeout","command exceeded its time limit")),
            },
        };
        if result.is_err()
            && tokio::time::timeout(Duration::from_secs(6), child.wait())
                .await
                .is_err()
        {
            let _ = child.kill().await;
            return Err(Error::new(
                "command_cleanup",
                "process guardian did not finish cleanup",
            ));
        }
        result
    }

    async fn limited(reader: impl AsyncRead + Unpin, limit: usize) -> std::io::Result<Vec<u8>> {
        let mut bytes = Vec::new();
        reader
            .take(limit as u64 + 1)
            .read_to_end(&mut bytes)
            .await?;
        if bytes.len() > limit {
            return Err(std::io::Error::new(
                std::io::ErrorKind::FileTooLarge,
                "command output limit",
            ));
        }
        Ok(bytes)
    }

    pub fn main() -> u8 {
        let result = (|| -> Result<ProcessOutput> {
            let mut reader = std::io::BufReader::new(std::io::stdin());
            let mut header = Vec::new();
            std::io::Read::take(&mut reader, 4 * 1024 * 1024 + 1)
                .read_until(b'\n', &mut header)
                .map_err(|e| crate::io_error("read process request", e))?;
            if header.len() > 4 * 1024 * 1024 || header.last() != Some(&b'\n') {
                return Err(Error::new(
                    "command_guard",
                    "incomplete or oversized request",
                ));
            }
            let request: Request = serde_json::from_slice(&header)
                .map_err(|_| Error::new("command_guard", "invalid request"))?;
            if request.limit > 16 * 1024 * 1024
                || request.timeout_ms == 0
                || request.timeout_ms > 365 * 24 * 60 * 60 * 1000
            {
                return Err(Error::new("command_guard", "invalid process bounds"));
            }
            let cancel = CancellationToken::new();
            let _lease = if let Some(path) = &request.lock {
                if let Some(parent) = path.parent() {
                    std::fs::create_dir_all(parent)
                        .map_err(|e| crate::io_error("create process lease directory", e))?;
                }
                let file = std::fs::OpenOptions::new()
                    .create(true)
                    .truncate(false)
                    .read(true)
                    .write(true)
                    .open(path)
                    .map_err(|e| crate::io_error("open process lease", e))?;
                file.try_lock().map_err(|_| {
                    Error::new("command_owner", "another command owns this operation")
                })?;
                Some(file)
            } else {
                None
            };
            let monitor = cancel.clone();
            std::thread::Builder::new()
                .name("mue-lifeline".into())
                .spawn(move || {
                    let mut byte = [0u8; 1];
                    let _ = std::io::Read::read(&mut reader, &mut byte);
                    monitor.cancel();
                })
                .map_err(|e| crate::io_error("start lifeline monitor", e))?;
            let mut context = ToolContext::new(&request.workspace, cancel)?;
            context.timeout = Duration::from_millis(request.timeout_ms);
            context.max_output_bytes = request.limit;
            let runtime = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .max_blocking_threads(4)
                .build()
                .map_err(|e| crate::io_error("start process runtime", e))?;
            let result = runtime.block_on(run_process_with_env(
                &request.program,
                &request.args,
                &request.workspace,
                request.input,
                &request.environment,
                &context,
            ));
            runtime.shutdown_timeout(Duration::from_millis(100));
            result
        })();
        match result {
            Ok(output) => {
                let _ = std::io::stdout().write_all(output.stdout.as_bytes());
                let _ = std::io::stderr().write_all(output.stderr.as_bytes());
                output
                    .exit_code
                    .filter(|c| (0..=255).contains(c))
                    .unwrap_or(1) as u8
            }
            Err(error) => {
                eprintln!("{error}");
                1
            }
        }
    }
}

#[cfg(unix)]
pub(crate) use unix::{Request, executable, run};
#[cfg(unix)]
pub use unix::{configure as configure_process_guard, main as process_guard_main};

#[cfg(not(unix))]
pub fn configure_process_guard(_path: std::path::PathBuf) {}
#[cfg(not(unix))]
pub fn process_guard_main() -> u8 {
    1
}

pub(crate) async fn reconcile(context: &crate::ToolContext) -> mue_core::Result<()> {
    #[cfg(unix)]
    if let Some(directory) = &context.run_directory {
        let path = directory
            .join("processes")
            .join(crate::git::digest(context.operation_namespace.as_bytes()))
            .with_extension("lock");
        if path.exists() {
            let wait = tokio::task::spawn_blocking(move || {
                let file = std::fs::OpenOptions::new()
                    .read(true)
                    .write(true)
                    .open(path)
                    .map_err(|e| crate::io_error("open prior process lease", e))?;
                file.lock()
                    .map_err(|e| crate::io_error("wait for prior process cleanup", e))?;
                Ok::<_, mue_core::Error>(file)
            });
            let lease = tokio::time::timeout(std::time::Duration::from_secs(6), wait)
                .await
                .map_err(|_| {
                    mue_core::Error::new(
                        "command_cleanup",
                        "prior process cleanup has not finished; run left paused",
                    )
                })?
                .map_err(|_| mue_core::Error::new("command_cleanup", "cleanup waiter stopped"))??;
            drop(lease);
        }
    }
    #[cfg(not(unix))]
    let _ = context;
    Ok(())
}
