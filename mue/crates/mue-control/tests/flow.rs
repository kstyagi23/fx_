use mue_control::{
    AgentStatus, DomainEvent, FlowBook, FlowScope, FlowStatus, Program, ROOT, RunLimits, Supervisor,
};
use serde_json::json;
use std::collections::BTreeSet;

fn state() -> Supervisor {
    Supervisor::new(
        "fixture".into(),
        "work".into(),
        BTreeSet::new(),
        true,
        RunLimits::default(),
    )
    .unwrap()
}
fn scope(level: u8) -> FlowScope {
    FlowScope {
        creator: ROOT.into(),
        level_floor: level,
        tools: BTreeSet::new(),
        read_only: false,
    }
}
fn program(value: serde_json::Value) -> Program {
    serde_json::from_value(value).unwrap()
}

#[test]
fn event_cursor_deduplicates_delivery_and_state_registration_checks_present_truth() {
    let mut state = state();
    let event_program = program(
        json!({"version":1,"id":"event","on":{"type":"event","kind":"signal.ready"},
        "max_activations":3,"steps":[{"op":"return","value":"done"}]}),
    );
    let mut book = FlowBook::default();
    book.install(event_program, scope(1), &state, 0).unwrap();
    let event = DomainEvent {
        sequence: 2,
        kind: "signal.ready".into(),
        source: ROOT.into(),
        payload: json!({}),
    };
    state.sequence = 2;
    book.observe(&state, std::slice::from_ref(&event), 0);
    book.observe(&state, &[event], 0);
    assert_eq!(book.activations, 1);
    state.agents.get_mut(ROOT).unwrap().status = AgentStatus::Completed;
    book.install(
        program(json!({"version":1,"id":"present","on":{"type":"state",
        "condition":{"op":"eq","left":{"ref":"agents.root.status"},"right":"completed"}},
        "steps":[{"op":"return","value":true}]})),
        scope(1),
        &state,
        0,
    )
    .unwrap();
    book.observe(&state, &[], 0);
    assert_eq!(book.activations, 2);
    book.advance(&state, 0);
    assert!(!book.pending_required());
    book.validate(&state.limits).unwrap();
}

#[test]
fn disabled_and_cancelled_workflows_keep_their_required_status_on_restore() {
    let state = state();
    for required in [false, true] {
        let mut book = FlowBook::default();
        book.install(
            program(json!({
                "version":1,"id":"check","required":required,
                "on":{"type":"after","milliseconds":1},
                "steps":[{"op":"return","value":true}]
            })),
            scope(1),
            &state,
            0,
        )
        .unwrap();
        assert_eq!(book.pending_required(), required);
        assert!(!book.failed_required());
        let mut disabled = book.clone();
        disabled.programs.get_mut("check").unwrap().disabled = true;
        book.observe(&state, &[], 1);
        let mut cancelled = book.clone();
        cancelled.instances.get_mut("check-1").unwrap().status = FlowStatus::Cancelled;
        for saved in [disabled, cancelled] {
            let restored: FlowBook =
                serde_json::from_slice(&serde_json::to_vec(&saved).unwrap()).unwrap();
            restored.validate(&state.limits).unwrap();
            assert!(!restored.pending_required());
            assert_eq!(restored.failed_required(), required);
        }
        book.advance(&state, 1);
        assert!(!book.pending_required());
        assert!(!book.failed_required());
    }
}

#[test]
fn timers_and_program_counters_survive_serialization_without_replaying_steps() {
    let state = state();
    let mut book = FlowBook::default();
    book.install(
        program(
            json!({"version":1,"id":"clock","on":{"type":"after","milliseconds":10},
        "steps":[{"op":"set","name":"value","value":42},{"op":"delay","milliseconds":100},
                 {"op":"return","value":{"ref":"vars.value"}}]}),
        ),
        scope(1),
        &state,
        100,
    )
    .unwrap();
    book.observe(&state, &[], 109);
    assert_eq!(book.activations, 0);
    book.observe(&state, &[], 110);
    book.advance(&state, 110);
    assert_eq!(book.instances["clock-1"].pc, 2);
    let mut restored: FlowBook =
        serde_json::from_slice(&serde_json::to_vec(&book).unwrap()).unwrap();
    restored.observe(&state, &[], 210);
    restored.advance(&state, 210);
    assert_eq!(restored.activations, 1);
    assert_eq!(restored.instances["clock-1"].status, FlowStatus::Completed);
    assert_eq!(restored.instances["clock-1"].result, 42);
}

#[test]
fn programs_cannot_emit_host_facts_expand_unboundedly_or_delegate_past_scope() {
    let state = state();
    let mut book = FlowBook::default();
    let invoke = program(
        json!({"version":1,"id":"escape","on":{"type":"after","milliseconds":0},
        "steps":[{"op":"invoke","prompt":"escape","save":"child"}]}),
    );
    assert_eq!(
        book.install(invoke, scope(4), &state, 0).unwrap_err().code,
        "delegation_depth"
    );
    assert!(
        program(
            json!({"version":1,"id":"forge","on":{"type":"after","milliseconds":0},
        "steps":[{"op":"emit","kind":"candidate.verified","payload":{}}]})
        )
        .compile()
        .is_err()
    );
    assert!(
        program(
            json!({"version":1,"id":"fuel","on":{"type":"after","milliseconds":0},
        "steps":[{"op":"repeat","times":32,"steps":[{"op":"repeat","times":32,"steps":[
            {"op":"set","name":"a","value":1},{"op":"set","name":"b","value":2}]}]}]})
        )
        .compile()
        .is_err()
    );
}

#[test]
fn integer_conditions_do_not_round_large_identifiers() {
    let condition: mue_control::Condition = serde_json::from_value(json!({
        "op":"gt","left":18446744073709551615u64,"right":18446744073709551614u64
    }))
    .unwrap();
    assert!(condition.evaluate(&json!({})).unwrap());
}
