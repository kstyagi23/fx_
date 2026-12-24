//! Native Ollama /api/chat. The server owns the model template and tool parser.
use mue_core::{
    Completion, Error, Event, FinishReason, ModelRequest, ReasoningEffort, RequestPurpose, Result,
    Role, Thinking, ToolCall, Usage,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;

pub(crate) fn request_body(request: &ModelRequest, temperature: Option<f64>) -> Result<Value> {
    request.model_options.validate(request.max_output_tokens)?;
    let mut messages = Vec::with_capacity(request.messages.len() + 1);
    if !request.instructions.is_empty() {
        messages.push(json!({"role":"system","content":request.instructions}));
    }
    let mut names = BTreeMap::new();
    for message in &request.messages {
        if (message.role == Role::Tool) != message.tool_call_id.is_some()
            || (message.role != Role::Assistant && !message.tool_calls.is_empty())
            || (!names.is_empty() && message.role != Role::Tool)
        {
            return Err(Error::new(
                "model_request",
                "invalid Ollama tool exchange in history",
            ));
        }
        let mut item = json!({"role":message.role,"content":message.content});
        if message.role == Role::Assistant && !message.reasoning.is_empty() {
            item["thinking"] = json!(message.reasoning);
        }
        if !message.tool_calls.is_empty() {
            let mut calls = Vec::with_capacity(message.tool_calls.len());
            for (index, call) in message.tool_calls.iter().enumerate() {
                let arguments = serde_json::from_str::<Value>(&call.arguments)
                    .ok()
                    .filter(Value::is_object)
                    .ok_or_else(|| {
                        Error::new("model_request", "invalid Ollama call arguments in history")
                    })?;
                if names.insert(&call.id, &call.name).is_some() {
                    return Err(Error::new(
                        "model_request",
                        "duplicate Ollama tool call ID in history",
                    ));
                }
                calls.push(json!({
                    "id":call.id,
                    "function":{"index":index,"name":call.name,"arguments":arguments}
                }));
            }
            item["tool_calls"] = Value::Array(calls);
        }
        if let Some(id) = &message.tool_call_id {
            let name = names.remove(id).ok_or_else(|| {
                Error::new(
                    "model_request",
                    "Ollama result has no matching call in history",
                )
            })?;
            item["tool_call_id"] = json!(id);
            item["tool_name"] = json!(name);
        }
        messages.push(item);
    }
    if !names.is_empty() {
        return Err(Error::new(
            "model_request",
            "missing Ollama tool result in history",
        ));
    }

    // A provider-side truncation would discard messages behind the engine's back.
    let mut body = json!({
        "model":request.model, "messages":messages, "stream":true,
        "truncate":false, "shift":false, "options":{}
    });
    if let Some(t) = temperature {
        body["options"]["temperature"] = json!(t);
    }
    for (key, value) in &request.model_options.parameters {
        if request.purpose == RequestPurpose::Compaction
            && matches!(key.as_str(), "format" | "stop")
        {
            continue;
        }
        if key == "format" {
            body["format"] = value.clone();
        } else {
            body["options"][key] = value.clone();
        }
    }
    body["options"]["num_ctx"] = json!(request.model_options.context_window);
    body["options"]["num_predict"] = json!(request.max_output_tokens);
    let reasoning = request.model_options.reasoning.as_ref();
    if let Some(thinking) = reasoning.and_then(|r| r.thinking) {
        body["think"] = json!(thinking == Thinking::Enabled);
    } else if let Some(effort) = reasoning.and_then(|r| r.effort) {
        body["think"] = match effort {
            ReasoningEffort::None => json!(false),
            level => json!(level),
        };
    } else if request.model_options.slm {
        body["think"] = json!(false);
    }
    if !request.tools.is_empty() {
        body["tools"] = crate::provider::function_tools(request);
    }
    Ok(body)
}

pub(crate) fn is_context_error(value: &Value) -> bool {
    value["error"].as_str().is_some_and(|message| {
        message.starts_with(
            "the prompt is longer than the context length currently available to the model",
        ) || message == "the input length exceeds the context length"
    })
}

// Ollama's XML tool parser can fail before it writes the first chunk, or
// during a stream. Never pass the parser's input or raw error to the host.
pub(crate) fn is_xml_error(value: &Value) -> bool {
    value["error"]
        .as_str()
        .is_some_and(|message| message.starts_with("XML syntax error on line "))
}

#[derive(Deserialize)]
struct Frame {
    done: bool,
    done_reason: Option<String>,
    message: NativeMessage,
    prompt_eval_count: Option<u64>,
    prompt_eval_cached_count: Option<u64>,
    eval_count: Option<u64>,
}

#[derive(Deserialize)]
struct NativeMessage {
    role: String,
    #[serde(default)]
    content: String,
    #[serde(default)]
    thinking: String,
    #[serde(default)]
    tool_calls: Vec<NativeCall>,
}

#[derive(Deserialize)]
struct NativeCall {
    id: Option<String>,
    function: NativeFunction,
}

#[derive(Deserialize)]
struct NativeFunction {
    name: String,
    arguments: serde_json::Map<String, Value>,
}

impl NativeCall {
    fn into_call(self) -> Result<ToolCall> {
        let id = match self.id {
            Some(id) => id,
            // Older runners omit IDs. Assign one once, before the core checkpoints
            // the completed group. Retries and recovery use that saved identity.
            None => {
                let mut nonce = [0u8; 16];
                getrandom::getrandom(&mut nonce)
                    .map_err(|_| Error::new("call_id", "could not allocate a tool call ID"))?;
                format!("mue_{:032x}", u128::from_be_bytes(nonce))
            }
        };
        Ok(ToolCall {
            id,
            name: self.function.name,
            arguments: Value::Object(self.function.arguments).to_string(),
        })
    }
}

pub(crate) struct Accumulator {
    completion: Completion,
    remaining: usize,
    done: bool,
}

impl Accumulator {
    pub(crate) fn new(limit: usize) -> Self {
        Self {
            completion: Completion {
                text: String::new(),
                reasoning: String::new(),
                reasoning_field: None,
                response_items: Vec::new(),
                tool_calls: Vec::new(),
                finish_reason: FinishReason::Other,
                usage: Usage::default(),
            },
            remaining: limit,
            done: false,
        }
    }

    pub(crate) fn is_terminal(&self) -> bool {
        self.done
    }

    fn account(&mut self, size: usize) -> Result<()> {
        self.remaining = self.remaining.checked_sub(size).ok_or_else(|| {
            Error::new(
                "model_output_limit",
                "Ollama output exceeded its byte budget",
            )
        })?;
        Ok(())
    }

    pub(crate) fn push_value(
        &mut self,
        value: Value,
        emit: &mut (dyn FnMut(Event) + Send),
    ) -> Result<()> {
        if value.get("error").is_some() {
            return Err(Error::new(
                "model_stream_error",
                if is_xml_error(&value) {
                    "Ollama reported malformed XML. No calls from this response were executed."
                } else {
                    "Ollama reported a stream error"
                },
            ));
        }
        let frame: Frame = serde_json::from_value(value)
            .map_err(|_| Error::new("invalid_stream", "invalid Ollama chat frame"))?;
        if self.done
            || frame.message.role != "assistant"
            || (!frame.done && frame.done_reason.is_some())
        {
            return Err(Error::new("invalid_stream", "unexpected Ollama chat frame"));
        }
        let msg = frame.message;
        self.account(msg.thinking.len() + msg.content.len())?;
        if !msg.thinking.is_empty() {
            self.completion.reasoning.push_str(&msg.thinking);
            emit(Event::ReasoningDelta {
                delta: msg.thinking,
            });
        }
        if !msg.content.is_empty() {
            self.completion.text.push_str(&msg.content);
            emit(Event::TextDelta { delta: msg.content });
        }
        // Native chunks carry whole calls. Several runners reuse index zero in
        // separate chunks, so keep arrival order and match results by call ID.
        for native in msg.tool_calls {
            if self.completion.tool_calls.len() >= 128 {
                return Err(Error::new("tool_limit", "too many Ollama tool calls"));
            }
            let call = native.into_call()?;
            self.account(call.byte_len())?;
            self.completion.tool_calls.push(call);
        }
        if frame.done {
            self.completion.finish_reason = match frame.done_reason.as_deref() {
                Some("stop") if self.completion.tool_calls.is_empty() => FinishReason::Stop,
                Some("stop") => FinishReason::ToolCalls,
                Some("length") => {
                    self.completion.tool_calls.clear();
                    FinishReason::Length
                }
                _ => {
                    return Err(Error::new(
                        "incomplete_stream",
                        "unrecognized Ollama finish reason",
                    ));
                }
            };
            self.completion.usage = Usage {
                input_tokens: frame.prompt_eval_count,
                output_tokens: frame.eval_count,
                cache_read_tokens: frame.prompt_eval_cached_count,
                reasoning_tokens: None,
            };
            self.done = true;
        }
        Ok(())
    }

    pub(crate) fn finish(self) -> Result<Completion> {
        if !self.done {
            return Err(Error::new(
                "incomplete_stream",
                "Ollama stream ended before done",
            ));
        }
        Ok(self.completion)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use mue_core::{Action, Api, Engine, EngineConfig, ModelOptions, ReasoningConfig, ToolOutput};

    fn engine() -> Engine {
        let mut engine = Engine::new(
            EngineConfig {
                model: "fixture".into(),
                instructions: "Use evidence.".into(),
                model_options: ModelOptions {
                    api: Api::Ollama,
                    context_window: 16384,
                    ..ModelOptions::default()
                },
                ..EngineConfig::default()
            },
            vec![],
        )
        .unwrap();
        engine.submit("Inspect.").unwrap();
        engine
    }

    fn request(engine: &mut Engine) -> ModelRequest {
        let Action::Model { request } = engine.next_action().unwrap() else {
            panic!("missing model request");
        };
        request
    }

    fn done(reason: &str) -> Value {
        json!({"message":{"role":"assistant","content":""},"done":true,"done_reason":reason,
               "prompt_eval_count":81,"eval_count":6,"prompt_eval_cached_count":4})
    }

    fn tool() -> Value {
        json!({"message":{"role":"assistant","tool_calls":[
            {"id":"a","function":{"index":0,"name":"lookup","arguments":{"key":"ξ"}}}
        ]},"done":false})
    }

    #[test]
    fn native_tool_group_and_thinking_round_trip_through_a_checkpoint() {
        let mut engine = engine();
        request(&mut engine);
        let mut stream = Accumulator::new(4096);
        let mut events = Vec::new();
        let mut emit = |e| events.push(e);
        stream
            .push_value(
                json!({"done":false,"message":{"role":"assistant","thinking":"part "}}),
                &mut emit,
            )
            .unwrap();
        stream.push_value(json!({"done":false,"message":{"role":"assistant","thinking":"two","content":"Looking."}}), &mut emit).unwrap();
        stream.push_value(tool(), &mut emit).unwrap();
        stream
            .push_value(
                json!({"done":false,"message":{"role":"assistant","tool_calls":[
                    {"function":{"index":0,"name":"other","arguments":{}}}
                ]}}),
                &mut emit,
            )
            .unwrap();
        assert!(!stream.is_terminal());
        stream.push_value(done("stop"), &mut emit).unwrap();
        let result = stream.finish().unwrap();
        assert_eq!(result.finish_reason, FinishReason::ToolCalls);
        assert_eq!(
            result.usage,
            Usage {
                input_tokens: Some(81),
                output_tokens: Some(6),
                cache_read_tokens: Some(4),
                reasoning_tokens: None
            }
        );
        assert_eq!(result.text, "Looking.");
        assert_eq!(result.reasoning, "part two");
        assert!(matches!(
            &events[..],
            [
                Event::ReasoningDelta { .. },
                Event::ReasoningDelta { .. },
                Event::TextDelta { .. }
            ]
        ));
        let generated = result.tool_calls[1].id.clone();
        assert!(generated.starts_with("mue_"));
        engine.accept_model(result).unwrap();
        for id in ["a", &generated] {
            let Action::Tool { call } = engine.next_action().unwrap() else {
                panic!("tool")
            };
            assert_eq!(call.id, id);
            engine.accept_tool(id, ToolOutput::success("ok")).unwrap();
        }
        let mut restored = Engine::restore(&engine.snapshot().unwrap()).unwrap();
        let mut next = request(&mut restored);
        let body = request_body(&next, None).unwrap();
        let messages = &body["messages"];
        assert_eq!(messages[0]["role"], "system");
        assert_eq!(messages[2]["content"], "Looking.");
        assert_eq!(messages[2]["thinking"], "part two");
        assert_eq!(
            messages[2]["tool_calls"][0]["function"]["arguments"],
            json!({"key":"ξ"})
        );
        assert_eq!(messages[3]["tool_name"], "lookup");
        assert_eq!(messages[3]["tool_call_id"], "a");
        assert_eq!(messages[4]["tool_name"], "other");
        assert_eq!(messages[4]["tool_call_id"], generated);
        next.messages.pop();
        assert!(request_body(&next, None).is_err());
    }

    #[test]
    fn native_limits_sampling_and_explicit_reasoning_override_compact_defaults() {
        let mut request = request(&mut engine());
        let body = request_body(&request, None).unwrap();
        assert!(body.get("think").is_none());
        assert_eq!(body["options"], json!({"num_ctx":16384,"num_predict":4096}));
        assert_eq!(body["truncate"], false);
        assert_eq!(body["shift"], false);
        assert_eq!(body["stream"], true);
        request.max_output_tokens = 512;
        request.model_options.slm = true;
        request.model_options.parameters = BTreeMap::from([
            ("seed".into(), json!(9)),
            ("temperature".into(), json!(0.1)),
            ("top_k".into(), json!(50)),
            ("stop".into(), json!(["end"])),
            ("format".into(), json!({"type":"object"})),
        ]);
        let body = request_body(&request, Some(0.5)).unwrap();
        assert_eq!(body["think"], false);
        assert_eq!(body["format"], json!({"type":"object"}));
        assert_eq!(
            body["options"],
            json!({"num_ctx":16384,"num_predict":512,"seed":9,"temperature":0.1,"top_k":50,"stop":["end"]})
        );
        request.model_options.reasoning = Some(ReasoningConfig {
            thinking: Some(Thinking::Enabled),
            ..ReasoningConfig::default()
        });
        assert_eq!(request_body(&request, None).unwrap()["think"], true);
        request.model_options.reasoning = Some(ReasoningConfig {
            effort: Some(ReasoningEffort::Medium),
            ..ReasoningConfig::default()
        });
        request.purpose = RequestPurpose::Compaction;
        let body = request_body(&request, None).unwrap();
        assert_eq!(body["think"], "medium");
        assert!(body.get("format").is_none());
        assert!(body["options"].get("stop").is_none());
        assert_eq!(body["options"]["seed"], 9);
    }

    #[test]
    fn disconnected_length_and_invalid_frames_never_authorize_calls() {
        let partial = || {
            let mut stream = Accumulator::new(4096);
            stream.push_value(tool(), &mut |_| {}).unwrap();
            stream
        };
        assert_eq!(partial().finish().unwrap_err().code, "incomplete_stream");
        let mut truncated = partial();
        truncated.push_value(done("length"), &mut |_| {}).unwrap();
        let truncated = truncated.finish().unwrap();
        assert_eq!(truncated.finish_reason, FinishReason::Length);
        assert!(truncated.tool_calls.is_empty());
        let mut bad_args = tool();
        bad_args["message"]["tool_calls"][0]["function"]["arguments"] = json!("{}");
        for frame in [
            done("load"),
            bad_args,
            json!({"error":"private error"}),
            json!({"done":true,"message":{"role":"assistant"}}),
            json!({"done":false,"message":{"role":"user"}}),
            json!({"done_reason":"stop","done":false,"message":{"role":"assistant"}}),
        ] {
            let err = partial().push_value(frame, &mut |_| {}).unwrap_err();
            assert!(!err.to_string().contains("private error"));
        }
        let mut duplicate = partial();
        duplicate.push_value(tool(), &mut |_| {}).unwrap();
        duplicate.push_value(done("stop"), &mut |_| {}).unwrap();
        let mut engine = engine();
        request(&mut engine);
        assert_eq!(
            engine
                .accept_model(duplicate.finish().unwrap())
                .unwrap_err()
                .code,
            "duplicate_call"
        );
        assert!(!engine.has_queued_tools());
    }

    #[test]
    fn output_bound_counts_thinking_text_and_whole_calls() {
        let mut stream = Accumulator::new(4);
        stream
            .push_value(
                json!({"done":false,"message":{"role":"assistant","thinking":"xy","content":"λ"}}),
                &mut |_| {},
            )
            .unwrap();
        assert_eq!(
            stream.push_value(tool(), &mut |_| {}).unwrap_err().code,
            "model_output_limit"
        );
        let mut stream = Accumulator::new(3);
        assert_eq!(
            stream
                .push_value(
                    json!({"done":false,"message":{"role":"assistant","thinking":"abcd"}}),
                    &mut |_| {}
                )
                .unwrap_err()
                .code,
            "model_output_limit"
        );
    }
}
