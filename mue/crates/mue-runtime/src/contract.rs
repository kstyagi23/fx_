use crate::{Tool, ToolContext, ToolFuture};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::Read,
};

/// Versioned, user-pinned checks. Agents can inspect but cannot weaken them.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TaskContract {
    pub version: u32,
    #[serde(default)]
    pub artifacts: Vec<ArtifactRequirement>,
    #[serde(default)]
    pub assertions: Vec<mue_control::Condition>,
    #[serde(default)]
    pub calculations: Vec<CalculationCheck>,
    #[serde(default = "repair_count")]
    pub max_repairs: u32,
    #[serde(default)]
    pub require_children_success: bool,
    /// Optional full match against the submitted text, excluding outer whitespace.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reply_pattern: Option<String>,
}

fn reply_regex(pattern: &str) -> Result<regex::Regex> {
    let invalid = || Error::new("task_contract", "invalid or oversized reply_pattern");
    if pattern.is_empty() || pattern.len() > 512 {
        return Err(invalid());
    }
    let compile = |s: &str| {
        regex::RegexBuilder::new(s)
            .nest_limit(32)
            .size_limit(1024 * 1024)
            .dfa_size_limit(1024 * 1024)
            .build()
            .map_err(|_| invalid())
    };
    // Validate the standalone expression too, so unmatched parentheses
    // cannot escape the group that binds all alternatives to both anchors.
    compile(pattern)?;
    compile(&format!(r"\A(?:{pattern})\z"))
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
    /// A view of a pinned source file for assertions and calculations.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rows: Option<RowSelection>,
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

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum RowFormat {
    Csv,
    Json,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RowSelection {
    pub format: RowFormat,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub filter: BTreeMap<String, Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unique_by: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CalculationCheck {
    pub id: String,
    pub expression: Value,
    pub equals: Value,
}

impl TaskContract {
    /// Parse the original file bytes before fields and numeric spellings in
    /// assertion operands or calculation expressions can be lost to decoding.
    pub fn from_json(bytes: &[u8]) -> Result<Self> {
        if bytes.len() > 65_536 {
            return Err(Error::new("task_contract", "contract exceeds 64 KiB"));
        }
        let value = crate::calculate::checked_json(bytes, "task_contract")?;
        let contract: Self = serde_json::from_value(value)
            .map_err(|e| Error::new("task_contract", e.to_string()))?;
        contract.validate()?;
        Ok(contract)
    }

    /// Compact only the model's copy. Serde's full representation is used for
    /// persisted bindings and verification hashes, including after a restart.
    pub(crate) fn prompt_json(&self, slm: bool) -> serde_json::Result<String> {
        if !slm {
            return serde_json::to_string(self);
        }
        fn omit_defaults(object: &mut Value) {
            if let Some(fields) = object.as_object_mut() {
                fields.retain(|key, value| match key.as_str() {
                    "sha256" | "max_words" => !value.is_null(),
                    "min_bytes" => *value != minimum_bytes(),
                    "max_bytes" => *value != maximum_bytes(),
                    "max_repairs" => *value != repair_count(),
                    "json" | "require_children_success" => *value != false,
                    "contains" | "required_pointers" | "assertions" | "calculations" => {
                        value.as_array().is_none_or(|a| !a.is_empty())
                    }
                    _ => true,
                });
            }
        }
        // Never recurse into assertions, references or arithmetic operands:
        // false, null and empty collections can be meaningful values there.
        let mut view = serde_json::to_value(self)?;
        omit_defaults(&mut view);
        if let Some(artifacts) = view["artifacts"].as_array_mut() {
            for artifact in artifacts {
                omit_defaults(artifact);
            }
        }
        serde_json::to_string(&view)
    }

    pub fn validate(&self) -> Result<()> {
        if self.version != 1
            || (self.artifacts.is_empty() && self.reply_pattern.is_none())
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
        if let Some(pattern) = &self.reply_pattern {
            reply_regex(pattern)?;
        }
        if self.artifacts.iter().filter(|a| a.rows.is_some()).count() > 4 {
            return Err(Error::new("task_contract", "at most four row selections"));
        }
        let mut ids = BTreeSet::new();
        for artifact in &self.artifacts {
            if let Some(rows) = &artifact.rows {
                // A selection must never hide extra records in a generated
                // output. Only the exact input approved by the user can be filtered.
                if artifact.json || artifact.sha256.is_none() {
                    return Err(Error::new(
                        "task_contract",
                        "rows requires a pinned sha256; set rows.format instead of json",
                    ));
                }
                crate::calculate::validate_selection(&rows.filter, rows.unique_by.as_deref())
                    .map_err(|e| Error::new("task_contract", e.message))?;
            }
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

    /// Before submission a configured reply check is still pending.
    pub fn verify(&self, context: &ToolContext) -> Value {
        self.verify_submission(context, None)
    }

    /// Check the original response without normalizing, extracting or rewriting it.
    pub fn verify_reply(&self, context: &ToolContext, text: &str) -> Value {
        self.verify_submission(context, Some(text))
    }

    fn verify_submission(&self, context: &ToolContext, text: Option<&str>) -> Value {
        // The public Rust API can receive a directly constructed contract.
        if let Err(error) = self.validate() {
            return json!({"status":"failed", "errors":[error.to_string()],
                          "artifact_hashes":{}, "facts":{}});
        }
        let mut errors = Vec::new();
        let mut contents = serde_json::Map::new();
        let mut hashes = serde_json::Map::new();
        let mut facts = serde_json::Map::new();
        if self.require_children_success && context.child_tasks_complete != Some(true) {
            errors.push("Required descendant tasks have not all completed successfully.".into());
        }
        let mut row_bytes = 0;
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
                hashes.insert(
                    artifact.id.clone(),
                    json!({"path":artifact.path,"sha256":digest,"bytes":bytes.len()}),
                );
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
                let value = if let Some(rows) = &artifact.rows {
                    row_bytes += bytes.len();
                    if row_bytes > 1_048_576 {
                        return Err(Error::new(
                            "artifact_size",
                            "combined row selection inputs exceed 1 MiB",
                        ));
                    }
                    let raw = bytes.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(&bytes);
                    let mut table = match rows.format {
                        RowFormat::Csv => crate::calculate::csv_rows(raw)?,
                        RowFormat::Json => crate::calculate::checked_json(raw, "artifact_json")?,
                    };
                    let counts = crate::calculate::select_rows(
                        &mut table,
                        &rows.filter,
                        rows.unique_by.as_deref(),
                    )?;
                    hashes[&artifact.id]["selection"] = counts;
                    table
                } else if artifact.json {
                    crate::calculate::checked_json(text.as_bytes(), "artifact_json")?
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
        let mut data = json!({});
        data["artifacts"] = Value::Object(contents);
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
        let reply = self.reply_pattern.as_deref().map(|pattern| {
            let Some(text) = text else {
                return json!({"status":"pending"});
            };
            let matched = !text.trim().is_empty()
                && reply_regex(pattern).is_ok_and(|regex| regex.is_match(text.trim()));
            if !matched {
                errors.push("The final answer does not match reply_pattern.".into());
            }
            json!({"status":if matched {"verified"} else {"failed"},
                   "sha256":crate::git::digest(text.as_bytes()),"bytes":text.len()})
        });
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
        let status = if !errors.is_empty() {
            "failed"
        } else if reply.is_some() && text.is_none() {
            "pending"
        } else {
            "verified"
        };
        let mut receipt = json!({"status":status,
            "contract_sha256":crate::git::digest(&serde_json::to_vec(self).unwrap_or_default()),
            "artifact_hashes":hashes,"facts":facts,"errors":errors,
            "scope":"Only the explicitly configured artifact, assertion and arithmetic checks."});
        if let Some(reply) = reply {
            receipt["reply"] = reply;
            receipt["scope"] = json!(
                "Configured checks only. The reply pattern checks format; verify the content separately."
            );
        }
        receipt
    }
}

pub(crate) enum TaskCheck {
    Full,
    Compact,
}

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
            if content.len() <= context.max_output_bytes {
                return Ok(ToolOutput::success(content));
            }
            if matches!(self, Self::Compact) {
                // Large hash and fact tables can crowd out all repair feedback.
                // The host still verifies and records the full final receipt.
                let mut page = json!({
                    "status":receipt["status"], "errors":receipt["errors"], "truncated":true
                });
                loop {
                    let text = page.to_string();
                    if text.len() <= context.max_output_bytes {
                        return Ok(ToolOutput::success(text));
                    }
                    if page["errors"].as_array_mut().and_then(Vec::pop).is_none() {
                        break;
                    }
                }
            }
            Err(Error::new(
                "task_check_output",
                "verification receipt exceeds the tool output bound",
            ))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selected_rows_are_derived_from_pinned_bytes_for_each_verification() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), crate::CancellationToken::new()).unwrap();
        let source = "\u{feff}id,city,cost\r\nA,Oslo,1.45\r\nA,Oslo,1.45\r\nB,Lima,2.10\r\n";
        let credits = r#"[{"ok":true,"credit":"0.50"},{"ok":"true","credit":"2.00"}]"#;
        let hash = crate::git::digest(source.as_bytes());
        std::fs::write(dir.path().join("fees.csv"), source).unwrap();
        std::fs::write(dir.path().join("credits.json"), credits).unwrap();
        let spec = json!({
            "version":1, "artifacts":[
                {"id":"fees","path":"fees.csv","sha256":hash,
                 "rows":{"format":"csv","filter":{"city":"Oslo"},"unique_by":"id"},"required_pointers":["/0/cost"]},
                {"id":"credits","path":"credits.json","sha256":crate::git::digest(credits.as_bytes()),
                 "rows":{"format":"json","filter":{"ok":true}}},
                {"id":"report","path":"out.json","json":true}],
            "calculations":[{"id":"net","expression":{"op":"sub","args":[
                {"op":"sum","args":[{"ref":"/artifacts/fees/*/cost"}]},
                {"op":"sum","args":[{"ref":"/artifacts/credits/*/credit"}]}]},
                "equals":{"ref":"/artifacts/report/amount"}}]
        });
        let contract = TaskContract::from_json(&serde_json::to_vec(&spec).unwrap()).unwrap();
        let compact = contract.prompt_json(true).unwrap();
        let restored = TaskContract::from_json(compact.as_bytes()).unwrap();
        assert_eq!(
            contract.prompt_json(false).unwrap(),
            restored.prompt_json(false).unwrap()
        );
        for (amount, expected) in [("2.40", "failed"), ("0.95", "verified")] {
            std::fs::write(
                dir.path().join("out.json"),
                format!(r#"{{"amount":{amount}}}"#),
            )
            .unwrap();
            let result = restored.verify(&context);
            assert_eq!(result["status"], expected);
            let inputs = &result["artifact_hashes"];
            assert_eq!(inputs["fees"]["sha256"], hash);
            assert_eq!(
                inputs["fees"]["selection"],
                json!({"total":3,"matched":2,"used":1})
            );
            assert_eq!(
                inputs["credits"]["selection"],
                json!({"total":2,"matched":1,"used":1})
            );
            if expected == "verified" {
                assert_eq!(result["facts"]["net"][0]["value"], "19/20");
            }
        }
        // Even an excluded row is part of the pinned source.
        std::fs::write(dir.path().join("fees.csv"), source.replace("Lima", "Rome")).unwrap();
        let result = restored.verify(&context);
        assert_eq!(result["status"], "failed");
        assert!(
            result["errors"][0]
                .as_str()
                .unwrap()
                .contains("artifact_changed")
        );
    }

    #[test]
    fn row_selection_never_ignores_conflicts_or_invalid_input() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), crate::CancellationToken::new()).unwrap();
        for (kind, data, code) in [
            (
                "json",
                r#"[{"id":1,"n":3},{"id":1,"n":4}]"#,
                "calculate_conflict",
            ),
            ("json", r#"[{"id":1,"id":2}]"#, "artifact_json"),
            (
                "json",
                r#"[{"id":1,"n":0.01000000000000000001}]"#,
                "artifact_json",
            ),
            ("json", r#"[null]"#, "calculate_filter"),
            ("json", r#"[]"#, "calculate_filter"),
            ("csv", "id,n,n\nA,3,4\n", "calculate_csv"),
            ("csv", "id,n\nK,3\nK,4\n", "calculate_conflict"),
        ] {
            std::fs::write(dir.path().join("input"), data).unwrap();
            let contract: TaskContract = serde_json::from_value(json!({
                "version":1,"artifacts":[{"id":"input","path":"input","sha256":crate::git::digest(data.as_bytes()),
                    "rows":{"format":kind,"unique_by":"id"}}]
            })).unwrap();
            let result = contract.verify(&context);
            assert_eq!(result["status"], "failed");
            assert!(
                result["errors"][0].as_str().unwrap().contains(code),
                "{result}"
            );
        }
    }

    #[test]
    fn row_views_require_pinned_inputs_and_share_a_byte_budget() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), crate::CancellationToken::new()).unwrap();
        let source = format!("[{{}}]{}", " ".repeat(524_288));
        std::fs::write(dir.path().join("data"), &source).unwrap();
        let artifact = json!({"id":"source","path":"data","sha256":crate::git::digest(source.as_bytes()),
                            "rows":{"format":"json"}});
        let spec = |n: usize| {
            json!({"version":1, "artifacts":(0..n).map(|i| {
            let mut a = artifact.clone();
            a["id"] = json!(format!("input{i}"));
            a
        }).collect::<Vec<_>>()})
        };
        let parse = |v: Value| TaskContract::from_json(&serde_json::to_vec(&v).unwrap());
        assert_eq!(
            parse(spec(1)).unwrap().verify(&context)["status"],
            "verified"
        );
        let over = parse(spec(2)).unwrap().verify(&context);
        assert_eq!(over["status"], "failed");
        assert!(over["errors"][0].as_str().unwrap().contains("combined"));
        assert!(parse(spec(5)).is_err());
        for (key, field) in [
            ("sha256", Value::Null),
            ("json", json!(true)),
            ("rows", json!({"format":"tsv"})),
            ("rows", json!({"format":"csv","filter":{"city":[]}})),
            ("rows", json!({"format":"json","unique_by":""})),
        ] {
            let mut bad = spec(1);
            bad["artifacts"][0][key] = field;
            assert_eq!(parse(bad).unwrap_err().code, "task_contract");
        }
        let mut unpinned = parse(spec(1)).unwrap();
        unpinned.artifacts[0].sha256 = None;
        assert_eq!(unpinned.verify(&context)["status"], "failed");
    }

    #[test]
    fn pinned_calculation_operands_must_survive_json_decoding() {
        let file = |operand: &str| {
            format!(
                r#"{{"version":1,"artifacts":[{{"id":"a","path":"a.json","json":true}}],
                "calculations":[{{"id":"cost","expression":{operand},"equals":5.25}}]}}"#
            )
        };
        for operand in [
            r#"{"ref":"/artifacts/a","r\u0065f":"/artifacts/b"}"#,
            "5.25000000000000001",
        ] {
            assert_eq!(
                TaskContract::from_json(file(operand).as_bytes())
                    .unwrap_err()
                    .code,
                "task_contract"
            );
        }
        assert!(TaskContract::from_json(file("5.250").as_bytes()).is_ok());
        assert!(TaskContract::from_json(&vec![b' '; 65_537]).is_err());
    }

    #[test]
    fn reply_checks_cover_the_whole_submission_and_pin_the_original_bytes() {
        let dir = tempfile::tempdir().unwrap();
        let context =
            ToolContext::new(dir.path(), tokio_util::sync::CancellationToken::new()).unwrap();
        let mut contract: TaskContract = serde_json::from_value(json!({
            "version":1, "reply_pattern":"[A-Z]{2}-[0-9]{3}|NONE"
        }))
        .unwrap();
        contract.validate().unwrap();
        let pending = contract.verify(&context);
        assert_eq!(pending["status"], "pending");
        assert_eq!(pending["reply"], json!({"status":"pending"}));
        for text in ["  AB-345\n", "NONE"] {
            let r = contract.verify_reply(&context, text);
            assert_eq!(r["status"], "verified");
            assert_eq!(r["reply"]["sha256"], crate::git::digest(text.as_bytes()));
            assert_eq!(r["reply"]["bytes"], text.len());
            assert_eq!(r["contract_sha256"], pending["contract_sha256"]);
        }
        for text in [
            "",
            " \n",
            "AB-345!",
            "code: NONE",
            "AB-345\nNONE",
            "AB-34",
            "NONE.",
        ] {
            let r = contract.verify_reply(&context, text);
            assert_eq!(r["status"], "failed");
            assert_eq!(r["reply"]["status"], "failed");
        }
        for pattern in ["", "a)|(?:b", "[", "x{10000000}", &"x".repeat(513)] {
            contract.reply_pattern = Some(pattern.to_string());
            assert_eq!(contract.validate().unwrap_err().code, "task_contract");
        }
        contract.reply_pattern = None;
        assert!(contract.validate().is_err());
    }

    #[test]
    fn a_correct_format_never_accepts_an_invalid_artifact() {
        let dir = tempfile::tempdir().unwrap();
        let context =
            ToolContext::new(dir.path(), tokio_util::sync::CancellationToken::new()).unwrap();
        let contract: TaskContract = serde_json::from_value(json!({
            "version":1, "reply_pattern":"[0-9]+",
            "artifacts":[{"id":"file","path":"data.json","json":true}]
        }))
        .unwrap();
        contract.validate().unwrap();
        assert_eq!(contract.verify(&context)["status"], "failed");
        assert_eq!(contract.verify_reply(&context, "123")["status"], "failed");
        std::fs::write(dir.path().join("data.json"), "{}").unwrap();
        assert_eq!(contract.verify(&context)["status"], "pending");
        assert_eq!(contract.verify_reply(&context, "123")["status"], "verified");
        assert_eq!(
            contract.verify_reply(&context, "123 words")["status"],
            "failed"
        );
    }

    #[test]
    fn compact_contract_round_trips_defaults_and_preserves_nested_data() {
        for source in [
            json!({"version":1,"artifacts":[{"id":"report","path":"out.md"}]}),
            json!({"version":1,"reply_pattern":"[a-z]+"}),
            json!({
                "version":1, "max_repairs":0, "require_children_success":true,
                "artifacts":[
                    {"id":"input","path":"x.json","sha256":"a".repeat(64),"json":true,
                     "required_pointers":["/ok"]},
                    {"id":"report","path":"out.md","contains":["x"],"max_words":2,
                     "min_bytes":0,"max_bytes":80}
                ],
                "assertions":[{"op":"eq","left":{"ref":"artifacts.input"},
                    "right":{"json":false,"ok":false,"contains":[],"max_words":null}}],
                "calculations":[{"id":"net","expression":{"op":"sum","args":[4,5]},"equals":9}]
            }),
        ] {
            let contract: TaskContract = serde_json::from_value(source).unwrap();
            contract.validate().unwrap();
            let full = serde_json::to_string(&contract).unwrap();
            let compact = contract.prompt_json(true).unwrap();
            assert!(compact.len() < full.len());
            let recovered: TaskContract = serde_json::from_str(&compact).unwrap();
            assert_eq!(serde_json::to_string(&recovered).unwrap(), full);
            assert_eq!(contract.prompt_json(false).unwrap(), full);
        }
    }

    #[tokio::test]
    async fn compact_task_check_keeps_status_and_complete_errors_when_receipt_exceeds_page() {
        let dir = tempfile::tempdir().unwrap();
        let mut context =
            ToolContext::new(dir.path(), tokio_util::sync::CancellationToken::new()).unwrap();
        let contract: TaskContract = serde_json::from_value(json!({
            "version":1,
            "artifacts":(0..12).map(|i| json!({
                "id":format!("item{i}"), "path":format!("item{i}.txt")
            })).collect::<Vec<_>>()
        }))
        .unwrap();
        contract.validate().unwrap();
        context.contract = Some(std::sync::Arc::new(contract));
        context.max_output_bytes = 192;
        for expected in ["failed", "verified"] {
            if expected == "verified" {
                for i in 0..12 {
                    std::fs::write(dir.path().join(format!("item{i}.txt")), "ok").unwrap();
                }
            }
            let full = context.contract.as_ref().unwrap().verify(&context);
            assert_eq!(full["status"], expected);
            let result = TaskCheck::Compact
                .execute("check", json!({}), &context)
                .await
                .unwrap();
            assert!(result.content.len() <= context.max_output_bytes);
            let page: Value = serde_json::from_str(&result.content).unwrap();
            assert_eq!(page["status"], expected);
            assert_eq!(page["truncated"], true);
            if expected == "failed" {
                assert_eq!(page["errors"][0], full["errors"][0]);
                assert!(!page["errors"].as_array().unwrap().is_empty());
            } else {
                assert_eq!(page["errors"], json!([]));
                assert_eq!(full["artifact_hashes"].as_object().unwrap().len(), 12);
            }
            assert_eq!(
                TaskCheck::Full
                    .execute("check", json!({}), &context)
                    .await
                    .unwrap_err()
                    .code,
                "task_check_output"
            );
        }
    }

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
