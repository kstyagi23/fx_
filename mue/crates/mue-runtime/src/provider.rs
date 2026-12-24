use crate::{ProviderConfig, frames::FrameDecoder, ollama, responses::ResponsesAccumulator};
use futures_util::StreamExt;
use mue_core::{
    Api, ChatReasoningField, Completion, Error, Event, Failure, FinishReason, ModelRequest, Role,
    ToolCall, Usage,
};
use serde_json::{Value, json};
use std::{collections::BTreeMap, future::Future, pin::Pin};
use tokio::time::timeout;
use tokio_util::sync::CancellationToken;

const MAX_FRAME_BYTES: usize = 1024 * 1024;

pub struct ProviderFailure {
    pub error: Error,
    pub kind: Failure,
    pub retry_after_ms: Option<u64>,
}

impl ProviderFailure {
    fn response(error: Error) -> Self {
        let kind = if error.code == "model_context_overflow" {
            Failure::ContextLength
        } else {
            Failure::InvalidResponse
        };
        Self {
            error,
            kind,
            retry_after_ms: None,
        }
    }

    fn transport(message: &str) -> Self {
        Self {
            error: Error::new("model_transport", message),
            kind: Failure::Transport,
            retry_after_ms: None,
        }
    }
}

pub type ModelFuture<'a> =
    Pin<Box<dyn Future<Output = std::result::Result<Completion, ProviderFailure>> + Send + 'a>>;

pub trait ModelProvider: Send + Sync {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        max_output_bytes: usize,
        cancel: &'a CancellationToken,
        emit: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a>;
}

#[derive(Clone)]
pub struct HttpProvider {
    config: ProviderConfig,
    client: reqwest::Client,
}

impl HttpProvider {
    pub fn new(config: ProviderConfig) -> mue_core::Result<Self> {
        config.validate()?;
        let mut client = reqwest::Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(std::time::Duration::from_secs(15))
            .timeout(config.request_timeout)
            .pool_max_idle_per_host(1);
        if config.model_options.api == Api::Ollama && config.is_loopback() {
            client = client.no_proxy();
        }
        let client = client
            .build()
            .map_err(|_| Error::new("http_client", "could not initialize the model HTTP client"))?;
        Ok(Self { config, client })
    }

    async fn send(
        &self,
        request: &ModelRequest,
        max_output_bytes: usize,
        emit: &mut (dyn FnMut(Event) + Send),
    ) -> std::result::Result<Completion, ProviderFailure> {
        if request.model_options.api != self.config.model_options.api {
            return Err(ProviderFailure::response(Error::new(
                "model_config",
                "request API differs from the configured transport",
            )));
        }
        let native = request.model_options.api == Api::Ollama;
        let body = if native {
            ollama::request_body(request, self.config.temperature)
                .map_err(ProviderFailure::response)?
        } else {
            request_body(request, &self.config)
        };
        let encoded = serde_json::to_vec(&body).map_err(|_| {
            ProviderFailure::response(Error::new(
                "model_request",
                "could not encode model request",
            ))
        })?;
        emit(Event::RequestMetadata {
            request_bytes: encoded.len(),
            message_count: request.messages.len(),
            system_bytes: request.instructions.len(),
            tool_names: request.tools.iter().map(|tool| tool.name.clone()).collect(),
            max_output_tokens: request.max_output_tokens,
        });
        let response = self
            .config
            .authorize(self.client.post(self.config.endpoint.clone()))
            .header(reqwest::header::CONTENT_TYPE, "application/json")
            .body(encoded)
            .send()
            .await
            .map_err(|_| ProviderFailure::transport("model request failed or timed out"))?;
        let status = response.status().as_u16();
        if !response.status().is_success() {
            let retry_after_ms = retry_after(response.headers(), std::time::SystemTime::now());
            let mut stream = response.bytes_stream();
            let mut bytes = Vec::new();
            while let Ok(Some(Ok(chunk))) = timeout(self.config.idle_timeout, stream.next()).await {
                if bytes.len() + chunk.len() > 65_536 {
                    break;
                }
                bytes.extend_from_slice(&chunk);
            }
            let detail = serde_json::from_slice::<Value>(&bytes).unwrap_or(Value::Null);
            if matches!(status, 400 | 413 | 422)
                && (is_context_error(&detail) || native && ollama::is_context_error(&detail))
            {
                return Err(ProviderFailure::response(Error::new(
                    "model_context_overflow",
                    "model rejected the input context length",
                )));
            }
            let message = if native && status == 500 && ollama::is_xml_error(&detail) {
                "Ollama returned HTTP 500 reporting malformed XML. No calls from this response were executed.".to_owned()
            } else {
                format!("model endpoint returned HTTP {status}")
            };
            return Err(ProviderFailure {
                error: Error::new("model_http", message),
                kind: Failure::Http(status),
                retry_after_ms,
            });
        }
        let is_json = response
            .headers()
            .get("content-type")
            .and_then(|value| value.to_str().ok())
            .is_some_and(|value| value.contains("application/json"));
        let mut stream = response.bytes_stream();
        let mut decoder = if native {
            FrameDecoder::ndjson(MAX_FRAME_BYTES)
        } else {
            FrameDecoder::sse(MAX_FRAME_BYTES)
        };
        let mut accumulator = WireAccumulator::new(request.model_options.api, max_output_bytes);
        let mut json_body = Vec::new();
        let mut done = false;
        while let Some(chunk) = timeout(self.config.idle_timeout, stream.next())
            .await
            .map_err(|_| ProviderFailure::transport("model stream exceeded its idle timeout"))?
        {
            let chunk =
                chunk.map_err(|_| ProviderFailure::transport("model stream was interrupted"))?;
            if is_json {
                if json_body.len() + chunk.len() > MAX_FRAME_BYTES {
                    return Err(ProviderFailure::response(Error::new(
                        "stream_limit",
                        "JSON response too large",
                    )));
                }
                json_body.extend_from_slice(&chunk);
                continue;
            }
            for data in decoder.feed(&chunk).map_err(ProviderFailure::response)? {
                if !native && data.trim() == "[DONE]" {
                    done = true;
                    break;
                }
                accumulator
                    .push(&data, emit)
                    .map_err(ProviderFailure::response)?;
                if accumulator.terminal() {
                    done = true;
                    break;
                }
            }
            if done {
                break;
            }
        }
        if is_json {
            let value = accumulator
                .decode(&json_body, "invalid_response")
                .map_err(ProviderFailure::response)?;
            accumulator
                .push_value(value, emit)
                .map_err(ProviderFailure::response)?;
        } else if !done {
            for data in decoder.finish().map_err(ProviderFailure::response)? {
                if native || data.trim() != "[DONE]" {
                    accumulator
                        .push(&data, emit)
                        .map_err(ProviderFailure::response)?;
                }
            }
        }
        accumulator.finish().map_err(ProviderFailure::response)
    }
}

fn retry_after(headers: &reqwest::header::HeaderMap, now: std::time::SystemTime) -> Option<u64> {
    for key in ["retry-after-ms", "x-ms-retry-after-ms"] {
        if let Some(value) = headers
            .get(key)
            .and_then(|v| v.to_str().ok())
            .and_then(|v| v.parse::<u64>().ok())
        {
            return Some(value);
        }
    }
    let value = headers.get("retry-after")?.to_str().ok()?;
    if let Ok(seconds) = value.parse::<u64>() {
        return Some(seconds.saturating_mul(1000));
    }
    httpdate::parse_http_date(value).ok().map(|date| {
        date.duration_since(now)
            .unwrap_or_default()
            .as_millis()
            .min(u64::MAX as u128) as u64
    })
}

impl ModelProvider for HttpProvider {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        max_output_bytes: usize,
        cancel: &'a CancellationToken,
        emit: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            tokio::select! {
                biased;
                _ = cancel.cancelled() => Err(ProviderFailure {
                    error: Error::new("cancelled", "model request cancelled"),
                    kind: Failure::Cancelled,
                    retry_after_ms: None,
                }),
                result = self.send(request, max_output_bytes, emit) => result,
            }
        })
    }
}

pub(crate) fn function_tools(request: &ModelRequest) -> Value {
    json!(request.tools.iter().map(|tool| json!({
        "type":"function",
        "function":{"name":tool.name,"description":tool.description,"parameters":tool.input_schema}
    })).collect::<Vec<_>>())
}

fn request_body(request: &ModelRequest, config: &ProviderConfig) -> Value {
    if request.model_options.api == Api::Responses {
        return crate::responses::request_body(request, config.temperature);
    }
    let mut messages = Vec::with_capacity(request.messages.len() + 2);
    if !request.instructions.is_empty() {
        messages.push(json!({"role":"system","content":request.instructions}));
    }
    for message in &request.messages {
        let mut value = json!({"role":message.role, "content":message.content});
        if !message.tool_calls.is_empty() {
            value["tool_calls"] = json!(
                message
                    .tool_calls
                    .iter()
                    .map(|call| json!({
                        "id":call.id, "type":"function",
                        "function":{"name":call.name, "arguments":call.arguments}
                    }))
                    .collect::<Vec<_>>()
            );
            if message.content.is_empty() {
                value["content"] = Value::Null;
            }
        }
        if let Some(id) = &message.tool_call_id {
            value["tool_call_id"] = json!(id);
        }
        if message.role == Role::Assistant
            && (message.reasoning_field.is_some() || !message.reasoning.is_empty())
        {
            let field = message
                .reasoning_field
                .unwrap_or(ChatReasoningField::ReasoningContent);
            value[field.as_str()] = json!(message.reasoning);
        }
        messages.push(value);
    }
    let mut body = json!({
        "model":request.model, "messages":messages, "stream":true,
        "stream_options":{"include_usage":true}
    });
    body[&config.output_limit_field] = json!(request.max_output_tokens);
    if let Some(reasoning) = &request.model_options.reasoning {
        if let Some(effort) = reasoning.effort {
            body["reasoning_effort"] = json!(effort);
        }
        if let Some(thinking) = reasoning.thinking {
            body["thinking"] = json!({"type":thinking});
        }
    }
    if let Some(temperature) = config.temperature {
        body["temperature"] = json!(temperature);
    }
    if !request.tools.is_empty() {
        body["tools"] = function_tools(request);
        body["tool_choice"] = json!("auto");
    }
    for (key, value) in &request.model_options.parameters {
        // Structured-output formats for final answers must not constrain a
        // plain-text checkpoint request.
        if request.purpose == mue_core::RequestPurpose::Compaction
            && matches!(key.as_str(), "response_format" | "text" | "stop")
        {
            continue;
        }
        body[key] = value.clone();
    }
    body
}

enum WireAccumulator {
    Chat(Accumulator),
    Responses(ResponsesAccumulator),
    Ollama(ollama::Accumulator),
}

impl WireAccumulator {
    fn new(api: Api, limit: usize) -> Self {
        match api {
            Api::ChatCompletions => Self::Chat(Accumulator::new(limit)),
            Api::Responses => Self::Responses(ResponsesAccumulator::new(limit)),
            Api::Ollama => Self::Ollama(ollama::Accumulator::new(limit)),
        }
    }

    fn decode(&self, data: &[u8], code: &'static str) -> mue_core::Result<Value> {
        // Native calls carry objects. Once decoded, duplicate arguments and
        // rounded numbers would be lost before the tool can check them.
        // Never expose the original frame or its parse details in an error.
        if matches!(self, Self::Ollama(_)) {
            return crate::calculate::checked_json(data, code)
                .map_err(|_| Error::new(code, "invalid, ambiguous or lossy Ollama JSON"));
        }
        serde_json::from_slice(data).map_err(|_| Error::new(code, "invalid model JSON"))
    }

    fn push(&mut self, data: &str, emit: &mut (dyn FnMut(Event) + Send)) -> mue_core::Result<()> {
        let value = self.decode(data.as_bytes(), "invalid_stream")?;
        self.push_value(value, emit)
    }

    fn push_value(
        &mut self,
        value: Value,
        emit: &mut (dyn FnMut(Event) + Send),
    ) -> mue_core::Result<()> {
        if is_context_error(&value)
            || matches!(self, Self::Ollama(_)) && ollama::is_context_error(&value)
        {
            return Err(Error::new(
                "model_context_overflow",
                "model rejected the input context length",
            ));
        }
        match self {
            Self::Chat(acc) => acc.push_value(value, emit),
            Self::Responses(acc) => acc.push_value(value, emit),
            Self::Ollama(acc) => acc.push_value(value, emit),
        }
    }

    fn terminal(&self) -> bool {
        match self {
            Self::Chat(_) => false,
            Self::Responses(acc) => acc.is_terminal(),
            Self::Ollama(acc) => acc.is_terminal(),
        }
    }

    fn finish(self) -> mue_core::Result<Completion> {
        match self {
            Self::Chat(acc) => acc.finish(),
            Self::Responses(acc) => acc.finish(),
            Self::Ollama(acc) => acc.finish(),
        }
    }
}

fn is_context_error(value: &Value) -> bool {
    let error = value
        .get("error")
        .filter(|v| v.is_object())
        .or_else(|| value.get("response").and_then(|r| r.get("error")))
        .or_else(|| (value["type"] == "error").then_some(value));
    error.is_some_and(|error| {
        matches!(
            error["code"].as_str().or_else(|| error["type"].as_str()),
            Some(
                "context_length_exceeded"
                    | "context_window_exceeded"
                    | "prompt_too_long"
                    | "context_length_error"
            )
        )
    })
}

struct Accumulator {
    text: String,
    reasoning: String,
    reasoning_field: Option<ChatReasoningField>,
    calls: BTreeMap<usize, ToolCall>,
    finish_reason: Option<FinishReason>,
    usage: Usage,
    bytes: usize,
    limit: usize,
}

impl Accumulator {
    fn new(limit: usize) -> Self {
        Self {
            text: String::new(),
            reasoning: String::new(),
            reasoning_field: None,
            calls: BTreeMap::new(),
            finish_reason: None,
            usage: Usage::default(),
            bytes: 0,
            limit,
        }
    }

    fn push_value(
        &mut self,
        value: Value,
        emit: &mut (dyn FnMut(Event) + Send),
    ) -> mue_core::Result<()> {
        if value.get("error").is_some() {
            return Err(Error::new(
                "model_stream_error",
                "model reported an error inside its response",
            ));
        }
        if let Some(usage) = value.get("usage").filter(|usage| usage.is_object()) {
            self.usage = Usage {
                input_tokens: usage["prompt_tokens"].as_u64(),
                output_tokens: usage["completion_tokens"].as_u64(),
                reasoning_tokens: usage["completion_tokens_details"]["reasoning_tokens"].as_u64(),
                cache_read_tokens: usage["prompt_tokens_details"]["cached_tokens"].as_u64(),
            };
        }
        let Some(choices) = value.get("choices").and_then(Value::as_array) else {
            return Ok(());
        };
        for choice in choices {
            if choice["index"].as_u64().unwrap_or(0) != 0 {
                continue;
            }
            let delta = choice
                .get("delta")
                .or_else(|| choice.get("message"))
                .unwrap_or(&Value::Null);
            if let Some(text) = delta["content"].as_str() {
                self.account(text.len())?;
                self.text.push_str(text);
                emit(Event::TextDelta { delta: text.into() });
            }
            if let Some(reasoning) = delta["reasoning_content"]
                .as_str()
                .or_else(|| delta["reasoning"].as_str())
            {
                let field = if delta["reasoning_content"].is_string() {
                    ChatReasoningField::ReasoningContent
                } else {
                    ChatReasoningField::Reasoning
                };
                if self.reasoning_field.is_some_and(|old| old != field) {
                    return Err(Error::new(
                        "invalid_response",
                        "model changed its chat reasoning field mid-response",
                    ));
                }
                self.reasoning_field = Some(field);
                self.account(reasoning.len())?;
                self.reasoning.push_str(reasoning);
                emit(Event::ReasoningDelta {
                    delta: reasoning.into(),
                });
            }
            if let Some(calls) = delta["tool_calls"].as_array() {
                for (position, fragment) in calls.iter().enumerate() {
                    let index = fragment["index"].as_u64().unwrap_or(position as u64) as usize;
                    if index >= 128 {
                        return Err(Error::new("tool_limit", "too many streamed tool calls"));
                    }
                    let id = fragment["id"].as_str().unwrap_or("");
                    let name = fragment["function"]["name"].as_str().unwrap_or("");
                    let arguments = fragment["function"]["arguments"].as_str().unwrap_or("");
                    self.account(id.len() + name.len() + arguments.len())?;
                    let call = self.calls.entry(index).or_insert_with(|| ToolCall {
                        id: String::new(),
                        name: String::new(),
                        arguments: String::new(),
                    });
                    call.id.push_str(id);
                    call.name.push_str(name);
                    call.arguments.push_str(arguments);
                }
            }
            if let Some(reason) = choice["finish_reason"].as_str() {
                self.finish_reason = Some(match reason {
                    "stop" => FinishReason::Stop,
                    "tool_calls" | "function_call" => FinishReason::ToolCalls,
                    "length" => FinishReason::Length,
                    "content_filter" => FinishReason::Refused,
                    _ => FinishReason::Other,
                });
            }
        }
        Ok(())
    }

    fn account(&mut self, bytes: usize) -> mue_core::Result<()> {
        self.bytes = self.bytes.saturating_add(bytes);
        if self.bytes > self.limit {
            return Err(Error::new(
                "model_output_limit",
                "model output exceeded its byte budget",
            ));
        }
        Ok(())
    }

    fn finish(self) -> mue_core::Result<Completion> {
        let finish_reason = self.finish_reason.ok_or_else(|| {
            Error::new(
                "incomplete_stream",
                "model stream ended without a finish reason",
            )
        })?;
        Ok(Completion {
            text: self.text,
            reasoning: self.reasoning,
            reasoning_field: self.reasoning_field,
            response_items: Vec::new(),
            tool_calls: self.calls.into_values().collect(),
            finish_reason,
            usage: self.usage,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retry_after_parses_seconds_dates_and_azure_milliseconds() {
        use reqwest::header::{HeaderMap, HeaderValue};
        let now = std::time::UNIX_EPOCH + std::time::Duration::from_secs(1_700_000_000);
        let mut headers = HeaderMap::new();
        headers.insert("retry-after", HeaderValue::from_static("60"));
        assert_eq!(retry_after(&headers, now), Some(60_000));
        headers.insert(
            "retry-after",
            HeaderValue::from_str(&httpdate::fmt_http_date(
                now + std::time::Duration::from_secs(90),
            ))
            .unwrap(),
        );
        assert_eq!(retry_after(&headers, now), Some(90_000));
        headers.insert("x-ms-retry-after-ms", HeaderValue::from_static("1234"));
        assert_eq!(retry_after(&headers, now), Some(1234));
    }

    #[test]
    fn custom_parameters_reach_both_protocols_but_do_not_constrain_checkpoints() {
        let mut config =
            ProviderConfig::new("http://localhost/v1", String::new(), "fixture".into()).unwrap();
        let mut engine_config = mue_core::EngineConfig {
            model: "fixture".into(),
            ..Default::default()
        };
        engine_config
            .model_options
            .parameters
            .insert("top_p".into(), json!(0.75));
        engine_config
            .model_options
            .parameters
            .insert("response_format".into(), json!({"type":"json_object"}));
        let mut engine = mue_core::Engine::new(engine_config, vec![]).unwrap();
        engine.submit("Return the result.").unwrap();
        let mue_core::Action::Model { mut request } = engine.next_action().unwrap() else {
            panic!("model");
        };
        assert_eq!(request_body(&request, &config)["top_p"], json!(0.75));
        request.model_options.api = Api::Responses;
        config.model_options.api = Api::Responses;
        assert_eq!(request_body(&request, &config)["top_p"], json!(0.75));
        request.purpose = mue_core::RequestPurpose::Compaction;
        assert!(
            request_body(&request, &config)
                .get("response_format")
                .is_none()
        );
        request.model_options.api = Api::ChatCompletions;
        config.model_options.api = Api::ChatCompletions;
        assert!(
            request_body(&request, &config)
                .get("response_format")
                .is_none()
        );
    }
    use mue_core::{Engine, EngineConfig, Message, ModelOptions, ReasoningConfig, ReasoningEffort};

    #[test]
    fn ollama_rejects_ambiguous_frames_before_emitting_their_contents() {
        for bad in [
            r#"{"path":"a","p\u0061th":"b"}"#,
            r#"{"data":[{"cost":0.070000000000000001}]}"#,
        ] {
            let mut acc = WireAccumulator::new(Api::Ollama, 4096);
            let data = r#"{"done":true,"done_reason":"stop","message":{"role":"assistant","content":"private-fragment","tool_calls":[{"function":{"name":"calculate","arguments":ARGS}}]}}"#.replace("ARGS",bad);
            let err = acc
                .push(&data, &mut |_| panic!("invalid frame was emitted"))
                .unwrap_err();
            assert_eq!(err.code, "invalid_stream");
            assert!(!err.message.contains("private-fragment"));
            assert!(!acc.terminal());
            let err = acc.decode(data.as_bytes(), "invalid_response").unwrap_err();
            assert_eq!(err.code, "invalid_response");
        }
    }

    #[test]
    fn fragmented_tool_arguments_require_a_complete_response() {
        let mut acc = Accumulator::new(1024);
        let mut emit = |_| {};
        acc.push_value(json!({"choices":[{"delta":{"tool_calls":[{"index":0,"id":"a","function":{"name":"read_file","arguments":"{\"pa"}}]}}]}), &mut emit).unwrap();
        acc.push_value(json!({"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"th\":\"x\"}"}}]},"finish_reason":"tool_calls"}]}), &mut emit).unwrap();
        let result = acc.finish().unwrap();
        assert_eq!(result.tool_calls[0].arguments, "{\"path\":\"x\"}");
        assert_eq!(
            Accumulator::new(1024).finish().unwrap_err().code,
            "incomplete_stream"
        );
    }

    #[test]
    fn provider_errors_are_not_returned_as_model_answers() {
        let mut acc = Accumulator::new(1024);
        assert!(
            acc.push_value(
                json!({"error":{"message":"private provider error"}}),
                &mut |_| {}
            )
            .is_err()
        );
    }

    #[test]
    fn chat_reasoning_survives_fragmentation_and_is_replayed_under_its_original_field() {
        for field in ["reasoning_content", "reasoning"] {
            let mut acc = Accumulator::new(4096);
            let mut emit = |_| {};
            acc.push_value(json!({"choices":[{"delta":{field:"first "}}]}), &mut emit)
                .unwrap();
            acc.push_value(json!({"choices":[{"delta":{field:"second","content":"answer"},"finish_reason":"stop"}],
                "usage":{"prompt_tokens":123,"completion_tokens":45,"completion_tokens_details":{"reasoning_tokens":40}}}), &mut emit).unwrap();
            let completion = acc.finish().unwrap();
            assert_eq!(completion.reasoning, "first second");
            assert_eq!(completion.usage.reasoning_tokens, Some(40));
            let mut message = Message::text(Role::Assistant, completion.text);
            message.reasoning = completion.reasoning;
            message.reasoning_field = completion.reasoning_field;
            let mut engine = Engine::new(
                EngineConfig {
                    model: "m".into(),
                    ..EngineConfig::default()
                },
                vec![],
            )
            .unwrap();
            engine.submit("question").unwrap();
            let mue_core::Action::Model { mut request } = engine.next_action().unwrap() else {
                panic!()
            };
            request.messages.push(message);
            request.model_options.reasoning = Some(ReasoningConfig {
                effort: Some(ReasoningEffort::High),
                ..ReasoningConfig::default()
            });
            let config =
                ProviderConfig::new("https://example.test/v1", String::new(), "m".into()).unwrap();
            let body = request_body(&request, &config);
            assert_eq!(body["reasoning_effort"], "high");
            assert!(body.get("reasoning").is_none());
            assert_eq!(body["max_completion_tokens"], request.max_output_tokens);
            assert_eq!(body["messages"][1][field], "first second");
            request.model_options = ModelOptions::default();
            assert!(
                request_body(&request, &config)
                    .get("reasoning_effort")
                    .is_none()
            );
        }
    }

    #[test]
    fn only_explicit_context_errors_take_the_compaction_recovery_path() {
        assert!(is_context_error(
            &json!({"error":{"code":"context_length_exceeded","message":"private"}})
        ));
        assert!(is_context_error(
            &json!({"type":"response.failed","response":{"error":{"code":"context_length_exceeded"}}})
        ));
        assert!(is_context_error(
            &json!({"type":"error","code":"context_length_exceeded"})
        ));
        assert!(!is_context_error(
            &json!({"error":{"code":"unsupported_parameter","message":"reasoning_effort unsupported"}})
        ));
        assert!(!is_context_error(
            &json!({"error":{"message":"arbitrary bad request"}})
        ));
    }
}
