use crate::{
    options::{Command, Options},
    output::write_json,
};
use mue_core::{Error, Result};
use serde_json::json;
use std::{
    io::{BufRead, BufReader},
    path::Path,
    process::{Command as Process, Stdio},
    time::Duration,
};

pub struct Log {
    file: std::fs::File,
    bytes: u64,
    truncated: bool,
}

impl Log {
    const LIMIT: u64 = 16 * 1024 * 1024;
    pub fn open(path: &Path) -> Result<Self> {
        let mut options = std::fs::OpenOptions::new();
        options.create(true).append(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let file = options
            .open(path)
            .map_err(|e| Error::new("run_log", e.to_string()))?;
        let bytes = file
            .metadata()
            .map_err(|e| Error::new("run_log", e.to_string()))?
            .len();
        Ok(Self {
            file,
            bytes,
            truncated: bytes >= Self::LIMIT,
        })
    }
    pub fn event(&mut self, event: &serde_json::Value) -> Result<()> {
        use std::io::Write;
        if self.truncated {
            return Ok(());
        }
        let mut bytes =
            serde_json::to_vec(event).map_err(|e| Error::new("run_log", e.to_string()))?;
        bytes.push(b'\n');
        if self.bytes + bytes.len() as u64 > Self::LIMIT {
            self.truncated = true;
            bytes=b"{\"type\":\"log_limit\",\"message\":\"Live log capped at 16 MiB; inspect the durable run for final results.\"}\n".to_vec();
        }
        self.file
            .write_all(&bytes)
            .map_err(|e| Error::new("run_log", e.to_string()))?;
        self.bytes += bytes.len() as u64;
        Ok(())
    }
}

pub fn launch(arguments: Vec<String>, options: &Options, path: &Path) -> Result<u8> {
    if !matches!(
        options.command,
        Command::Run { .. } | Command::Ask { .. } | Command::Resume
    ) || options.ephemeral
    {
        return Err(Error::new(
            "usage",
            "--detach requires a durable run, ask, or resume",
        ));
    }
    let path = std::path::absolute(path).map_err(|e| Error::new("run_path", e.to_string()))?;
    let log = path.with_extension("run.log");
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| Error::new("run_path", e.to_string()))?;
    }
    let error_log = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log)
        .map_err(|e| Error::new("run_log", e.to_string()))?;
    let mut literal = false;
    let mut args: Vec<String> = arguments
        .into_iter()
        .filter(|arg| {
            if arg == "--" {
                literal = true;
                return true;
            }
            literal || !matches!(arg.as_str(), "--detach" | "--json")
        })
        .collect();
    let insertion = args.iter().position(|a| a == "--").unwrap_or(args.len());
    args.splice(
        insertion..insertion,
        [
            "--run-file".into(),
            path.to_string_lossy().into_owned(),
            "--background-log".into(),
            log.to_string_lossy().into_owned(),
            "--events".into(),
        ],
    );
    let mut command =
        Process::new(std::env::current_exe().map_err(|e| Error::new("executable", e.to_string()))?);
    command
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::from(error_log));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0000_0008 | 0x0000_0200);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    #[cfg(windows)]
    let inheritance = WindowsStdioInheritance::block()?;
    let spawned = command
        .spawn()
        .map_err(|e| Error::new("detach", e.to_string()));
    #[cfg(windows)]
    drop(inheritance);
    let mut child = spawned?;
    let output = child
        .stdout
        .take()
        .ok_or_else(|| Error::new("detach", "missing readiness pipe"))?;
    let (sender, receiver) = std::sync::mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let mut line = String::new();
        let result = BufReader::new(output).read_line(&mut line).map(|_| line);
        let _ = sender.send(result);
    });
    let ready = receiver.recv_timeout(Duration::from_secs(45));
    let ready = match ready {
        Ok(Ok(line)) if !line.is_empty() => serde_json::from_str::<serde_json::Value>(&line)
            .map_err(|_| Error::new("detach", "invalid supervisor readiness response")),
        _ => Err(Error::new(
            "detach",
            format!("supervisor did not start; inspect {}", log.display()),
        )),
    };
    let ready = match ready {
        Ok(value) if value["type"] == "run_ready" => value,
        _ => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(Error::new(
                "detach",
                format!("supervisor startup failed; inspect {}", log.display()),
            ));
        }
    };
    if options.json {
        write_json(&json!({"run_id":ready["run_id"],"pid":child.id(),"run_file":path,"log":log}))?;
    } else {
        println!("μe running in background · PID {}", child.id());
        println!("Run: {}\nLog: {}", path.display(), log.display());
        println!(
            "Watch: mue status --run-file \"{}\" --watch",
            path.display()
        );
    }
    Ok(0)
}

// The launcher runs before the async runtime starts. Only the child's explicit
// stdio handles should be inherited, not a caller's capture pipes: inherited
// extra pipe handles would keep `subprocess.communicate()` open until run end.
#[cfg(windows)]
struct WindowsStdioInheritance(Vec<(windows_sys::Win32::Foundation::HANDLE, u32)>);

#[cfg(windows)]
impl WindowsStdioInheritance {
    fn block() -> Result<Self> {
        use windows_sys::Win32::{
            Foundation::{
                GetHandleInformation, HANDLE_FLAG_INHERIT, INVALID_HANDLE_VALUE,
                SetHandleInformation,
            },
            System::Console::{
                GetStdHandle, STD_ERROR_HANDLE, STD_INPUT_HANDLE, STD_OUTPUT_HANDLE,
            },
        };
        let mut guard = Self(Vec::new());
        for kind in [STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE] {
            // SAFETY: these APIs inspect process-owned standard handles. The
            // flag is restored before another thread or command is started.
            let handle = unsafe { GetStdHandle(kind) };
            if handle.is_null() || handle == INVALID_HANDLE_VALUE {
                continue;
            }
            let mut flags = 0;
            // SAFETY: `flags` is a valid writable DWORD and handle is live.
            if unsafe { GetHandleInformation(handle, &mut flags) } == 0 {
                continue;
            }
            guard.0.push((handle, flags));
            // SAFETY: only this live handle's inheritable flag is changed.
            if unsafe { SetHandleInformation(handle, HANDLE_FLAG_INHERIT, 0) } == 0 {
                return Err(Error::new(
                    "detach",
                    "could not isolate standard-handle inheritance",
                ));
            }
        }
        Ok(guard)
    }
}

#[cfg(windows)]
impl Drop for WindowsStdioInheritance {
    fn drop(&mut self) {
        use windows_sys::Win32::Foundation::{HANDLE_FLAG_INHERIT, SetHandleInformation};
        for (handle, flags) in &self.0 {
            // SAFETY: handles remain owned by this process; restore the saved
            // inheritance bit without closing or transferring their ownership.
            unsafe {
                SetHandleInformation(*handle, HANDLE_FLAG_INHERIT, *flags & HANDLE_FLAG_INHERIT)
            };
        }
    }
}
