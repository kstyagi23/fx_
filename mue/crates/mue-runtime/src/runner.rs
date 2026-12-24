use crate::{ModelProvider, SessionStore, ToolContext, ToolRegistry};
use mue_core::{
    Action, Engine, Error, Event, Failure, RequestPurpose, Result, RetryPolicy, RunResult,
    StopReason, ToolOutput,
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
    options.retries.validate()?;
    let mut context = context.clone();
    // The saved session can have a smaller budget than the current host.
    // Paginate at the source so JSON and continuation offsets remain usable.
    context.max_output_bytes = context
        .max_output_bytes
        .min(engine.config().limits.max_tool_result_bytes);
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
        let wait = engine
            .retry_ready_at_ms()
            .saturating_sub(crate::managed::now_ms());
        if wait > 0 {
            tokio::select! {
                _ = context.cancel.cancelled() => return cancel(engine, store, emit),
                _ = tokio::time::sleep(Duration::from_millis(wait.min(86_400_000))) => {}
            }
            if engine.retry_ready_at_ms() > crate::managed::now_ms() {
                continue;
            }
        }
        engine.clear_retry_wait();
        let from = engine.checkpoint().map_or(0, |c| c.through);
        let action = engine.next_action()?;
        save(store, engine)?;
        if let Some(checkpoint) = engine.checkpoint().filter(|c| c.through > from) {
            // The core retained the visible transcript without an extra call.
            emit(Event::CompactionStart {
                from_message: from + 1,
                through_message: checkpoint.through,
            });
            emit(Event::CompactionEnd {
                through_message: checkpoint.through,
                summary_bytes: checkpoint.summary.len(),
            });
        }
        match action {
            Action::Model { request } => {
                let compacting = request.purpose == RequestPurpose::Compaction;
                if compacting {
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
                let result = provider
                    .complete(
                        &request,
                        engine.config().limits.max_output_bytes,
                        &context.cancel,
                        &mut model_emit,
                    )
                    .await;
                match result {
                    Ok(completion) => {
                        if let Err(error) = engine.accept_model(completion) {
                            if let Some(delay_ms) =
                                engine.retry_compaction(&error, crate::managed::now_ms())?
                            {
                                emit(Event::Notice {
                                    message: format!(
                                        "Repairing rejected checkpoint after {delay_ms} ms: {error}"
                                    ),
                                });
                                save(store, engine)?;
                                continue;
                            }
                            return Err(error);
                        }
                        if compacting && let Some(checkpoint) = engine.checkpoint() {
                            emit(Event::CompactionEnd {
                                through_message: checkpoint.through,
                                summary_bytes: checkpoint.summary.len(),
                            });
                        }
                    }
                    Err(failure) if failure.kind == Failure::Cancelled => {
                        return cancel(engine, store, emit);
                    }
                    Err(failure) if failure.kind == Failure::ContextLength => {
                        engine.context_overflow_at(crate::managed::now_ms())?;
                        emit(Event::Notice {
                            message: "Provider context limit reached; compacting before retry."
                                .into(),
                        });
                    }
                    Err(failure) => {
                        if let Some(delay_ms) = engine.schedule_model_retry(
                            &options.retries,
                            failure.kind,
                            failure.retry_after_ms,
                            crate::managed::now_ms(),
                        )? {
                            emit(Event::TextReset {
                                attempt: engine.retry_count() + 1,
                            });
                            emit(Event::ModelRetry {
                                attempt: engine.retry_count() + 1,
                                delay_ms,
                            });
                        } else {
                            return Err(failure.error);
                        }
                    }
                }
            }
            Action::Tool { call } => {
                emit(Event::ToolStart {
                    id: call.id.clone(),
                    name: call.name.clone(),
                });
                // Reopening with more tools installed must not grant a saved
                // conversation new capabilities through a hallucinated call.
                let result = if engine.tools().iter().any(|tool| tool.name == call.name) {
                    tools
                        .execute(&call.name, &call.id, &call.arguments, context)
                        .await
                } else {
                    Err(Error::new(
                        "tool_denied",
                        "tool is not in this session's capability registry",
                    ))
                };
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
                if result.stop_reason == StopReason::MaxSteps
                    && let Some(delay_ms) = engine.extend_step_limit(crate::managed::now_ms())?
                {
                    emit(Event::Notice {
                        message: format!(
                            "Continuing preserved task after {delay_ms} ms; step allowance {}.",
                            engine.step_limit()
                        ),
                    });
                    save(store, engine)?;
                    continue;
                }
                emit(Event::TurnEnd {
                    result: result.clone(),
                });
                return Ok(result);
            }
        }
        save(store, engine)?;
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
