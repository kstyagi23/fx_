use mue_core::ToolDefinition;
use serde_json::{Value, json};

pub fn agent_definitions() -> Vec<ToolDefinition> {
    [
        ("agent_spawn", "Delegate a task to a child. Root is level 1; level 4 cannot spawn. Children default to read-only. Writable children receive isolated Git worktrees.",
         json!({"prompt":{"type":"string"},"tools":{"type":"array","items":{"type":"string"}},"read_only":{"type":"boolean"},"task_key":{"type":"string","description":"Stable work-item key; identical keys in the same ownership/workspace revision reuse the existing child."}}), vec!["prompt"]),
        ("agent_wait", "Wait for the selected agent IDs. Returns status, results and any separate workspaces. Uses no model slot while waiting.",
         json!({"agents":{"type":"array","items":{"type":"string"},"minItems":1}}), vec!["agents"]),
        ("agent_status", "Inspect this agent and its descendants. Results are recorded by the supervisor.",
         json!({}), vec![]),
        ("agent_result", "Read a bounded byte page of a recorded owned agent result; use agent_wait for completion notifications.",
         json!({"agent":{"type":"string"},"offset":{"type":"integer","minimum":0},"max_bytes":{"type":"integer","minimum":1,"maximum":16384}}), vec!["agent"]),
        ("agent_send", "Send an owned agent bounded guidance, delivered at its next safe turn boundary.",
         json!({"agent":{"type":"string"},"message":{"type":"string"}}), vec!["agent","message"]),
        ("agent_cancel", "Cancel an owned descendant and its subtree, including managed tool processes.",
         json!({"agent":{"type":"string"}}), vec!["agent"]),
        ("task_handoff", "Transfer a quiescent task to an idle owned agent. Delegation depth and authority do not reset.",
         json!({"task":{"type":"string"},"agent":{"type":"string"}}), vec!["task","agent"]),
        ("swarm_set", "Root only: enable delegation or stop admitting new agents while existing agents drain.",
         json!({"enabled":{"type":"boolean"}}), vec!["enabled"]),
        ("milestone", "With a Git policy and milestone workflow installed: freeze your workspace for semantic commit review, then park until the commit or revision feedback arrives.",
         json!({"summary":{"type":"string"}}), vec!["summary"]),
    ].into_iter().map(|(name, description, properties, required)| ToolDefinition {
        name: name.into(), description: description.into(),
        input_schema: json!({"type":"object","properties":properties,"required":required,"additionalProperties":false}),
        idempotent: true, writes: false,
    }).collect()
}

pub(crate) fn is_agent_tool(name: &str) -> bool {
    matches!(
        name,
        "agent_spawn"
            | "agent_result"
            | "agent_wait"
            | "agent_status"
            | "agent_send"
            | "agent_cancel"
            | "task_handoff"
            | "swarm_set"
            | "milestone"
    )
}

pub(crate) fn argument_text(input: &Value, key: &str) -> mue_core::Result<String> {
    input
        .get(key)
        .and_then(Value::as_str)
        .map(str::to_owned)
        .ok_or_else(|| mue_core::Error::new("tool_arguments", format!("{key} must be a string")))
}
