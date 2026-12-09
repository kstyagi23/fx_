use crate::{Tool, ToolContext, ToolFuture};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{collections::BTreeSet, io::Read};

/// Versioned, user-pinned checks. Agents can inspect but cannot weaken them.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TaskContract {
    pub version: u32,
    pub artifacts: Vec<ArtifactRequirement>,
    #[serde(default)]
    pub assertions: Vec<mue_control::Condition>,
    #[serde(default)]
    pub calculations: Vec<CalculationCheck>,
    #[serde(default = "repair_count")]
    pub max_repairs: u32,
    #[serde(default)]
    pub require_children_success: bool,
}

fn repair_count() -> u32 {
    2
}
fn minimum_bytes() -> usize {
    1
}
fn maximum_bytes() -> usize {
    1_048_576
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ArtifactRequirement {
    pub id: String,
    pub path: String,
    #[serde(default)]
    pub sha256: Option<String>,
    #[serde(default)]
    pub json: bool,
    #[serde(default = "minimum_bytes")]
    pub min_bytes: usize,
    #[serde(default = "maximum_bytes")]
    pub max_bytes: usize,
    #[serde(default)]
    pub max_words: Option<usize>,
    #[serde(default)]
    pub required_pointers: Vec<String>,
    #[serde(default)]
    pub contains: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalculationCheck {
    pub id: String,
    pub expression: Value,
    pub equals: Value,
}

impl TaskContract {
    pub fn validate(&self) -> Result<()> {
        if self.version != 1
            || self.artifacts.is_empty()
            || self.artifacts.len() > 32
            || self.assertions.len() > 128
            || self.calculations.len() > 128
            || self.max_repairs > 5
            || serde_json::to_vec(self).map_or(true, |v| v.len() > 65536)
        {
            return Err(Error::new(
                "task_contract",
                "invalid contract version or bounds",
            ));
        }
        let mut ids = BTreeSet::new();
        for artifact in &self.artifacts {
            mue_control::identifier(&artifact.id)?;
            if artifact.sha256.as_ref().is_some_and(|hash| {
                hash.len() != 64 || !hash.bytes().all(|b| b.is_ascii_hexdigit())
            }) {
                return Err(Error::new(
                    "task_contract",
                    "artifact SHA-256 must contain 64 hexadecimal digits",
                ));
            }
            if !ids.insert(&artifact.id)
                || artifact.path.is_empty()
                || artifact.path.len() > 512
                || artifact.path.chars().any(char::is_control)
                || artifact.min_bytes > artifact.max_bytes
                || artifact.max_bytes > 1_048_576
                || artifact.required_pointers.len() > 128
                || artifact.contains.len() > 64
            {
                return Err(Error::new("task_contract", "invalid artifact requirement"));
            }
        }
        let mut calculation_ids = BTreeSet::new();
        for check in &self.calculations {
            mue_control::identifier(&check.id)?;
            if !calculation_ids.insert(&check.id) {
                return Err(Error::new(
                    "task_contract",
                    "calculation IDs must be unique",
                ));
            }
        }
        Ok(())
    }

    /// Read-only and bounded: rerunning verification has no external side effect.
    pub fn verify(&self, context: &ToolContext) -> Value {
        let mut errors = Vec::new();
        let mut contents = serde_json::Map::new();
        let mut hashes = serde_json::Map::new();
        let mut facts = serde_json::Map::new();
        if self.require_children_success && context.child_tasks_complete != Some(true) {
            errors.push("Required descendant tasks have not all completed successfully.".into());
        }
        for artifact in &self.artifacts {
            let read = (|| -> Result<()> {
                let path = context.resolve(&artifact.path, false)?;
                let mut bytes = Vec::new();
                std::fs::File::open(path)
                    .map_err(|e| crate::io_error("read required artifact", e))?
                    .take(artifact.max_bytes as u64 + 1)
                    .read_to_end(&mut bytes)
                    .map_err(|e| crate::io_error("read required artifact", e))?;
                if bytes.len() < artifact.min_bytes || bytes.len() > artifact.max_bytes {
                    return Err(Error::new(
                        "artifact_size",
                        "artifact is outside its byte bounds",
                    ));
                }
                let digest = crate::git::digest(&bytes);
                if artifact
                    .sha256
                    .as_ref()
                    .is_some_and(|expected| !expected.eq_ignore_ascii_case(&digest))
                {
                    return Err(Error::new(
                        "artifact_changed",
                        "artifact no longer matches its pinned SHA-256",
                    ));
                }
                hashes.insert(artifact.id.clone(), json!({"path":artifact.path,"sha256":crate::git::digest(&bytes),"bytes":bytes.len()}));
                let text = std::str::from_utf8(&bytes)
                    .map_err(|_| Error::new("artifact_text", "artifact must be UTF-8"))?
                    .trim_start_matches('\u{feff}');
                if text.trim().is_empty() {
                    return Err(Error::new("artifact_empty", "required artifact is empty"));
                }
                let words = text.split_whitespace().count();
                if artifact.max_words.is_some_and(|limit| words > limit) {
                    errors.push(format!(
                        "{}: {words} words exceeds {}",
                        artifact.path,
                        artifact.max_words.unwrap()
                    ));
                }
                for required in &artifact.contains {
                    if !text.contains(required) {
                        errors.push(format!(
                            "{}: missing required text {:?}",
                            artifact.path, required
                        ));
                    }
                }
                let value = if artifact.json {
                    serde_json::from_str::<Value>(text)
                        .map_err(|e| Error::new("artifact_json", e.to_string()))?
                } else {
                    json!(text)
                };
                for pointer in &artifact.required_pointers {
                    if value.pointer(pointer).is_none() {
                        errors.push(format!("{}: missing JSON pointer {pointer}", artifact.path));
                    }
                }
                contents.insert(artifact.id.clone(), value);
                Ok(())
            })();
            if let Err(error) = read {
                errors.push(format!("{}: {error}", artifact.path));
            }
        }
        let data = json!({"artifacts":contents});
        for (index, assertion) in self.assertions.iter().enumerate() {
            match assertion.evaluate(&data) {
                Ok(true) => {}
                Ok(false) => errors.push(format!("assertion {index} is false")),
                Err(error) => errors.push(format!("assertion {index}: {error}")),
            }
        }
        for check in &self.calculations {
            match crate::calculate::check(&check.expression, &check.equals, &data) {
                Ok(value) => {
                    facts.insert(check.id.clone(), value);
                }
                Err(error) => errors.push(format!("calculation {}: {error}", check.id)),
            }
            if serde_json::to_vec(&facts).map_or(true, |v| v.len() > 16384) {
                facts.clear();
                errors.push(
                    "calculation evidence exceeds 16 KiB; declare fewer or smaller facts".into(),
                );
                break;
            }
        }
        errors.truncate(32);
        for error in &mut errors {
            if error.len() > 512 {
                let mut end = 500;
                while !error.is_char_boundary(end) {
                    end -= 1;
                }
                error.truncate(end);
                error.push_str("...");
            }
        }
        json!({"status":if errors.is_empty() {"verified"} else {"failed"},
            "contract_sha256":crate::git::digest(&serde_json::to_vec(self).unwrap_or_default()),
            "artifact_hashes":hashes,"facts":facts,"errors":errors,
            "scope":"Only the explicitly configured artifact, assertion and arithmetic checks."})
    }
}

pub(crate) struct TaskCheck;
impl Tool for TaskCheck {
    fn definition(&self) -> ToolDefinition {
        ToolDefinition {
            name: "task_check".into(),
            description: "Run the user-pinned read-only artifact and arithmetic acceptance checks. Returns verified/failed/not_configured, precise correction feedback, artifact hashes and computed facts. Use these facts in the final report; not_configured does not establish correctness.".into(),
            input_schema: json!({"type":"object","properties":{},"additionalProperties":false}),
            idempotent: true, writes: false,
        }
    }
    fn execute<'a>(
        &'a self,
        _id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            if !input.as_object().is_some_and(|v| v.is_empty()) {
                return Err(Error::new(
                    "tool_arguments",
                    "task_check takes no arguments",
                ));
            }
            let receipt = match &context.contract {
                Some(contract) => contract.verify(context),
                None => json!({"status":"not_configured","errors":[]}),
            };
            let content = receipt.to_string();
            if content.len() > context.max_output_bytes {
                return Err(Error::new(
                    "task_check_output",
                    "verification receipt exceeds the tool output bound",
                ));
            }
            Ok(ToolOutput::success(content))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn contract_detects_missing_outputs_wrong_claims_and_word_overruns() {
        let directory = tempfile::tempdir().unwrap();
        let context =
            ToolContext::new(directory.path(), tokio_util::sync::CancellationToken::new()).unwrap();
        let contract: TaskContract = serde_json::from_value(json!({
            "version":1,
            "artifacts":[{"id":"data","path":"data.json","json":true,"required_pointers":["/net"]},
                         {"id":"report","path":"REPORT.md","max_words":3}],
            "calculations":[{"id":"reconciliation","expression":{"op":"sub","args":[{"ref":"/artifacts/data/gross"},{"ref":"/artifacts/data/refunds"},{"ref":"/artifacts/data/net"}]},"equals":0}]
        })).unwrap();
        contract.validate().unwrap();
        assert_eq!(contract.verify(&context)["status"], "failed");
        std::fs::write(
            directory.path().join("data.json"),
            r#"{"gross":100,"refunds":20,"net":80}"#,
        )
        .unwrap();
        std::fs::write(directory.path().join("REPORT.md"), "one two three four").unwrap();
        assert_eq!(contract.verify(&context)["status"], "failed");
        let mut contract = contract;
        contract.calculations[0].expression = json!({"op":"sub","args":[
            {"op":"sub","args":[{"ref":"/artifacts/data/gross"},{"ref":"/artifacts/data/refunds"}]},
            {"ref":"/artifacts/data/net"}]});
        std::fs::write(directory.path().join("REPORT.md"), "Net is 80.").unwrap();
        assert_eq!(contract.verify(&context)["status"], "verified");
        std::fs::write(
            directory.path().join("data.json"),
            r#"{"gross":100,"refunds":20,"net":90}"#,
        )
        .unwrap();
        assert_eq!(contract.verify(&context)["status"], "failed");
    }
}
