use crate::{CeBytes, input_json};
use mue_control::{AgentStatus, FlowBook, FlowScope, ROOT, RunLimits, Supervisor, TaskStatus};
use mue_core::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    panic::{AssertUnwindSafe, catch_unwind},
    ptr,
};

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    state: Supervisor,
    flows: FlowBook,
}

pub struct MueControlHandle {
    snapshot: Option<Snapshot>,
    output: Vec<u8>,
    status: i32,
}

#[unsafe(no_mangle)]
pub extern "C" fn mue_control_abi_version() -> u32 {
    1
}

/// # Safety
/// `data` names `len` readable bytes for this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_control_create(data: *const u8, len: usize) -> *mut MueControlHandle {
    catch_unwind(AssertUnwindSafe(|| {
        let mut handle = MueControlHandle {
            snapshot: None,
            output: Vec::new(),
            status: 0,
        };
        // SAFETY: the caller supplies the readable input range.
        let result = unsafe { input_json(data, len) }.and_then(|value| {
            #[derive(Deserialize)]
            #[serde(deny_unknown_fields)]
            struct Create {
                id: String,
                prompt: String,
                #[serde(default)]
                tools: BTreeSet<String>,
                #[serde(default)]
                swarm: bool,
                #[serde(default)]
                limits: RunLimits,
            }
            let input: Create = serde_json::from_value(value)
                .map_err(|e| Error::new("control_input", e.to_string()))?;
            handle.snapshot = Some(Snapshot {
                state: Supervisor::new(
                    input.id,
                    input.prompt,
                    input.tools,
                    input.swarm,
                    input.limits,
                )?,
                flows: FlowBook::default(),
            });
            Ok(Value::Null)
        });
        output(&mut handle, result);
        Box::into_raw(Box::new(handle))
    }))
    .unwrap_or(ptr::null_mut())
}

/// # Safety
/// `handle` is a live exclusive handle and `data` names `len` readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_control_apply(
    handle: *mut MueControlHandle,
    data: *const u8,
    len: usize,
) -> i32 {
    if handle.is_null() {
        return 2;
    }
    catch_unwind(AssertUnwindSafe(|| {
        // SAFETY: the caller grants exclusive access to its live handle.
        let handle = unsafe { &mut *handle };
        // SAFETY: the caller supplies the readable input range.
        let previous = handle.snapshot.clone();
        // SAFETY: the caller supplies the readable input range for this call.
        let result = unsafe { input_json(data, len) }
            .and_then(|value| apply(handle, value))
            .and_then(|value| {
                if let Some(snapshot) = &handle.snapshot {
                    snapshot.state.validate()?;
                    snapshot.flows.validate(&snapshot.state.limits)?;
                    if serde_json::to_vec(snapshot)
                        .map_err(|_| Error::new("control_encode", "invalid state"))?
                        .len()
                        > 8 * 1024 * 1024
                    {
                        return Err(Error::new("control_limit", "control state exceeds 8 MiB"));
                    }
                }
                Ok(value)
            });
        if result.is_err() {
            handle.snapshot = previous;
        }
        output(handle, result);
        handle.status
    }))
    .unwrap_or(3)
}

/// # Safety
/// `handle` is live and immutable for this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_control_status(handle: *const MueControlHandle) -> i32 {
    if handle.is_null() {
        return 2;
    }
    // SAFETY: caller retains a live immutable handle.
    unsafe { (*handle).status }
}

/// # Safety
/// Handle is live. Returned bytes are borrowed until apply/free.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_control_output(handle: *const MueControlHandle) -> CeBytes {
    if handle.is_null() {
        return CeBytes {
            data: ptr::null(),
            len: 0,
        };
    }
    // SAFETY: caller retains a live immutable handle.
    let handle = unsafe { &*handle };
    CeBytes {
        data: handle.output.as_ptr(),
        len: handle.output.len(),
    }
}

/// # Safety
/// Return a live owned control handle exactly once, or pass null.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_control_free(handle: *mut MueControlHandle) {
    if !handle.is_null() {
        // SAFETY: caller transfers ownership of this allocation back once.
        drop(unsafe { Box::from_raw(handle) });
    }
}

fn output(handle: &mut MueControlHandle, result: Result<Value>) {
    handle.status = if result.is_ok() { 0 } else { 1 };
    handle.output = serde_json::to_vec(&match result {
        Ok(value) => json!({"ok":true,"value":value}),
        Err(error) => json!({"ok":false,"error":error}),
    })
    .unwrap_or_else(|_| b"{\"ok\":false}".to_vec());
}

fn text(value: &Value, key: &str) -> Result<String> {
    value[key]
        .as_str()
        .map(str::to_owned)
        .ok_or_else(|| Error::new("control_input", format!("{key} must be text")))
}

fn apply(handle: &mut MueControlHandle, input: Value) -> Result<Value> {
    if input["op"] == "restore" {
        let mut snapshot: Snapshot = serde_json::from_value(input["snapshot"].clone())
            .map_err(|e| Error::new("control_snapshot", e.to_string()))?;
        snapshot.state.upgrade()?;
        snapshot.flows.validate(&snapshot.state.limits)?;
        handle.snapshot = Some(snapshot);
        return Ok(Value::Null);
    }
    let snapshot = handle
        .snapshot
        .as_mut()
        .ok_or_else(|| Error::new("control_state", "handle has no valid state"))?;
    let now = input["now_ms"].as_u64().unwrap_or(0);
    match input["op"].as_str() {
        Some("snapshot") | Some("status") => serde_json::to_value(&snapshot)
            .map_err(|_| Error::new("control_output", "cannot encode snapshot")),
        Some("spawn") => {
            let caller = text(&input, "caller")?;
            let tools = input
                .get("tools")
                .map(|v| {
                    serde_json::from_value(v.clone())
                        .map_err(|_| Error::new("control_input", "tools must be a name array"))
                })
                .transpose()?;
            let child = snapshot.state.spawn(
                &caller,
                &text(&input, "key")?,
                text(&input, "prompt")?,
                tools,
                input["read_only"].as_bool().unwrap_or(true),
            )?;
            Ok(json!({"agent_id":child,"level":snapshot.state.agents[&child].level}))
        }
        Some("reserve_model") => {
            snapshot.state.reserve_model(
                &text(&input, "effect")?,
                input["tokens"].as_u64().ok_or_else(|| {
                    Error::new("control_input", "tokens must be an unsigned integer")
                })?,
            )?;
            Ok(Value::Null)
        }
        Some("settle_model") => {
            snapshot
                .state
                .settle_model(&text(&input, "effect")?, input["tokens"].as_u64());
            Ok(Value::Null)
        }
        Some("finish_agent") => {
            let id = text(&input, "agent")?;
            let agent = snapshot
                .state
                .agents
                .get_mut(&id)
                .ok_or_else(|| Error::new("agent_missing", "unknown agent"))?;
            let success = input["success"]
                .as_bool()
                .ok_or_else(|| Error::new("control_input", "success must be boolean"))?;
            agent.status = if success {
                AgentStatus::Completed
            } else {
                AgentStatus::Failed
            };
            agent.result = Some(input["result"].clone());
            agent.wait = None;
            let task = agent.task.clone();
            let status = agent.status;
            snapshot
                .state
                .tasks
                .get_mut(&task)
                .expect("owned task")
                .status = if success {
                TaskStatus::Submitted
            } else {
                TaskStatus::Failed
            };
            snapshot
                .state
                .emit("agent.completed", &id, json!({"status":status}))?;
            Ok(Value::Null)
        }
        Some("flow_install") => {
            let caller = text(&input, "caller")?;
            let agent = snapshot
                .state
                .agents
                .get(&caller)
                .ok_or_else(|| Error::new("agent_missing", "unknown creator"))?;
            let scope = FlowScope {
                creator: caller,
                level_floor: agent
                    .level
                    .max(snapshot.state.tasks[&agent.task].level_floor),
                tools: agent.tools.clone(),
                read_only: agent.read_only,
            };
            let program = serde_json::from_value(input["program"].clone())
                .map_err(|e| Error::new("flow_program", e.to_string()))?;
            Ok(json!({"flow_id":snapshot.flows.install(program,scope,&snapshot.state,now)?}))
        }
        Some("advance") => {
            snapshot
                .flows
                .observe(&snapshot.state, &snapshot.state.events, now);
            snapshot.state.events.clear();
            serde_json::to_value(snapshot.flows.advance(&snapshot.state, now))
                .map_err(|_| Error::new("control_output", "cannot encode actions"))
        }
        Some("flow_result") => {
            let id = text(&input, "instance")?;
            let flow = snapshot
                .flows
                .instances
                .get(&id)
                .ok_or_else(|| Error::new("flow_missing", "unknown flow instance"))?;
            if input["pc"].as_u64() != Some(flow.pc as u64)
                || flow.status != mue_control::FlowStatus::Waiting
            {
                return Err(Error::new(
                    "flow_result",
                    "result does not match the pending instruction",
                ));
            }
            snapshot.flows.accept(
                &id,
                input["save"].as_str().unwrap_or(""),
                input["value"].clone(),
            )?;
            Ok(Value::Null)
        }
        Some("publication_gate") => {
            let evidence = serde_json::from_value(input["evidence"].clone())
                .map_err(|_| Error::new("control_input", "invalid verification receipt"))?;
            let candidate = serde_json::from_value(input["candidate"].clone())
                .map_err(|_| Error::new("control_input", "invalid candidate"))?;
            mue_control::publication_gate(
                &evidence,
                &candidate,
                input["quiescent"].as_bool().unwrap_or(false),
            )?;
            Ok(Value::Null)
        }
        Some("root") => Ok(json!({"agent_id":ROOT})),
        _ => Err(Error::new("control_operation", "unknown control operation")),
    }
}
