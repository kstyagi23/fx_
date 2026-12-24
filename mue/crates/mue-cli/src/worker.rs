use crate::{
    Host,
    output::{Output, OutputMode, write_json},
};
use mue_core::{Engine, Error, Result};
use mue_runtime::{CancellationToken, run_turn};
use serde::Deserialize;
use serde_json::json;
use tokio::io::{AsyncBufRead, AsyncBufReadExt, BufReader};

const INPUT_QUEUE_LENGTH: usize = 8;

#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum Input {
    Prompt { text: String },
    Resume,
    Reset,
    Cancel,
    Status,
    Shutdown,
}

pub async fn run(host: &mut Host, shutdown: CancellationToken) -> Result<u8> {
    let (sender, mut receiver) = tokio::sync::mpsc::channel(INPUT_QUEUE_LENGTH);
    let prompt_bytes = host.engine.config().limits.max_prompt_bytes;
    let reader = tokio::spawn(async move {
        let mut stdin = BufReader::new(tokio::io::stdin());
        loop {
            let line = match read_line(&mut stdin, prompt_bytes).await {
                Ok(Some(line)) => line,
                Ok(None) => break,
                Err(error) => {
                    let _ = sender.send(Err(error)).await;
                    break;
                }
            };
            let input = serde_json::from_str(&line)
                .map_err(|_| Error::new("worker_input", "invalid worker command"));
            if sender.send(input).await.is_err() {
                break;
            }
        }
    });
    let result = worker_loop(host, &shutdown, &mut receiver).await;
    reader.abort();
    let _ = reader.await;
    result
}

async fn worker_loop(
    host: &mut Host,
    shutdown: &CancellationToken,
    receiver: &mut tokio::sync::mpsc::Receiver<Result<Input>>,
) -> Result<u8> {
    write_json(&json!({
        "type":"ready", "version":env!("CARGO_PKG_VERSION"), "backend":"native",
        "model":host.engine.config().model, "tool_count":host.tools.definitions().len()
    }))?;
    loop {
        let input = tokio::select! {
            _ = shutdown.cancelled() => return Ok(0),
            input = receiver.recv() => match input {
                Some(Ok(input)) => input,
                Some(Err(error)) => { write_json(&json!({"type":"error","error":error}))?; continue; }
                None => return Ok(0),
            }
        };
        match input {
            Input::Shutdown => return Ok(0),
            Input::Status => {
                write_json(
                    &json!({"type":"status","active":host.engine.is_active(),"messages":host.engine.messages().len()}),
                )?;
                continue;
            }
            Input::Cancel => {
                write_json(&json!({"type":"idle"}))?;
                continue;
            }
            Input::Reset => {
                host.engine = Engine::new(host.engine.config().clone(), host.tools.definitions())?;
                if let Some(store) = &host.store {
                    store.save(&host.engine)?;
                }
                write_json(&json!({"type":"reset"}))?;
                continue;
            }
            Input::Prompt { text } => {
                host.run_options.resumed = false;
                if let Err(error) = host.engine.submit(&text) {
                    write_json(&json!({"type":"error","error":error}))?;
                    continue;
                }
            }
            Input::Resume => {
                if !host.engine.is_active() {
                    write_json(
                        &json!({"type":"error","error":{"code":"session_idle","message":"no interrupted turn"}}),
                    )?;
                    continue;
                }
                host.engine.recover()?;
                host.run_options.resumed = true;
            }
        }
        let mut context = host.context.clone();
        context.cancel = shutdown.child_token();
        let current_cancel = context.cancel.clone();
        let mut output = Output::new(OutputMode::Events, current_cancel.clone());
        let mut emit = |event| output.event(event);
        let turn = run_turn(
            &mut host.engine,
            &host.provider,
            &host.tools,
            &context,
            host.store.as_ref(),
            &host.run_options,
            &mut emit,
        );
        tokio::pin!(turn);
        let mut exiting = false;
        let result = loop {
            tokio::select! {
                result = &mut turn => break result,
                input = receiver.recv(), if !exiting => match input {
                    Some(Ok(Input::Cancel)) => current_cancel.cancel(),
                    Some(Ok(Input::Shutdown)) | None => {
                        current_cancel.cancel();
                        exiting = true;
                    }
                    Some(Ok(Input::Status)) => write_json(&json!({"type":"status","active":true}))?,
                    Some(Err(error)) => write_json(&json!({"type":"error","error":error}))?,
                    Some(Ok(_)) => write_json(&json!({"type":"error","error":{"code":"busy","message":"wait for turn_end before another task"}}))?,
                }
            }
        };
        if let Err(error) = result {
            write_json(&json!({"type":"error","error":error}))?;
        }
        if exiting {
            return Ok(0);
        }
    }
}

pub async fn read_line(
    reader: &mut (impl AsyncBufRead + Unpin),
    prompt_bytes: usize,
) -> Result<Option<String>> {
    // Allow JSON framing and common escapes without making queued input
    // unbounded. The engine independently limits the decoded UTF-8 text.
    let max_line =
        (2 * prompt_bytes.min(mue_control::MAX_ROOT_PROMPT_BYTES) + 1024).max(256 * 1024);
    let mut bytes = Vec::new();
    loop {
        let available = reader
            .fill_buf()
            .await
            .map_err(|_| Error::new("stdin", "could not read worker input"))?;
        if available.is_empty() {
            if bytes.is_empty() {
                return Ok(None);
            }
            break;
        }
        let count = available
            .iter()
            .position(|&byte| byte == b'\n')
            .map_or(available.len(), |index| index + 1);
        if bytes.len() + count > max_line {
            return Err(Error::new(
                "input_limit",
                "worker input line exceeds its byte limit",
            ));
        }
        let newline = available[count - 1] == b'\n';
        bytes.extend_from_slice(&available[..count]);
        reader.consume(count);
        if newline {
            break;
        }
    }
    String::from_utf8(bytes)
        .map(Some)
        .map_err(|_| Error::new("stdin", "worker input must be UTF-8"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn worker_bounds_escaped_lines_separately_from_decoded_prompts() {
        for (prompt, bound) in [
            (65_536, 256 * 1024),
            (393_216, 2 * 393_216 + 1024),
            (8 * 1024 * 1024, 2 * 1024 * 1024 + 1024),
        ] {
            let line = format!("{}\n", "x".repeat(bound - 1));
            let input = format!("{line}tail");
            let mut reader = BufReader::with_capacity(317, input.as_bytes());
            assert_eq!(
                read_line(&mut reader, prompt).await.unwrap(),
                Some(line.clone())
            );
            assert_eq!(
                read_line(&mut reader, prompt).await.unwrap().as_deref(),
                Some("tail")
            );
            assert!(read_line(&mut reader, prompt).await.unwrap().is_none());
            let extra = format!("x{line}");
            assert_eq!(
                read_line(&mut extra.as_bytes(), prompt)
                    .await
                    .unwrap_err()
                    .code,
                "input_limit"
            );
        }
        let mut bad = &[0xff, b'\n'][..];
        assert_eq!(read_line(&mut bad, 65_536).await.unwrap_err().code, "stdin");
    }
}
