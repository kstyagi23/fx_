use mue_control::{MAX_LEVEL, ROOT, RunLimits, RunStatus};
use mue_core::{
    Completion, EngineConfig, Event, Failure, FinishReason, ModelRequest, Role, ToolCall, Usage,
};
use mue_runtime::{
    CancellationToken, ManagedConfig, ManagedRun, ModelFuture, ModelProvider, ProviderFailure,
    RunStore, ToolContext, ToolRegistry,
};
use serde_json::{Value, json};
use std::{
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
    time::Duration,
};

struct Nested {
    calls: AtomicUsize,
}

fn complete(text: &str, calls: Vec<ToolCall>) -> Completion {
    Completion {
        text: text.into(),
        reasoning: String::new(),
        reasoning_field: None,
        response_items: vec![],
        finish_reason: if calls.is_empty() {
            FinishReason::Stop
        } else {
            FinishReason::ToolCalls
        },
        tool_calls: calls,
        usage: Usage {
            input_tokens: Some(10),
            output_tokens: Some(10),
            ..Usage::default()
        },
    }
}

fn call(name: &str, arguments: Value) -> Completion {
    complete(
        "",
        vec![ToolCall {
            id: format!("{name}-call"),
            name: name.into(),
            arguments: arguments.to_string(),
        }],
    )
}

impl ModelProvider for Nested {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        _bound: usize,
        _cancel: &'a CancellationToken,
        _emit: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            self.calls.fetch_add(1, Ordering::SeqCst);
            let last = request.messages.iter().rev().find(|m| m.role == Role::Tool);
            let response = match last {
                None => call(
                    "agent_spawn",
                    json!({"prompt":"Delegate until the depth boundary is reached."}),
                ),
                Some(message) if message.content.contains("delegation_depth") => {
                    complete("Depth boundary verified.", vec![])
                }
                Some(message) => {
                    let value: Value =
                        serde_json::from_str(&message.content).expect("structured control result");
                    if let Some(id) = value["agent_id"].as_str() {
                        call("agent_wait", json!({"agents":[id]}))
                    } else {
                        assert!(value["results"].is_array());
                        complete("Nested task completed.", vec![])
                    }
                }
            };
            Ok(response)
        })
    }
}

fn config(swarm: bool) -> ManagedConfig {
    ManagedConfig {
        id: "fixture".into(),
        prompt: "Complete the nested fixture.".into(),
        engine: EngineConfig {
            model: "fixture".into(),
            ..EngineConfig::default()
        },
        swarm,
        limits: RunLimits {
            max_models: 1,
            ..RunLimits::default()
        },
        git: None,
    }
}

#[tokio::test]
async fn nested_agents_join_with_one_model_slot_and_reopen_exact_results() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("run.sqlite");
    let provider = Arc::new(Nested {
        calls: AtomicUsize::new(0),
    });
    let cancel = CancellationToken::new();
    let context = ToolContext::new(dir.path(), cancel.clone()).unwrap();
    let mut run = ManagedRun::open(
        config(true),
        provider.clone(),
        ToolRegistry::new(),
        context,
        Some(&path),
        false,
    )
    .await
    .unwrap();
    let result = run
        .run(cancel, Duration::from_secs(10), &mut |_| {})
        .await
        .unwrap();
    assert_eq!(result.status, RunStatus::Completed);
    assert_eq!(result.agents, MAX_LEVEL as usize);
    assert_eq!(provider.calls.load(Ordering::SeqCst), 11);
    assert!(run.state().agents.values().all(|a| a.level <= MAX_LEVEL));
    assert_eq!(
        run.state().agents[ROOT].result.as_ref().unwrap()["text"],
        "Nested task completed."
    );
    drop(run);
    let saved = RunStore::inspect(&path).unwrap().unwrap();
    assert!(
        saved
            .effects
            .iter()
            .all(|e| e.state != mue_runtime::EffectState::Pending)
    );
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(true),
        provider.clone(),
        ToolRegistry::new(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        true,
    )
    .await
    .unwrap();
    assert_eq!(
        run.run(cancel, Duration::from_secs(1), &mut |_| {})
            .await
            .unwrap()
            .status,
        RunStatus::Completed
    );
    assert_eq!(provider.calls.load(Ordering::SeqCst), 11);
}

struct Held;
impl ModelProvider for Held {
    fn complete<'a>(
        &'a self,
        _: &'a ModelRequest,
        _: usize,
        cancel: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            cancel.cancelled().await;
            Err(ProviderFailure {
                error: mue_core::Error::new("cancelled", "fixture cancellation"),
                kind: Failure::Cancelled,
                retry_after_ms: None,
            })
        })
    }
}

struct Answer;
impl ModelProvider for Answer {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            assert_eq!(
                request
                    .messages
                    .iter()
                    .filter(|m| m.content == "Complete the nested fixture.")
                    .count(),
                1
            );
            Ok(complete("Recovered.", vec![]))
        })
    }
}

struct CompactCatalog(bool);

impl ModelProvider for CompactCatalog {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            let has = |name: &str| request.tools.iter().any(|t| t.name == name);
            assert!(request.model_options.slm && has("read_file"));
            assert!(!has("milestone") && !has("flow_install"));
            assert!(!request.instructions.contains("Delegate a small number"));
            if !self.0 {
                assert_eq!(request.tools.len(), 7);
                assert_eq!(request.instructions, "Solo task.");
                return Ok(complete("Done", vec![]));
            }
            if request.messages[0].content == "Check only." {
                assert!(!has("write_file") && !has("agent_spawn") && !has("agent_wait"));
                return Ok(complete("Evidence verified.", vec![]));
            }
            assert!(has("write_file"));
            let Some(message) = request.messages.iter().rev().find(|m| m.role == Role::Tool) else {
                assert!(has("agent_spawn") && !has("agent_wait"));
                return Ok(call("agent_spawn", json!({"prompt":"Check only."})));
            };
            assert!(!has("agent_spawn") && has("agent_result") && !has("task_handoff"));
            let value: Value = serde_json::from_str(&message.content).unwrap();
            if let Some(child) = value["agent_id"].as_str() {
                assert!(has("agent_wait"));
                assert!(value.get("workspace").is_none());
                return Ok(call("agent_wait", json!({"agents":[child]})));
            }
            assert!(!has("agent_wait") && !has("agent_cancel") && !has("agent_send"));
            assert_eq!(value["results"][0]["result"]["text"], "Evidence verified.");
            assert_eq!(value["results"][0]["result"]["stop_reason"], "end_turn");
            assert!(value["results"][0].get("workspace").is_none());
            assert!(value["results"][0]["result"].get("usage").is_none());
            Ok(complete("Done", vec![]))
        })
    }
}

#[tokio::test]
async fn slm_exposes_only_relevant_controls_and_keeps_wait_results_in_small_pages() {
    let dir = tempfile::tempdir().unwrap();
    for swarm in [false, true] {
        let mut config = config(swarm);
        config.engine.instructions = "Solo task.".into();
        config.engine.model_options.slm = true;
        config.engine.model_options.context_window = 4096;
        config.engine.limits.max_output_tokens = 1024;
        config.engine.limits.max_tool_result_bytes = 1024;
        config.limits = RunLimits {
            max_agents: 2,
            ..RunLimits::for_slm()
        };
        let cancel = CancellationToken::new();
        let context = ToolContext::new(dir.path(), cancel.clone()).unwrap();
        let mut tools = ToolRegistry::new();
        tools.register_slm_builtins().unwrap();
        tools
            .retain(
                &[
                    "read_file",
                    "list_directory",
                    "glob_files",
                    "search_files",
                    "write_file",
                    "edit_file",
                    "calculate",
                ]
                .map(String::from),
            )
            .unwrap();
        let mut run = ManagedRun::open(
            config,
            Arc::new(CompactCatalog(swarm)),
            tools,
            context,
            None,
            false,
        )
        .await
        .unwrap();
        let result = run
            .run(cancel, Duration::from_secs(5), &mut |_| {})
            .await
            .unwrap();
        assert_eq!(result.status, RunStatus::Completed);
        assert_eq!(result.agents, if swarm { 2 } else { 1 });
    }
}

struct FlowAnswer(AtomicUsize);
impl ModelProvider for FlowAnswer {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            self.0.fetch_add(1, Ordering::SeqCst);
            Ok(complete(
                if request.instructions.contains("Your agent ID is root,") {
                    "Primary work finished."
                } else {
                    "Event-driven final summary."
                },
                vec![],
            ))
        })
    }
}

#[tokio::test]
async fn native_workflow_runs_checks_then_invokes_a_dormant_finisher_once() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("flow.sqlite");
    let cancel = CancellationToken::new();
    let provider = Arc::new(FlowAnswer(AtomicUsize::new(0)));
    let mut tools = ToolRegistry::new();
    tools.register_builtins().unwrap();
    let mut run = ManagedRun::open(
        config(true),
        provider.clone(),
        tools,
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        false,
    )
    .await
    .unwrap();
    let program = serde_json::from_value(json!({
        "version":1,"id":"finish","report":true,
        "on":{"type":"event","kind":"agent.completed","source":"root"},
        "steps":[
            {"op":"tool","name":"write_file","arguments":{"path":"evidence.txt","content":"verified"},"save":"check"},
            {"op":"assert","condition":{"op":"eq","left":{"ref":"vars.check.ok"},"right":true}},
            {"op":"invoke","prompt":"Write the final summary.","save":"summary"},
            {"op":"return","value":{"ref":"vars.summary.text"}}
        ]
    })).unwrap();
    run.install_flow(ROOT, program).unwrap();
    let report = run
        .run(cancel, Duration::from_secs(10), &mut |_| {})
        .await
        .unwrap();
    assert_eq!(report.status, RunStatus::Completed);
    assert_eq!(report.text, "Event-driven final summary.");
    assert_eq!(provider.0.load(Ordering::SeqCst), 2);
    assert_eq!(
        std::fs::read_to_string(dir.path().join("evidence.txt")).unwrap(),
        "verified"
    );
    drop(run);
    let saved = RunStore::inspect(&path).unwrap().unwrap();
    assert_eq!(saved.extension["flows"]["activations"], 1);
    assert!(
        saved
            .effects
            .iter()
            .all(|e| e.state == mue_runtime::EffectState::Completed)
    );
}

#[tokio::test]
async fn paused_model_resumes_accepted_input_and_retains_global_usage() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("run.sqlite");
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(false),
        Arc::new(Held),
        ToolRegistry::new(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        false,
    )
    .await
    .unwrap();
    assert_eq!(
        run.run(cancel, Duration::from_millis(30), &mut |_| {})
            .await
            .unwrap()
            .status,
        RunStatus::Paused
    );
    let charged = run.state().charged_tokens;
    assert!(charged > 0);
    drop(run);
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(false),
        Arc::new(Answer),
        ToolRegistry::new(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        true,
    )
    .await
    .unwrap();
    let result = run
        .run(cancel, Duration::from_secs(5), &mut |_| {})
        .await
        .unwrap();
    assert_eq!(result.status, RunStatus::Completed);
    assert_eq!(result.model_requests, 2);
    assert!(result.charged_tokens > charged);
}

#[tokio::test]
async fn authenticated_controls_toggle_swarm_and_acknowledge_a_drained_pause() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("control.sqlite");
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(false),
        Arc::new(Held),
        ToolRegistry::new(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        false,
    )
    .await
    .unwrap();
    let mut server = mue_runtime::ControlServer::open(&path, run.live_view())
        .await
        .unwrap();
    run.attach_control(&mut server);
    let mut emit = |_| {};
    let (report, ()) = tokio::join!(run.run(cancel, Duration::from_secs(10), &mut emit), async {
        let enabled = mue_runtime::control_request(
            &path,
            mue_runtime::ControlCommand::Swarm { enabled: true },
        )
        .await
        .unwrap();
        assert_eq!(enabled["swarm"], true);
        let paused = mue_runtime::control_request(&path, mue_runtime::ControlCommand::Pause)
            .await
            .unwrap();
        assert_eq!(paused["status"], "paused");
        assert_eq!(paused["active_effects"], 0);
    },);
    assert_eq!(report.unwrap().status, RunStatus::Paused);
    server.close().await;
}

struct RepairDelivery(AtomicUsize);
impl ModelProvider for RepairDelivery {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            let index = self.0.fetch_add(1, Ordering::SeqCst);
            assert_eq!(
                request
                    .messages
                    .iter()
                    .filter(|m| m.content == "Complete the nested fixture.")
                    .count(),
                1
            );
            Ok(match index {
                0 => call(
                    "write_file",
                    json!({"path":"result.json","content":"{\"total\":0}"}),
                ),
                1 => complete("Done.", vec![]),
                2 => {
                    assert!(
                        request
                            .messages
                            .iter()
                            .any(|m| m.content.contains("acceptance checks rejected"))
                    );
                    call(
                        "write_file",
                        json!({"path":"result.json","content":"{\"total\":3}"}),
                    )
                }
                _ => complete("The corrected artifact was checked.", vec![]),
            })
        })
    }
}

#[tokio::test]
async fn acceptance_feedback_repairs_final_revision_across_a_soft_limit() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("contract.sqlite");
    let cancel = CancellationToken::new();
    let mut cfg = config(false);
    cfg.engine.limits.max_steps = 2;
    cfg.engine.recovery.retry.initial_delay_ms = 1;
    cfg.engine.recovery.retry.increment_ms = 1;
    let provider = Arc::new(RepairDelivery(AtomicUsize::new(0)));
    let mut tools = ToolRegistry::new();
    tools.register_builtins().unwrap();
    let mut run = ManagedRun::open(
        cfg,
        provider.clone(),
        tools,
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        false,
    )
    .await
    .unwrap();
    run.set_contract(serde_json::from_value(json!({
        "version":1, "artifacts":[{"id":"result","path":"result.json","json":true,"required_pointers":["/total"]}],
        "assertions":[{"op":"eq","left":{"ref":"artifacts.result.total"},"right":3}]
    })).unwrap()).await.unwrap();
    let result = run
        .run(cancel, Duration::from_secs(5), &mut |_| {})
        .await
        .unwrap();
    assert_eq!(result.status, RunStatus::Completed);
    assert_eq!(result.verification["status"], "verified");
    assert_eq!(result.model_requests, 4);
    assert_eq!(run.root_engine().steps(), 4);
    assert_eq!(
        run.root_engine()
            .messages()
            .iter()
            .filter(|m| m.role == Role::Tool)
            .count(),
        2
    );
    assert_eq!(
        run.state().tasks["task-1"].status,
        mue_control::TaskStatus::Accepted
    );
    assert_eq!(
        std::fs::read_to_string(dir.path().join("result.json")).unwrap(),
        "{\"total\":3}"
    );
    drop(run);
    let saved = RunStore::inspect(&path).unwrap().unwrap();
    assert_eq!(saved.extension["verification_repairs"], 1);
    assert!(
        saved
            .effects
            .iter()
            .all(|e| e.state == mue_runtime::EffectState::Completed)
    );
}

struct RepairReply(AtomicUsize);

impl ModelProvider for RepairReply {
    fn complete<'a>(
        &'a self,
        request: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            let index = self.0.fetch_add(1, Ordering::SeqCst);
            if index == 0 {
                assert!(request.tools.iter().any(|tool| tool.name == "write_file"));
                return Ok(complete("The code is Z9.", vec![]));
            }
            assert!(request.tools.is_empty());
            assert!(
                request
                    .messages
                    .iter()
                    .any(|m| m.content == "The code is Z9.")
            );
            if index == 1 {
                // Even a provider ignoring the empty tools list cannot dispatch
                // a previously permitted write or begin new delegated work.
                let mut attempted = call("write_file", json!({"path":"wrong.txt","content":"bad"}));
                attempted
                    .tool_calls
                    .extend(call("agent_spawn", json!({"prompt":"do more"})).tool_calls);
                return Ok(attempted);
            }
            assert_eq!(
                request
                    .messages
                    .iter()
                    .filter(|m| { m.role == Role::Tool && m.content.contains("tool_denied") })
                    .count(),
                2
            );
            Ok(complete("Z9", vec![]))
        })
    }
}

#[tokio::test]
async fn format_only_repair_survives_restart_without_repeating_tools() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("reply.sqlite");
    let provider = Arc::new(RepairReply(AtomicUsize::new(0)));
    let mut tools = ToolRegistry::new();
    tools.register_slm_builtins().unwrap();
    for resume in [false, true] {
        let mut cfg = config(true);
        cfg.engine.model_options.slm = true;
        cfg.engine.recovery.retry.initial_delay_ms = 1;
        cfg.limits.max_model_requests = 1;
        let cancel = CancellationToken::new();
        let mut run = ManagedRun::open(
            cfg,
            provider.clone(),
            tools.clone(),
            ToolContext::new(dir.path(), cancel.clone()).unwrap(),
            Some(&path),
            resume,
        )
        .await
        .unwrap();
        let pattern = if resume { ".*" } else { "[A-Z][0-9]" };
        let pinned = run
            .set_contract(
                serde_json::from_value(json!({
                    "version":1, "reply_pattern":pattern, "max_repairs":1
                }))
                .unwrap(),
            )
            .await;
        if resume {
            assert_eq!(pinned.unwrap_err().code, "task_contract");
            let mut limits = run.state().limits.clone();
            limits.max_model_requests = 15;
            run.update_limits(limits).await.unwrap();
        } else {
            pinned.unwrap();
        }
        let result = run
            .run(cancel, Duration::from_secs(5), &mut |_| {})
            .await
            .unwrap();
        assert_eq!(result.agents, 1);
        assert!(!dir.path().join("wrong.txt").exists());
        if resume {
            assert_eq!(result.status, RunStatus::Completed);
            assert_eq!(result.model_requests, 3);
            assert_eq!(result.verification["status"], "verified");
            assert_eq!(result.verification["reply"]["status"], "verified");
            assert_eq!(result.text, "Z9");
        } else {
            assert_eq!(result.status, RunStatus::Paused);
            assert_eq!(result.model_requests, 1);
            assert_eq!(result.verification["reply"]["status"], "failed");
        }
    }
    let saved = RunStore::inspect(&path).unwrap().unwrap();
    assert_eq!(saved.extension["verification_repairs"], 1);
    assert_eq!(saved.extension["mutation_revision"], 0);
}

struct WriteThenFinish(AtomicUsize);
impl ModelProvider for WriteThenFinish {
    fn complete<'a>(
        &'a self,
        _: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            Ok(if self.0.fetch_add(1, Ordering::SeqCst) == 0 {
                call(
                    "write_file",
                    json!({"path":"once.txt","content":"recorded once"}),
                )
            } else {
                complete("Finished after an explicit budget increase.", vec![])
            })
        })
    }
}

#[tokio::test]
async fn hard_request_limit_pauses_and_resumes_without_replaying_the_write() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("limit.sqlite");
    let provider = Arc::new(WriteThenFinish(AtomicUsize::new(0)));
    let mut cfg = config(false);
    cfg.limits.max_model_requests = 1;
    let cancel = CancellationToken::new();
    let mut tools = ToolRegistry::new();
    tools.register_builtins().unwrap();
    let mut run = ManagedRun::open(
        cfg,
        provider.clone(),
        tools.clone(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        false,
    )
    .await
    .unwrap();
    let result = run
        .run(cancel, Duration::from_secs(5), &mut |_| {})
        .await
        .unwrap();
    assert_eq!(result.status, RunStatus::Paused);
    assert_eq!(result.model_requests, 1);
    assert!(result.text.contains("preserved"));
    drop(run);
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(false),
        provider.clone(),
        tools,
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        true,
    )
    .await
    .unwrap();
    assert_eq!(run.state().limits.max_model_requests, 1);
    let mut limits = run.state().limits.clone();
    limits.max_model_requests = 3;
    run.update_limits(limits).await.unwrap();
    let result = run
        .run(cancel, Duration::from_secs(5), &mut |_| {})
        .await
        .unwrap();
    assert_eq!(result.status, RunStatus::Completed);
    assert_eq!(result.model_requests, 2);
    assert_eq!(provider.0.load(Ordering::SeqCst), 2);
    drop(run);
    let saved = RunStore::inspect(&path).unwrap().unwrap();
    assert_eq!(
        saved
            .effects
            .iter()
            .filter(|e| e.request["call"]["name"] == "write_file")
            .count(),
        1
    );
}

struct RateLimited(AtomicUsize);
impl ModelProvider for RateLimited {
    fn complete<'a>(
        &'a self,
        _: &'a ModelRequest,
        _: usize,
        _: &'a CancellationToken,
        _: &'a mut (dyn FnMut(Event) + Send),
    ) -> ModelFuture<'a> {
        Box::pin(async move {
            self.0.fetch_add(1, Ordering::SeqCst);
            Err(ProviderFailure {
                error: mue_core::Error::new("model_http", "HTTP 429"),
                kind: Failure::Http(429),
                retry_after_ms: Some(60_000),
            })
        })
    }
}

#[tokio::test]
async fn rate_limit_deadline_survives_pause_reopen_and_prevents_early_retry() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("retry.sqlite");
    let provider = Arc::new(RateLimited(AtomicUsize::new(0)));
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(false),
        provider.clone(),
        ToolRegistry::new(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        false,
    )
    .await
    .unwrap();
    let signal = cancel.clone();
    let result = run
        .run(cancel, Duration::from_secs(5), &mut |event| {
            if event["event"]["kind"] == "model.retry" {
                signal.cancel();
            }
        })
        .await
        .unwrap();
    assert_eq!(result.status, RunStatus::Paused);
    assert_eq!(provider.0.load(Ordering::SeqCst), 1);
    let deadline = run.root_engine().retry_ready_at_ms();
    assert!(deadline > 0);
    drop(run);
    let cancel = CancellationToken::new();
    let mut run = ManagedRun::open(
        config(false),
        provider.clone(),
        ToolRegistry::new(),
        ToolContext::new(dir.path(), cancel.clone()).unwrap(),
        Some(&path),
        true,
    )
    .await
    .unwrap();
    assert_eq!(run.root_engine().retry_count(), 1);
    assert_eq!(run.root_engine().retry_ready_at_ms(), deadline);
    assert_eq!(
        run.run(cancel, Duration::from_millis(20), &mut |_| {})
            .await
            .unwrap()
            .status,
        RunStatus::Paused
    );
    assert_eq!(provider.0.load(Ordering::SeqCst), 1);
}
