use mue_core::{
    Completion, Error, Event, FinishReason, ModelRequest, Result, Role, ToolCall, Usage,
};
use serde_json::{Value, json};

pub(crate) fn request_body(request: &ModelRequest, temperature: Option<f64>) -> Value {
    let mut input = Vec::new();
    for message in &request.messages {
        match message.role {
            Role::Tool => input.push(json!({
                "type":"function_call_output", "call_id":message.tool_call_id, "output":message.content
            })),
            Role::Assistant if !message.response_items.is_empty() => {
                input.extend(message.response_items.iter().cloned());
            }
            Role::Assistant => {
                if !message.content.is_empty() {
                    input.push(json!({"role":"assistant", "content":message.content}));
                }
                for call in &message.tool_calls {
                    input.push(json!({"type":"function_call", "call_id":call.id, "name":call.name, "arguments":call.arguments}));
                }
            }
            Role::User => input.push(json!({"role":"user", "content":message.content})),
        }
    }
    let mut body = json!({
        "model":request.model, "input":input, "stream":true, "store":false,
        "max_output_tokens":request.max_output_tokens,
        "include":["reasoning.encrypted_content"], "truncation":"disabled"
    });
    if !request.instructions.is_empty() {
        body["instructions"] = json!(request.instructions);
    }
    if let Some(reasoning) = &request.model_options.reasoning {
        body["reasoning"] = json!(reasoning);
    }
    if let Some(temperature) = temperature {
        body["temperature"] = json!(temperature);
    }
    if !request.tools.is_empty() {
        body["tools"] = json!(
            request
                .tools
                .iter()
                .map(|tool| json!({
                    "type":"function", "name":tool.name, "description":tool.description,
                    "parameters":tool.input_schema, "strict":false
                }))
                .collect::<Vec<_>>()
        );
        body["tool_choice"] = json!("auto");
    }
    for (key, value) in &request.model_options.parameters {
        if request.purpose == mue_core::RequestPurpose::Compaction
            && matches!(key.as_str(), "response_format" | "text" | "stop")
        {
            continue;
        }
        body[key] = value.clone();
    }
    body
}

/// Only terminal response objects authorize tool execution. Deltas provide UI
/// feedback; the terminal output supplies authoritative ordered replay items.
pub(crate) struct ResponsesAccumulator {
    text: String,
    reasoning: String,
    streamed_bytes: usize,
    limit: usize,
    completion: Option<Completion>,
}

impl ResponsesAccumulator {
    pub(crate) fn new(limit: usize) -> Self {
        Self {
            text: String::new(),
            reasoning: String::new(),
            streamed_bytes: 0,
            limit,
            completion: None,
        }
    }

    pub(crate) fn is_terminal(&self) -> bool {
        self.completion.is_some()
    }

    pub(crate) fn push_value(
        &mut self,
        value: Value,
        emit: &mut (dyn FnMut(Event) + Send),
    ) -> Result<()> {
        if self.completion.is_some() {
            return Err(Error::new(
                "invalid_response",
                "duplicate terminal response",
            ));
        }
        match value["type"].as_str() {
            Some("error" | "response.failed") => {
                return Err(Error::new(
                    "model_stream_error",
                    "model reported a Responses error",
                ));
            }
            Some("response.output_text.delta" | "response.refusal.delta") => {
                let delta = value["delta"].as_str().ok_or_else(invalid)?;
                self.account(delta.len())?;
                self.text.push_str(delta);
                emit(Event::TextDelta {
                    delta: delta.into(),
                });
            }
            Some("response.reasoning_summary_text.delta" | "response.reasoning_text.delta") => {
                let delta = value["delta"].as_str().ok_or_else(invalid)?;
                self.account(delta.len())?;
                self.reasoning.push_str(delta);
                emit(Event::ReasoningDelta {
                    delta: delta.into(),
                });
            }
            Some("response.function_call_arguments.delta") => {
                self.account(value["delta"].as_str().ok_or_else(invalid)?.len())?;
            }
            Some("response.completed" | "response.incomplete") => {
                self.accept_response(&value["response"], emit)?;
            }
            _ if value["object"] == "response"
                || (value.get("status").is_some() && value.get("output").is_some()) =>
            {
                self.accept_response(&value, emit)?;
            }
            _ => {}
        }
        Ok(())
    }

    fn account(&mut self, bytes: usize) -> Result<()> {
        self.streamed_bytes = self.streamed_bytes.saturating_add(bytes);
        if self.streamed_bytes > self.limit {
            return Err(Error::new(
                "model_output_limit",
                "model output exceeded its byte budget",
            ));
        }
        Ok(())
    }

    fn accept_response(
        &mut self,
        value: &Value,
        emit: &mut (dyn FnMut(Event) + Send),
    ) -> Result<()> {
        let mut finish_reason = match value["status"].as_str() {
            Some("completed") => FinishReason::Stop,
            Some("incomplete") => match value["incomplete_details"]["reason"].as_str() {
                Some("max_output_tokens") => FinishReason::Length,
                Some("content_filter") => FinishReason::Refused,
                _ => {
                    return Err(Error::new(
                        "incomplete_stream",
                        "Responses ended with an unsupported incomplete reason",
                    ));
                }
            },
            Some("failed" | "cancelled") => {
                return Err(Error::new(
                    "model_stream_error",
                    "Responses request failed or was cancelled",
                ));
            }
            _ => {
                return Err(Error::new(
                    "incomplete_stream",
                    "Responses did not reach a terminal status",
                ));
            }
        };
        let output = value["output"].as_array().ok_or_else(invalid)?;
        if output.len() > 512
            || serde_json::to_vec(output).map_err(|_| invalid())?.len() > self.limit
        {
            return Err(Error::new(
                "model_output_limit",
                "Responses items exceed their byte or item budget",
            ));
        }
        let mut text = String::new();
        let mut reasoning = String::new();
        let mut calls = Vec::new();
        for item in output {
            match item["type"].as_str() {
                Some("reasoning") => {
                    if let Some(summary) = item["summary"].as_array() {
                        for part in summary {
                            if let Some(part) = part["text"].as_str() {
                                reasoning.push_str(part);
                            }
                        }
                    }
                }
                Some("message") if item["role"] == "assistant" => {
                    for part in item["content"].as_array().ok_or_else(invalid)? {
                        match part["type"].as_str() {
                            Some("output_text") => {
                                text.push_str(part["text"].as_str().ok_or_else(invalid)?)
                            }
                            Some("refusal") => {
                                text.push_str(part["refusal"].as_str().ok_or_else(invalid)?);
                                finish_reason = FinishReason::Refused;
                            }
                            _ => {
                                return Err(Error::new(
                                    "unsupported_output",
                                    "Responses returned a non-text assistant output",
                                ));
                            }
                        }
                    }
                }
                Some("function_call") => {
                    if calls.len() >= 128 {
                        return Err(Error::new(
                            "tool_limit",
                            "too many Responses function calls",
                        ));
                    }
                    calls.push(ToolCall {
                        id: item["call_id"].as_str().ok_or_else(invalid)?.into(),
                        name: item["name"].as_str().ok_or_else(invalid)?.into(),
                        arguments: item["arguments"].as_str().ok_or_else(invalid)?.into(),
                    });
                    if finish_reason == FinishReason::Stop
                        && item["status"].as_str().is_some_and(|s| s != "completed")
                    {
                        return Err(Error::new(
                            "incomplete_stream",
                            "terminal response contains an unfinished function call",
                        ));
                    }
                }
                _ => {
                    return Err(Error::new(
                        "unsupported_output",
                        "only text, reasoning and function-call outputs are supported",
                    ));
                }
            }
        }
        let total = text.len()
            + reasoning.len()
            + calls.iter().map(ToolCall::byte_len).sum::<usize>()
            + output.iter().map(|v| v.to_string().len()).sum::<usize>();
        if total > self.limit {
            return Err(Error::new(
                "model_output_limit",
                "Responses replay state exceeds its byte budget",
            ));
        }
        if finish_reason == FinishReason::Stop && !calls.is_empty() {
            finish_reason = FinishReason::ToolCalls;
        }
        if let Some(rest) = text.strip_prefix(&self.text).filter(|s| !s.is_empty()) {
            emit(Event::TextDelta { delta: rest.into() });
        }
        if let Some(rest) = reasoning
            .strip_prefix(&self.reasoning)
            .filter(|s| !s.is_empty())
        {
            emit(Event::ReasoningDelta { delta: rest.into() });
        }
        let usage = &value["usage"];
        self.completion = Some(Completion {
            text,
            reasoning,
            reasoning_field: None,
            tool_calls: calls,
            response_items: output.clone(),
            finish_reason,
            usage: Usage {
                input_tokens: usage["input_tokens"].as_u64(),
                output_tokens: usage["output_tokens"].as_u64(),
                reasoning_tokens: usage["output_tokens_details"]["reasoning_tokens"].as_u64(),
                cache_read_tokens: usage["input_tokens_details"]["cached_tokens"].as_u64(),
            },
        });
        Ok(())
    }

    pub(crate) fn finish(self) -> Result<Completion> {
        self.completion.ok_or_else(|| {
            Error::new(
                "incomplete_stream",
                "Responses stream ended without a completed or incomplete response",
            )
        })
    }
}

fn invalid() -> Error {
    Error::new("invalid_response", "invalid Responses payload")
}

#[cfg(test)]
mod tests {
    use super::*;
    use mue_core::{
        Action, Api, Engine, EngineConfig, ModelOptions, ReasoningConfig, ReasoningEffort,
        ToolOutput,
    };

    fn terminal(status: &str) -> Value {
        json!({
            "object":"response","status":status,"incomplete_details":{"reason":"max_output_tokens"},
            "output":[
                {"type":"reasoning","id":"rs_1","encrypted_content":"opaque-do-not-decode",
                 "summary":[{"type":"summary_text","text":"Visible summary."}]},
                {"type":"message","id":"msg_1","role":"assistant","phase":"commentary","status":"completed",
                 "content":[{"type":"output_text","text":"Checking.","annotations":[]}]},
                {"type":"function_call","id":"fc_1","call_id":"call_1","name":"lookup","arguments":"{}","status":"completed"}
            ],
            "usage":{"input_tokens":123,"output_tokens":50,
                "output_tokens_details":{"reasoning_tokens":40},"input_tokens_details":{"cached_tokens":100}}
        })
    }

    #[test]
    fn encrypted_reasoning_and_assistant_phase_replay_in_order_across_a_tool_call() {
        let options = ModelOptions {
            api: Api::Responses,
            reasoning: Some(ReasoningConfig {
                effort: Some(ReasoningEffort::Low),
                ..ReasoningConfig::default()
            }),
            ..ModelOptions::default()
        };
        let mut engine = Engine::new(
            EngineConfig {
                model: "m".into(),
                model_options: options,
                ..EngineConfig::default()
            },
            vec![],
        )
        .unwrap();
        engine.submit("lookup").unwrap();
        engine.next_action().unwrap();
        let mut acc = ResponsesAccumulator::new(4096);
        let mut events = Vec::new();
        acc.push_value(
            json!({"type":"response.output_text.delta","delta":"Checking."}),
            &mut |e| events.push(e),
        )
        .unwrap();
        acc.push_value(
            json!({"type":"response.completed","response":terminal("completed")}),
            &mut |e| events.push(e),
        )
        .unwrap();
        let completion = acc.finish().unwrap();
        assert_eq!(completion.usage.reasoning_tokens, Some(40));
        assert_eq!(completion.usage.cache_read_tokens, Some(100));
        assert_eq!(
            events
                .iter()
                .filter(|e| matches!(e, Event::TextDelta { .. }))
                .count(),
            1
        );
        engine.accept_model(completion).unwrap();
        engine.next_action().unwrap();
        engine
            .accept_tool("call_1", ToolOutput::success("found"))
            .unwrap();
        let mut engine = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!()
        };
        let body = request_body(&request, None);
        assert_eq!(body["store"], false);
        assert_eq!(body["reasoning"]["effort"], "low");
        assert!(body.get("reasoning_effort").is_none());
        assert_eq!(
            &body["input"].as_array().unwrap()[1..4],
            terminal("completed")["output"].as_array().unwrap()
        );
        assert_eq!(
            body["input"][4],
            json!({"type":"function_call_output","call_id":"call_1","output":"found"})
        );
    }

    #[test]
    fn incomplete_response_items_cannot_dispatch_or_replay_a_function_call() {
        let mut engine = Engine::new(
            EngineConfig {
                model: "m".into(),
                model_options: ModelOptions {
                    api: Api::Responses,
                    ..ModelOptions::default()
                },
                ..EngineConfig::default()
            },
            vec![],
        )
        .unwrap();
        engine.submit("lookup").unwrap();
        engine.next_action().unwrap();
        let mut acc = ResponsesAccumulator::new(4096);
        acc.push_value(terminal("incomplete"), &mut |_| {}).unwrap();
        engine.accept_model(acc.finish().unwrap()).unwrap();
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!()
        };
        let body = request_body(&request, None);
        assert!(
            !body["input"]
                .as_array()
                .unwrap()
                .iter()
                .any(|item| item["type"] == "function_call")
        );
        assert!(ResponsesAccumulator::new(1024).finish().is_err());
    }

    #[test]
    fn terminal_completion_is_required_and_opaque_items_share_the_byte_budget() {
        let mut acc = ResponsesAccumulator::new(4096);
        acc.push_value(
            json!({"type":"response.function_call_arguments.delta","delta":"{}"}),
            &mut |_| {},
        )
        .unwrap();
        assert_eq!(acc.finish().unwrap_err().code, "incomplete_stream");
        let mut value = terminal("completed");
        value["output"][0]["encrypted_content"] = json!("x".repeat(5000));
        assert_eq!(
            ResponsesAccumulator::new(4096)
                .push_value(value, &mut |_| {})
                .unwrap_err()
                .code,
            "model_output_limit"
        );
        let mut value = terminal("completed");
        value["output"][2]["status"] = json!("in_progress");
        assert_eq!(
            ResponsesAccumulator::new(4096)
                .push_value(value, &mut |_| {})
                .unwrap_err()
                .code,
            "incomplete_stream"
        );
    }
}
