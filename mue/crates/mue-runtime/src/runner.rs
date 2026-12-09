use crate::{ModelProvider, SessionStore, ToolContext, ToolRegistry};
use mue_core::{
    Action, Completion, Engine, Error, Event, Failure, ModelRequest, RequestPurpose, Result,
    RetryPolicy, RunResult, ToolOutput,
};
use std::time::Duration;

#[derive(Clone)]
pub struct RunOptions {
    pub retries: RetryPolicy,
    pub timeout: Duration,
    pub resumed: bool,
}

impl Default for RunOptions {
    fn default() -> Self {
        Self {
            retries: RetryPolicy::default(),
            timeout: Duration::from_secs(300),
            resumed: false,
        }
    }
}

pub async fn run_turn(
    engine: &mut Engine,
    provider: &dyn ModelProvider,
    tools: &ToolRegistry,
    context: &ToolContext,
    store: Option<&SessionStore>,
    options: &RunOptions,
    emit: &mut (dyn FnMut(Event) + Send),
) -> Result<RunResult> {
    let mut context = context.clone();
    context.cancel = context.cancel.child_token();
    let cancellation = context.cancel.clone();
    let drive = drive(engine, provider, tools, &context, store, options, emit);
    tokio::pin!(drive);
    tokio::select! {
        result = &mut drive => result,
        _ = tokio::time::sleep(options.timeout) => {
            cancellation.cancel();
            let _ = drive.await?;
            Err(Error::new("turn_timeout", "turn exceeded its total time budget"))
        }
    }
}

async fn drive(
    engine: &mut Engine,
    provider: &dyn ModelProvider,
    tools: &ToolRegistry,
    context: &ToolContext,
    store: Option<&SessionStore>,
    options: &RunOptions,
    emit: &mut (dyn FnMut(Event) + Send),
) -> Result<RunResult> {
    save(store, engine)?;
    emit(Event::TurnStart {
        resumed: options.resumed,
    });
    loop {
        if context.cancel.is_cancelled() {
            return cancel(engine, store, emit);
        }
        let action = engine.next_action()?;
        save(store, engine)?;
        match action {
            Action::Model { request } => {
                let compacting = request.purpose == RequestPurpose::Compaction;
                if compacting {
                    let from = engine.checkpoint().map_or(0, |c| c.through);
                    emit(Event::CompactionStart {
                        from_message: from + 1,
                        through_message: from + request.omitted_messages,
                    });
                } else {
                    emit(Event::ModelStart {
                        step: engine.steps() + 1,
                    });
                }
                if !compacting && request.omitted_messages > 0 {
                    emit(Event::ContextWindow {
                        omitted_messages: request.omitted_messages,
                    });
                }
                let mut model_emit = |event| {
                    if !compacting
                        || !matches!(
                            event,
                            Event::TextDelta { .. }
                                | Event::ReasoningDelta { .. }
                                | Event::TextReset { .. }
                        )
                    {
                        emit(event);
                    }
                };
                let result = request_model(
                    provider,
                    &request,
                    engine.config().limits.max_output_bytes,
                    context,
                    options,
                    &mut model_emit,
                )
                .await;
                match result {
                    Ok(completion) => {
                        engine.accept_model(completion)?;
                        if compacting && let Some(checkpoint) = engine.checkpoint() {
                            emit(Event::CompactionEnd {
                                through_message: checkpoint.through,
                                summary_bytes: checkpoint.summary.len(),
                            });
                        }
                    }
                    Err(error) if error.code == "cancelled" => return cancel(engine, store, emit),
                    Err(error) if error.code == "model_context_overflow" => {
                        engine.context_overflow()?;
                        emit(Event::Notice {
                            message: "Provider context limit reached; compacting before retry."
                                .into(),
                        });
                    }
                    Err(error) => return Err(error),
                }
            }
            Action::Tool { call } => {
                emit(Event::ToolStart {
                    id: call.id.clone(),
                    name: call.name.clone(),
                });
                let result = tools
                    .execute(&call.name, &call.id, &call.arguments, context)
                    .await;
                let output = match result {
                    Ok(output) => output,
                    Err(error) if error.code == "cancelled" => return cancel(engine, store, emit),
                    Err(error) => ToolOutput::failure(error.to_string()),
                };
                let is_error = output.is_error;
                engine.accept_tool(&call.id, output)?;
                save(store, engine)?;
                emit(Event::ToolEnd {
                    id: call.id,
                    name: call.name,
                    is_error,
                });
            }
            Action::Done { result } => {
                emit(Event::TurnEnd {
                    result: result.clone(),
                });
                return Ok(result);
            }
        }
        save(store, engine)?;
    }
}

async fn request_model(
    provider: &dyn ModelProvider,
    request: &ModelRequest,
    max_output_bytes: usize,
    context: &ToolContext,
    options: &RunOptions,
    emit: &mut (dyn FnMut(Event) + Send),
) -> Result<Completion> {
    let mut attempt = 1;
    loop {
        let failure = match provider
            .complete(request, max_output_bytes, &context.cancel, emit)
            .await
        {
            Ok(completion) => return Ok(completion),
            Err(failure) => failure,
        };
        if failure.kind == Failure::Cancelled {
            return Err(failure.error);
        }
        let Some(delay_ms) =
            options
                .retries
                .delay_ms(attempt, failure.kind, failure.retry_after_ms)
        else {
            return Err(failure.error);
        };
        emit(Event::TextReset {
            attempt: attempt + 1,
        });
        emit(Event::ModelRetry {
            attempt: attempt + 1,
            delay_ms,
        });
        tokio::select! {
            _ = context.cancel.cancelled() => return Err(Error::new("cancelled", "cancelled during model retry")),
            _ = tokio::time::sleep(Duration::from_millis(delay_ms)) => {}
        }
        attempt += 1;
    }
}

fn save(store: Option<&SessionStore>, engine: &Engine) -> Result<()> {
    if let Some(store) = store {
        store.save(engine)?;
    }
    Ok(())
}

fn cancel(
    engine: &mut Engine,
    store: Option<&SessionStore>,
    emit: &mut (dyn FnMut(Event) + Send),
) -> Result<RunResult> {
    let result = engine.cancel()?;
    save(store, engine)?;
    emit(Event::TurnEnd {
        result: result.clone(),
    });
    Ok(result)
}
