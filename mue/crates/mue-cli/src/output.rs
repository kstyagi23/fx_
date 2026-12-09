use mue_core::{Error, Event, Result};
use mue_runtime::CancellationToken;
use std::io::Write;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum OutputMode {
    Text,
    Json,
    Events,
}

pub struct Output {
    mode: OutputMode,
    failed: bool,
    cancel: CancellationToken,
}

impl Output {
    pub fn new(mode: OutputMode, cancel: CancellationToken) -> Self {
        Self {
            mode,
            failed: false,
            cancel,
        }
    }

    pub fn event(&mut self, event: Event) {
        let result = match self.mode {
            OutputMode::Events => write_json(&event),
            OutputMode::Json => Ok(()),
            OutputMode::Text => match event {
                Event::TextDelta { delta } => {
                    let safe: String = delta
                        .chars()
                        .filter(|c| !c.is_control() || matches!(c, '\n' | '\t'))
                        .collect();
                    let mut stdout = std::io::stdout().lock();
                    stdout
                        .write_all(safe.as_bytes())
                        .and_then(|_| stdout.flush())
                        .map_err(|_| Error::new("stdout", "output reader disconnected"))
                }
                Event::ModelRetry { attempt, delay_ms } => {
                    eprintln!("\nRetrying model request, attempt {attempt}, in {delay_ms} ms.");
                    Ok(())
                }
                Event::ToolStart { name, .. } => {
                    eprintln!("Tool: {name}");
                    Ok(())
                }
                Event::CompactionStart { .. } => {
                    eprintln!("Compacting context...");
                    Ok(())
                }
                _ => Ok(()),
            },
        };
        if result.is_err() {
            self.failed = true;
            self.cancel.cancel();
        }
    }

    pub fn check(&self) -> Result<()> {
        if self.failed {
            Err(Error::new("stdout", "output reader disconnected"))
        } else {
            Ok(())
        }
    }
}

pub fn write_json(value: &impl serde::Serialize) -> Result<()> {
    let mut stdout = std::io::stdout().lock();
    serde_json::to_writer(&mut stdout, value)
        .map_err(|_| Error::new("stdout", "could not write JSON output"))?;
    stdout
        .write_all(b"\n")
        .and_then(|_| stdout.flush())
        .map_err(|_| Error::new("stdout", "output reader disconnected"))
}
