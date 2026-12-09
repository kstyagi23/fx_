use mue_control::{AgentStatus, ROOT, RunLimits, Supervisor};
use std::collections::BTreeSet;

fn state() -> Supervisor {
    Supervisor::new(
        "test".into(),
        "work".into(),
        BTreeSet::from(["read_file".into()]),
        true,
        RunLimits::default(),
    )
    .unwrap()
}

#[test]
fn four_levels_apply_to_direct_and_deferred_creators_and_deduplicate_creation() {
    let mut s = state();
    let a = s.spawn(ROOT, "1", "a".into(), None, true).unwrap();
    assert_eq!(
        s.spawn(ROOT, "1", "ignored replay".into(), None, true)
            .unwrap(),
        a
    );
    let b = s.spawn(&a, "2", "b".into(), None, true).unwrap();
    let c = s.spawn(&b, "3", "c".into(), None, true).unwrap();
    assert_eq!(s.agents[&c].level, 4);
    assert_eq!(
        s.spawn(&c, "deferred", "d".into(), None, true)
            .unwrap_err()
            .code,
        "delegation_depth"
    );
    assert!(
        s.spawn(
            &a,
            "escalate",
            "x".into(),
            Some(BTreeSet::from(["write_file".into()])),
            true
        )
        .is_err()
    );
    assert!(s.spawn(&a, "write", "x".into(), None, false).is_err());
    s.validate().unwrap();
}

#[test]
fn waiting_is_downward_only_and_transfer_preserves_level_floor() {
    let mut s = state();
    let a = s.spawn(ROOT, "1", "a".into(), None, true).unwrap();
    let b = s.spawn(&a, "2", "b".into(), None, true).unwrap();
    let c = s.spawn(&b, "3", "c".into(), None, true).unwrap();
    assert!(s.wait_for(&c, "wait".into(), vec![ROOT.into()]).is_err());
    s.agents.get_mut(&a).unwrap().status = AgentStatus::Completed;
    let task = s.agents[&c].task.clone();
    s.handoff(ROOT, &task, &a).unwrap();
    assert_eq!(s.tasks[&task].generation, 2);
    assert_eq!(s.tasks[&task].level_floor, 4);
    assert_eq!(
        s.spawn(&a, "new", "reset?".into(), None, true)
            .unwrap_err()
            .code,
        "delegation_depth"
    );
    s.validate().unwrap();
}
