//! Version 1 C interface. The host owns all effects and serializes access to a
//! handle. Output bytes remain valid until its next operation or destruction.

use mue_core::{Completion, Engine, EngineConfig, Error, ToolDefinition, ToolOutput};
use serde_json::{Value, json};
mod control;
use std::{
    panic::{AssertUnwindSafe, catch_unwind},
    ptr, slice,
};

const MAX_INPUT_BYTES: usize = 16 * 1024 * 1024;

pub struct CeHandle {
    engine: Option<Engine>,
    output: Vec<u8>,
    status: i32,
}

#[repr(C)]
pub struct CeBytes {
    pub data: *const u8,
    pub len: usize,
}

#[unsafe(no_mangle)]
pub extern "C" fn ce_abi_version() -> u32 {
    1
}

/// Creates a handle, including on a configuration error; inspect ce_status and
/// ce_output. A null result means an internal panic was contained.
///
/// # Safety
/// `data` must name `len` readable bytes for this call, or be null with len zero.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ce_create(data: *const u8, len: usize) -> *mut CeHandle {
    catch_unwind(AssertUnwindSafe(|| {
        let mut handle = CeHandle {
            engine: None,
            output: Vec::new(),
            status: 0,
        };
        // SAFETY: the caller provides the readable byte range described above.
        let result = unsafe { input_json(data, len) }.and_then(|value| {
            let config: EngineConfig = serde_json::from_value(value["config"].clone())
                .map_err(|_| Error::new("invalid_config", "invalid engine configuration"))?;
            let tools: Vec<ToolDefinition> = serde_json::from_value(value["tools"].clone())
                .map_err(|_| Error::new("invalid_tools", "invalid tool contracts"))?;
            handle.engine = Some(Engine::new(config, tools)?);
            Ok(Value::Null)
        });
        set_output(&mut handle, result);
        Box::into_raw(Box::new(handle))
    }))
    .unwrap_or(ptr::null_mut())
}

/// Runs an operation: prompt, next, model_result, tool_result, snapshot,
/// restore, recover, context_overflow, or cancel. Returns 0 for success, 1 for an operation error,
/// 2 for a null handle, and 3 for a contained panic.
///
/// # Safety
/// `handle` must be a live, exclusively borrowed handle from ce_create.
/// `data` must name `len` readable bytes, or be null with len zero.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ce_apply(handle: *mut CeHandle, data: *const u8, len: usize) -> i32 {
    if handle.is_null() {
        return 2;
    }
    catch_unwind(AssertUnwindSafe(|| {
        // SAFETY: handle validity and exclusive access are the caller's contract.
        let handle = unsafe { &mut *handle };
        // SAFETY: input range validity is the caller's contract.
        let result = unsafe { input_json(data, len) }.and_then(|input| apply(handle, input));
        set_output(handle, result);
        handle.status
    }))
    .unwrap_or(3)
}

/// # Safety
/// `handle` is a live handle, with no simultaneous mutation.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ce_status(handle: *const CeHandle) -> i32 {
    if handle.is_null() {
        return 2;
    }
    // SAFETY: caller keeps the handle live and immutable during this read.
    unsafe { (*handle).status }
}

/// # Safety
/// `handle` is live, with no simultaneous mutation. The returned memory is
/// borrowed until the next ce_apply or ce_free, and must not be freed by C.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ce_output(handle: *const CeHandle) -> CeBytes {
    if handle.is_null() {
        return CeBytes {
            data: ptr::null(),
            len: 0,
        };
    }
    // SAFETY: caller keeps the handle live and immutable during this read.
    let handle = unsafe { &*handle };
    CeBytes {
        data: handle.output.as_ptr(),
        len: handle.output.len(),
    }
}

/// # Safety
/// `handle` is null or a live handle from ce_create; call exactly once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ce_free(handle: *mut CeHandle) {
    if !handle.is_null() {
        // SAFETY: ownership of this ce_create allocation is returned exactly once.
        drop(unsafe { Box::from_raw(handle) });
    }
}

unsafe fn input_json(data: *const u8, len: usize) -> mue_core::Result<Value> {
    if len > MAX_INPUT_BYTES || data.is_null() {
        return Err(Error::new("ffi_input", "null or oversized input"));
    }
    // SAFETY: the public caller contract guarantees this readable range.
    let bytes = unsafe { slice::from_raw_parts(data, len) };
    serde_json::from_slice(bytes).map_err(|_| Error::new("ffi_input", "invalid input JSON"))
}

fn set_output(handle: &mut CeHandle, result: mue_core::Result<Value>) {
    handle.status = if result.is_ok() { 0 } else { 1 };
    let value = match result {
        Ok(value) => json!({"ok":true,"value":value}),
        Err(error) => json!({"ok":false,"error":error}),
    };
    handle.output = serde_json::to_vec(&value).unwrap_or_else(|_| b"{\"ok\":false}".to_vec());
}

fn apply(handle: &mut CeHandle, input: Value) -> mue_core::Result<Value> {
    if input["op"] == "restore" {
        let bytes = serde_json::to_vec(&input["snapshot"])
            .map_err(|_| Error::new("ffi_input", "invalid snapshot"))?;
        handle.engine = Some(Engine::restore(&bytes)?);
        return Ok(Value::Null);
    }
    let engine = handle
        .engine
        .as_mut()
        .ok_or_else(|| Error::new("ffi_state", "handle has no valid engine"))?;
    match input["op"].as_str() {
        Some("prompt") => {
            let text = input["text"]
                .as_str()
                .ok_or_else(|| Error::new("ffi_input", "prompt needs text"))?;
            engine.submit(text)?;
            Ok(Value::Null)
        }
        Some("next") => serialize(engine.next_action()?),
        Some("model_result") => {
            let completion: Completion = serde_json::from_value(input["completion"].clone())
                .map_err(|_| Error::new("ffi_input", "invalid model completion"))?;
            engine.accept_model(completion)?;
            Ok(Value::Null)
        }
        Some("tool_result") => {
            let id = input["id"]
                .as_str()
                .ok_or_else(|| Error::new("ffi_input", "tool result needs id"))?;
            let output: ToolOutput = serde_json::from_value(input["output"].clone())
                .map_err(|_| Error::new("ffi_input", "invalid tool result"))?;
            engine.accept_tool(id, output)?;
            Ok(Value::Null)
        }
        Some("snapshot") => serde_json::from_slice(&engine.snapshot()?)
            .map_err(|_| Error::new("ffi_state", "invalid generated snapshot")),
        Some("recover") => {
            engine.recover()?;
            Ok(Value::Null)
        }
        Some("context_overflow") => {
            engine.context_overflow_at(input["now_ms"].as_u64().unwrap_or(0))?;
            Ok(Value::Null)
        }
        Some("retry_ready_at") => serialize(engine.retry_ready_at_ms()),
        Some("set_recovery") => {
            let policy = serde_json::from_value(input["policy"].clone())
                .map_err(|_| Error::new("ffi_input", "invalid recovery policy"))?;
            engine.set_recovery(policy)?;
            Ok(Value::Null)
        }
        Some("retry_model") => {
            let failure = match input["failure"].as_str() {
                Some("http") => mue_core::Failure::Http(
                    input["status"]
                        .as_u64()
                        .and_then(|n| u16::try_from(n).ok())
                        .ok_or_else(|| Error::new("ffi_input", "HTTP retry requires a status"))?,
                ),
                Some("invalid_response") => mue_core::Failure::InvalidResponse,
                Some("transport") => mue_core::Failure::Transport,
                _ => return Err(Error::new("ffi_input", "unknown retry failure category")),
            };
            let policy = engine.config().recovery.retry.clone();
            serialize(engine.schedule_model_retry(
                &policy,
                failure,
                input["retry_after_ms"].as_u64(),
                input["now_ms"].as_u64().unwrap_or(0),
            )?)
        }
        Some("extend_steps") => {
            serialize(engine.extend_step_limit(input["now_ms"].as_u64().unwrap_or(0))?)
        }
        Some("raise_step_limit") => {
            let steps = input["steps"]
                .as_u64()
                .and_then(|n| u32::try_from(n).ok())
                .ok_or_else(|| Error::new("ffi_input", "steps must be a u32"))?;
            engine.raise_step_limit(steps)?;
            Ok(Value::Null)
        }
        Some("retry_compaction") => {
            let code = match input["code"].as_str() {
                Some("compaction_no_progress") => "compaction_no_progress",
                Some("model_output_limit") => "model_output_limit",
                _ => "compaction_failed",
            };
            serialize(engine.retry_compaction(
                &Error::new(code, "host rejected checkpoint"),
                input["now_ms"].as_u64().unwrap_or(0),
            )?)
        }
        Some("continue_task") => {
            let text = input["text"]
                .as_str()
                .ok_or_else(|| Error::new("ffi_input", "verification feedback needs text"))?;
            engine.continue_task(text)?;
            Ok(Value::Null)
        }
        Some("cancel") => serialize(engine.cancel()?),
        _ => Err(Error::new("ffi_input", "unknown operation")),
    }
}

fn serialize(value: impl serde::Serialize) -> mue_core::Result<Value> {
    serde_json::to_value(value).map_err(|_| Error::new("ffi_output", "could not encode result"))
}

#[unsafe(no_mangle)]
pub extern "C" fn mue_abi_version() -> u32 {
    ce_abi_version()
}

/// # Safety
/// Same readable-buffer contract as `ce_create`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_create(data: *const u8, len: usize) -> *mut CeHandle {
    // SAFETY: this alias preserves the public caller contract.
    unsafe { ce_create(data, len) }
}

/// # Safety
/// Same exclusive-handle and readable-buffer contract as `ce_apply`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_apply(handle: *mut CeHandle, data: *const u8, len: usize) -> i32 {
    // SAFETY: this alias preserves the public caller contract.
    unsafe { ce_apply(handle, data, len) }
}

/// # Safety
/// The handle must be live and immutable during this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_status(handle: *const CeHandle) -> i32 {
    // SAFETY: this alias preserves the public caller contract.
    unsafe { ce_status(handle) }
}

/// # Safety
/// Same handle and borrowed-buffer contract as `ce_output`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_output(handle: *const CeHandle) -> CeBytes {
    // SAFETY: this alias preserves the public caller contract.
    unsafe { ce_output(handle) }
}

/// # Safety
/// Return a live owned handle exactly once, or pass null.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn mue_free(handle: *mut CeHandle) {
    // SAFETY: this alias preserves the public caller contract.
    unsafe { ce_free(handle) }
}
