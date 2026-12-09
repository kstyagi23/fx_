use mue_core::{
    Completion, Engine, EngineConfig, FinishReason, ToolCall, ToolDefinition, ToolOutput, Usage,
};
use serde_json::json;

#[test]
fn user_steering_waits_for_complete_tool_exchanges_and_remains_exact() {
    let mut engine = Engine::new(
        EngineConfig {
            model: "fixture".into(),
            ..EngineConfig::default()
        },
        vec![ToolDefinition {
            name: "read".into(),
            description: "Read.".into(),
            input_schema: json!({"type":"object"}),
            idempotent: true,
            writes: false,
        }],
    )
    .unwrap();
    engine.submit("Original goal").unwrap();
    engine.next_action().unwrap();
    assert!(!engine.steer("New exact user instruction").unwrap());
    engine
        .accept_model(Completion {
            text: String::new(),
            reasoning: String::new(),
            reasoning_field: None,
            response_items: vec![],
            tool_calls: vec![ToolCall {
                id: "call".into(),
                name: "read".into(),
                arguments: "{}".into(),
            }],
            finish_reason: FinishReason::ToolCalls,
            usage: Usage::default(),
        })
        .unwrap();
    assert!(!engine.steer("New exact user instruction").unwrap());
    engine.next_action().unwrap();
    assert!(!engine.steer("New exact user instruction").unwrap());
    engine
        .accept_tool("call", ToolOutput::success("evidence"))
        .unwrap();
    assert!(engine.steer("New exact user instruction").unwrap());
    let mue_core::Action::Model { request } = engine.next_action().unwrap() else {
        panic!("expected model")
    };
    assert_eq!(
        request.messages.last().unwrap().content,
        "New exact user instruction"
    );
    let saved: serde_json::Value = serde_json::from_slice(&engine.snapshot().unwrap()).unwrap();
    assert!(saved.get("local_revision").is_none());
}
