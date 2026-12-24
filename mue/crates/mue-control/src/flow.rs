use crate::{DomainEvent, MAX_LEVEL, MAX_TEXT, RunLimits, Supervisor, identifier};
use mue_core::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub const FLOW_VERSION: u32 = 1;
const MAX_INSTRUCTIONS: usize = 1024;
const MAX_VARIABLE_BYTES: usize = 256 * 1024;

fn one() -> u32 {
    1
}
fn yes() -> bool {
    true
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Program {
    pub version: u32,
    pub id: String,
    pub on: Trigger,
    pub steps: Vec<Step>,
    #[serde(default = "one")]
    pub max_activations: u32,
    #[serde(default = "yes")]
    pub required: bool,
    #[serde(default)]
    pub report: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
pub enum Trigger {
    Event {
        kind: String,
        #[serde(default)]
        source: Option<String>,
    },
    State {
        condition: Condition,
    },
    After {
        milliseconds: u64,
    },
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Condition {
    Eq { left: Value, right: Value },
    Ne { left: Value, right: Value },
    Gt { left: Value, right: Value },
    Ge { left: Value, right: Value },
    Lt { left: Value, right: Value },
    Le { left: Value, right: Value },
    Contains { collection: Value, item: Value },
    Exists { value: Value },
    All { conditions: Vec<Condition> },
    Any { conditions: Vec<Condition> },
    Not { condition: Box<Condition> },
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Step {
    Set {
        name: String,
        value: Value,
    },
    ParseJson {
        value: Value,
        save: String,
    },
    Assert {
        condition: Condition,
    },
    If {
        condition: Condition,
        then: Vec<Step>,
        #[serde(default)]
        otherwise: Vec<Step>,
    },
    Repeat {
        times: u32,
        steps: Vec<Step>,
    },
    Tool {
        name: String,
        #[serde(default)]
        arguments: Value,
        save: String,
    },
    Invoke {
        prompt: Value,
        #[serde(default = "yes")]
        read_only: bool,
        save: String,
    },
    Spawn {
        prompt: Value,
        #[serde(default = "yes")]
        read_only: bool,
        save: String,
    },
    Join {
        agents: Value,
        save: String,
    },
    Wake {
        agent: Value,
        message: Value,
    },
    Wait {
        condition: Condition,
        #[serde(default)]
        timeout_ms: Option<u64>,
    },
    Delay {
        milliseconds: u64,
    },
    Emit {
        kind: String,
        #[serde(default)]
        payload: Value,
    },
    Return {
        value: Value,
    },
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Instruction {
    Step {
        step: Step,
    },
    Branch {
        condition: Condition,
        otherwise: usize,
    },
    Jump {
        target: usize,
    },
}

impl Program {
    pub fn compile(&self) -> Result<Vec<Instruction>> {
        identifier(&self.id)?;
        if self.version != FLOW_VERSION
            || self.steps.is_empty()
            || !(1..=1024).contains(&self.max_activations)
            || serde_json::to_vec(self)
                .map_err(|_| Error::new("flow_encode", "invalid program"))?
                .len()
                > MAX_TEXT
        {
            return Err(Error::new(
                "flow_program",
                "unsupported version or invalid program bounds",
            ));
        }
        match &self.on {
            Trigger::After { milliseconds } if *milliseconds > 365 * 24 * 60 * 60 * 1000 => {
                return Err(Error::new("flow_timer", "timer exceeds one year"));
            }
            Trigger::Event { kind, source } => {
                identifier(kind)?;
                if let Some(source) = source {
                    identifier(source)?;
                }
            }
            Trigger::State { condition } => condition.validate(0)?,
            _ => {}
        }
        let mut code = Vec::new();
        compile_steps(&self.steps, &mut code, 0)?;
        Ok(code)
    }
}

fn compile_steps(steps: &[Step], code: &mut Vec<Instruction>, depth: usize) -> Result<()> {
    if depth > 16 {
        return Err(Error::new("flow_depth", "program nesting exceeds 16"));
    }
    for step in steps {
        match step {
            Step::If {
                condition,
                then,
                otherwise,
            } => {
                condition.validate(0)?;
                let branch = code.len();
                code.push(Instruction::Branch {
                    condition: condition.clone(),
                    otherwise: 0,
                });
                compile_steps(then, code, depth + 1)?;
                let jump = code.len();
                code.push(Instruction::Jump { target: 0 });
                let else_pc = code.len();
                compile_steps(otherwise, code, depth + 1)?;
                let end = code.len();
                code[branch] = Instruction::Branch {
                    condition: condition.clone(),
                    otherwise: else_pc,
                };
                code[jump] = Instruction::Jump { target: end };
            }
            Step::Repeat { times, steps } => {
                if *times > 32 || steps.is_empty() {
                    return Err(Error::new(
                        "flow_repeat",
                        "repeat needs a body and at most 32 iterations",
                    ));
                }
                for _ in 0..*times {
                    compile_steps(steps, code, depth + 1)?;
                }
            }
            step => {
                match step {
                    Step::Set { name, .. } => identifier(name)?,
                    Step::ParseJson { save, .. } => identifier(save)?,
                    Step::Tool { name, save, .. } => {
                        identifier(name)?;
                        identifier(save)?;
                    }
                    Step::Invoke { save, .. }
                    | Step::Spawn { save, .. }
                    | Step::Join { save, .. } => identifier(save)?,
                    Step::Wait {
                        timeout_ms: Some(ms),
                        ..
                    } if *ms == 0 || *ms > 365 * 24 * 60 * 60 * 1000 => {
                        return Err(Error::new(
                            "flow_timer",
                            "condition timeout must fit within one year",
                        ));
                    }
                    Step::Assert { condition } | Step::Wait { condition, .. } => {
                        condition.validate(0)?
                    }
                    Step::Emit { kind, .. } => {
                        identifier(kind)?;
                        if !kind.starts_with("signal.") {
                            return Err(Error::new(
                                "flow_signal",
                                "custom events must use the signal. namespace",
                            ));
                        }
                    }
                    Step::Delay { milliseconds } if *milliseconds > 365 * 24 * 60 * 60 * 1000 => {
                        return Err(Error::new("flow_timer", "delay exceeds one year"));
                    }
                    _ => {}
                }
                code.push(Instruction::Step { step: step.clone() });
            }
        }
        if code.len() > MAX_INSTRUCTIONS {
            return Err(Error::new(
                "flow_fuel",
                "compiled program exceeds 1024 instructions",
            ));
        }
    }
    Ok(())
}

impl Condition {
    fn validate(&self, depth: usize) -> Result<()> {
        if depth > 16 {
            return Err(Error::new("flow_condition", "condition nesting exceeds 16"));
        }
        match self {
            Self::All { conditions } | Self::Any { conditions } => {
                if conditions.is_empty() || conditions.len() > 64 {
                    return Err(Error::new(
                        "flow_condition",
                        "conditions must contain 1..64 entries",
                    ));
                }
                for condition in conditions {
                    condition.validate(depth + 1)?;
                }
            }
            Self::Not { condition } => condition.validate(depth + 1)?,
            _ => {}
        }
        Ok(())
    }

    pub fn evaluate(&self, context: &Value) -> Result<bool> {
        Ok(match self {
            Self::Eq { left, right } => resolve(left, context)? == resolve(right, context)?,
            Self::Ne { left, right } => resolve(left, context)? != resolve(right, context)?,
            Self::Gt { left, right }
            | Self::Ge { left, right }
            | Self::Lt { left, right }
            | Self::Le { left, right } => {
                let left = resolve(left, context)?;
                let right = resolve(right, context)?;
                let order = number_order(&left, &right)?;
                match self {
                    Self::Gt { .. } => order.is_gt(),
                    Self::Ge { .. } => !order.is_lt(),
                    Self::Lt { .. } => order.is_lt(),
                    _ => !order.is_gt(),
                }
            }
            Self::Contains { collection, item } => {
                let collection = resolve(collection, context)?;
                let item = resolve(item, context)?;
                match collection {
                    Value::Array(items) => items.contains(&item),
                    Value::String(text) => item.as_str().is_some_and(|s| text.contains(s)),
                    _ => {
                        return Err(Error::new(
                            "flow_contains",
                            "contains requires a string or array",
                        ));
                    }
                }
            }
            Self::Exists { value } => !resolve(value, context)?.is_null(),
            Self::All { conditions } => {
                let mut result = true;
                for condition in conditions {
                    result &= condition.evaluate(context)?;
                }
                result
            }
            Self::Any { conditions } => {
                let mut result = false;
                for condition in conditions {
                    result |= condition.evaluate(context)?;
                }
                result
            }
            Self::Not { condition } => !condition.evaluate(context)?,
        })
    }
}

fn number_order(left: &Value, right: &Value) -> Result<std::cmp::Ordering> {
    if let (Some(a), Some(b)) = (left.as_i64(), right.as_i64()) {
        return Ok(a.cmp(&b));
    }
    if let (Some(a), Some(b)) = (left.as_u64(), right.as_u64()) {
        return Ok(a.cmp(&b));
    }
    if left.as_i64().is_some_and(|n| n < 0) && right.as_u64().is_some() {
        return Ok(std::cmp::Ordering::Less);
    }
    if right.as_i64().is_some_and(|n| n < 0) && left.as_u64().is_some() {
        return Ok(std::cmp::Ordering::Greater);
    }
    left.as_f64()
        .zip(right.as_f64())
        .and_then(|(a, b)| a.partial_cmp(&b))
        .ok_or_else(|| Error::new("flow_compare", "numeric comparison requires finite numbers"))
}

/// A reference is exactly {"ref":"vars.name.field"}. Other objects are resolved
/// recursively, so command arguments remain structured instead of shell text.
pub fn resolve(value: &Value, context: &Value) -> Result<Value> {
    match value {
        Value::Object(object) if object.len() == 1 && object.contains_key("ref") => {
            let path = object["ref"]
                .as_str()
                .ok_or_else(|| Error::new("flow_ref", "reference path must be text"))?;
            if path.len() > 512 {
                return Err(Error::new("flow_ref", "reference path is too long"));
            }
            let mut current = context;
            for part in path.split('.') {
                current = match current {
                    Value::Array(items) => part.parse::<usize>().ok().and_then(|n| items.get(n)),
                    Value::Object(fields) => fields.get(part),
                    _ => None,
                }
                .unwrap_or(&Value::Null);
            }
            Ok(current.clone())
        }
        Value::Object(fields) => fields
            .iter()
            .map(|(k, v)| Ok((k.clone(), resolve(v, context)?)))
            .collect::<Result<serde_json::Map<_, _>>>()
            .map(Value::Object),
        Value::Array(items) => items
            .iter()
            .map(|v| resolve(v, context))
            .collect::<Result<Vec<_>>>()
            .map(Value::Array),
        other => Ok(other.clone()),
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FlowScope {
    pub creator: String,
    pub level_floor: u8,
    pub tools: BTreeSet<String>,
    pub read_only: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Installed {
    pub program: Program,
    pub code: Vec<Instruction>,
    pub scope: FlowScope,
    pub last_sequence: u64,
    pub activations: u32,
    pub due: Option<u64>,
    pub disabled: bool,
    pub last_truth: bool,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum FlowStatus {
    Ready,
    Waiting,
    Completed,
    Failed,
    Cancelled,
}

impl FlowStatus {
    pub fn terminal(self) -> bool {
        matches!(self, Self::Completed | Self::Failed | Self::Cancelled)
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum FlowWait {
    Effect {
        id: String,
        save: String,
    },
    Agents {
        agents: Vec<String>,
        save: String,
        single: bool,
    },
    Timer {
        due: u64,
    },
    Condition {
        deadline: Option<u64>,
    },
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FlowInstance {
    pub id: String,
    pub program: String,
    pub pc: usize,
    pub variables: BTreeMap<String, Value>,
    pub event: Value,
    pub status: FlowStatus,
    pub wait: Option<FlowWait>,
    pub result: Value,
    pub error: Option<String>,
    pub ordinal: u32,
}

#[derive(Clone, Debug, Serialize)]
pub struct FlowCommand {
    pub instance: String,
    pub pc: usize,
    pub scope: FlowScope,
    pub step: Step,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct FlowBook {
    pub programs: BTreeMap<String, Installed>,
    pub instances: BTreeMap<String, FlowInstance>,
    pub activations: u32,
}

impl FlowBook {
    pub fn install(
        &mut self,
        program: Program,
        scope: FlowScope,
        state: &Supervisor,
        now: u64,
    ) -> Result<String> {
        let code = program.compile()?;
        if program.report && scope.creator != crate::ROOT {
            return Err(Error::new(
                "capability_denied",
                "only root workflows can select the final report",
            ));
        }
        if let Some(existing) = self.programs.get(&program.id) {
            if existing.program == program && existing.scope.creator == scope.creator {
                return Ok(program.id);
            }
            return Err(Error::new(
                "flow_exists",
                "program ID already names another immutable version",
            ));
        }
        if self.programs.len() >= state.limits.max_flows {
            return Err(Error::new("flow_limit", "run workflow limit reached"));
        }
        for instruction in &code {
            if let Instruction::Step { step } = instruction {
                match step {
                    Step::Tool { name, .. } if !scope.tools.contains(name) => {
                        return Err(Error::new(
                            "capability_denied",
                            "workflow references an ungranted tool",
                        ));
                    }
                    Step::Invoke { read_only, .. } | Step::Spawn { read_only, .. } => {
                        if scope.level_floor >= MAX_LEVEL {
                            return Err(Error::new(
                                "delegation_depth",
                                "level-four workflows cannot create agents",
                            ));
                        }
                        if scope.read_only && !read_only {
                            return Err(Error::new(
                                "capability_denied",
                                "workflow cannot grant writes",
                            ));
                        }
                    }
                    _ => {}
                }
            }
        }
        let due = match program.on {
            Trigger::After { milliseconds } => Some(now.saturating_add(milliseconds)),
            _ => None,
        };
        let id = program.id.clone();
        self.programs.insert(
            id.clone(),
            Installed {
                program,
                code,
                scope,
                last_sequence: state.sequence,
                activations: 0,
                due,
                disabled: false,
                last_truth: false,
            },
        );
        Ok(id)
    }

    /// Called before the same transaction saves the events. Advancing the cursor
    /// and recording activations together prevents lost or duplicate triggers.
    pub fn observe(&mut self, state: &Supervisor, events: &[DomainEvent], now: u64) {
        let ids: Vec<_> = self.programs.keys().cloned().collect();
        for id in ids {
            let definition = self.programs.get_mut(&id).expect("installed flow");
            if definition.disabled || definition.activations >= definition.program.max_activations {
                continue;
            }
            let mut triggers = Vec::new();
            match &definition.program.on {
                Trigger::Event { kind, source } => {
                    for event in events
                        .iter()
                        .filter(|e| e.sequence > definition.last_sequence)
                    {
                        if &event.kind == kind && source.as_ref().is_none_or(|s| s == &event.source)
                        {
                            triggers.push(json!(event));
                        }
                    }
                }
                Trigger::State { condition } => {
                    let context = view(state, &Value::Null, &BTreeMap::new());
                    let truth = condition.evaluate(&context).unwrap_or(false);
                    if truth && !definition.last_truth {
                        triggers.push(json!({"kind":"state.satisfied"}));
                    }
                    definition.last_truth = truth;
                }
                Trigger::After { .. } => {
                    if definition.due.is_some_and(|due| due <= now) {
                        triggers.push(json!({"kind":"timer.fired","at_ms":now}));
                        definition.due = None;
                    }
                }
            }
            definition.last_sequence = state.sequence;
            for event in triggers {
                if definition.activations >= definition.program.max_activations {
                    break;
                }
                if self.activations >= state.limits.max_activations {
                    definition.disabled = true;
                    let key = format!("{}-limit", definition.program.id);
                    self.instances.insert(
                        key.clone(),
                        FlowInstance {
                            id: key,
                            program: id.clone(),
                            pc: 0,
                            variables: BTreeMap::new(),
                            event: Value::Null,
                            status: FlowStatus::Failed,
                            wait: None,
                            result: Value::Null,
                            error: Some("run activation budget exhausted".into()),
                            ordinal: self.activations,
                        },
                    );
                    break;
                }
                definition.activations += 1;
                self.activations += 1;
                let key = format!("{}-{}", definition.program.id, definition.activations);
                self.instances.insert(
                    key.clone(),
                    FlowInstance {
                        id: key,
                        program: id.clone(),
                        pc: 0,
                        variables: BTreeMap::new(),
                        event,
                        status: FlowStatus::Ready,
                        wait: None,
                        result: Value::Null,
                        error: None,
                        ordinal: self.activations,
                    },
                );
            }
        }
    }

    pub fn advance(&mut self, state: &Supervisor, now: u64) -> Vec<FlowCommand> {
        let mut commands = Vec::new();
        for instance in self.instances.values_mut() {
            if instance.status.terminal() {
                continue;
            }
            if instance.status == FlowStatus::Waiting && instance.wait.is_none() {
                continue;
            }
            let definition = &self.programs[&instance.program];
            match instance.wait.clone() {
                Some(FlowWait::Effect { .. } | FlowWait::Agents { .. }) => continue,
                Some(FlowWait::Timer { due }) if due > now => continue,
                Some(FlowWait::Timer { .. }) => {
                    instance.wait = None;
                    instance.status = FlowStatus::Ready;
                }
                Some(FlowWait::Condition { deadline }) => {
                    if deadline.is_some_and(|due| due <= now) {
                        fail(instance, "condition wait timed out");
                        continue;
                    }
                    instance.status = FlowStatus::Ready;
                }
                None => {}
            }
            for _ in 0..128 {
                let Some(instruction) = definition.code.get(instance.pc) else {
                    instance.status = FlowStatus::Completed;
                    break;
                };
                let context = view(state, &instance.event, &instance.variables);
                let result: Result<bool> = (|| {
                    match instruction {
                        Instruction::Jump { target } => instance.pc = *target,
                        Instruction::Branch {
                            condition,
                            otherwise,
                        } => {
                            instance.pc = if condition.evaluate(&context)? {
                                instance.pc + 1
                            } else {
                                *otherwise
                            };
                        }
                        Instruction::Step { step } => match step {
                            Step::Set { name, value } => {
                                put(instance, name, resolve(value, &context)?)?;
                                instance.pc += 1;
                            }
                            Step::ParseJson { value, save } => {
                                let value = resolve(value, &context)?;
                                let text = value.as_str().ok_or_else(|| {
                                    Error::new("flow_json", "parse_json requires text")
                                })?;
                                let parsed = serde_json::from_str(text).map_err(|_| {
                                    Error::new("flow_json", "agent output is not valid JSON")
                                })?;
                                put(instance, save, parsed)?;
                                instance.pc += 1;
                            }
                            Step::Assert { condition } => {
                                if !condition.evaluate(&context)? {
                                    return Err(Error::new(
                                        "flow_assert",
                                        "workflow assertion failed",
                                    ));
                                }
                                instance.pc += 1;
                            }
                            Step::Wait {
                                condition,
                                timeout_ms,
                            } => {
                                if condition.evaluate(&context)? {
                                    instance.wait = None;
                                    instance.pc += 1;
                                } else {
                                    if instance.wait.is_none() {
                                        instance.wait = Some(FlowWait::Condition {
                                            deadline: timeout_ms.map(|d| now.saturating_add(d)),
                                        });
                                    }
                                    instance.status = FlowStatus::Waiting;
                                    return Ok(false);
                                }
                            }
                            Step::Delay { milliseconds } => {
                                instance.pc += 1;
                                instance.wait = Some(FlowWait::Timer {
                                    due: now.saturating_add(*milliseconds),
                                });
                                instance.status = FlowStatus::Waiting;
                                return Ok(false);
                            }
                            Step::Return { value } => {
                                instance.result = resolve(value, &context)?;
                                instance.status = FlowStatus::Completed;
                                return Ok(false);
                            }
                            step => {
                                let resolved = resolve_step(step, &context)?;
                                commands.push(FlowCommand {
                                    instance: instance.id.clone(),
                                    pc: instance.pc,
                                    scope: definition.scope.clone(),
                                    step: resolved,
                                });
                                instance.status = FlowStatus::Waiting;
                                return Ok(false);
                            }
                        },
                    }
                    Ok(true)
                })();
                match result {
                    Ok(true) => {}
                    Ok(false) => break,
                    Err(error) => {
                        fail(instance, &error.to_string());
                        break;
                    }
                }
            }
        }
        commands
    }

    pub fn accept(&mut self, id: &str, save: &str, value: Value) -> Result<()> {
        let instance = self
            .instances
            .get_mut(id)
            .ok_or_else(|| Error::new("flow_missing", "unknown flow instance"))?;
        if instance.status.terminal() {
            return Ok(());
        }
        put(instance, save, value)?;
        instance.wait = None;
        instance.status = FlowStatus::Ready;
        instance.pc += 1;
        Ok(())
    }

    pub fn fail(&mut self, id: &str, message: &str) {
        if let Some(instance) = self.instances.get_mut(id) {
            fail(instance, message);
        }
    }

    pub fn pending_required(&self) -> bool {
        self.programs
            .values()
            .any(|p| p.program.required && p.activations == 0 && !p.disabled)
            || self
                .instances
                .values()
                .any(|i| self.programs[&i.program].program.required && !i.status.terminal())
    }

    pub fn failed_required(&self) -> bool {
        // A saved program can have been disabled before it ever fired.
        // Absence of a pending instance is insufficient evidence of success.
        self.programs
            .values()
            .any(|p| p.program.required && p.disabled)
            || self.instances.values().any(|i| {
                self.programs[&i.program].program.required
                    && matches!(i.status, FlowStatus::Failed | FlowStatus::Cancelled)
            })
    }

    pub fn ready(&self) -> bool {
        self.instances
            .values()
            .any(|i| i.status == FlowStatus::Ready)
    }

    pub fn next_timer(&self) -> Option<u64> {
        self.programs
            .values()
            .filter(|p| !p.disabled)
            .filter_map(|p| p.due)
            .chain(
                self.instances
                    .values()
                    .filter(|i| !i.status.terminal())
                    .filter_map(|i| match i.wait {
                        Some(FlowWait::Timer { due }) => Some(due),
                        Some(FlowWait::Condition { deadline }) => deadline,
                        _ => None,
                    }),
            )
            .min()
    }

    pub fn validate(&self, limits: &RunLimits) -> Result<()> {
        if self.programs.len() > limits.max_flows
            || self.activations > limits.max_activations
            || self.instances.len() > limits.max_activations as usize + limits.max_flows
            || serde_json::to_vec(self)
                .map_err(|_| Error::new("flow_encode", "invalid flow state"))?
                .len()
                > 8 * 1024 * 1024
        {
            return Err(Error::new(
                "flow_limit",
                "saved workflow state exceeds bounds",
            ));
        }
        for (id, definition) in &self.programs {
            if id != &definition.program.id
                || !(1..=MAX_LEVEL).contains(&definition.scope.level_floor)
                || serde_json::to_value(definition.program.compile()?).ok()
                    != serde_json::to_value(&definition.code).ok()
            {
                return Err(Error::new(
                    "flow_snapshot",
                    "invalid compiled program or origin",
                ));
            }
        }
        for (id, instance) in &self.instances {
            if id != &instance.id
                || self
                    .programs
                    .get(&instance.program)
                    .is_none_or(|p| instance.pc > p.code.len())
            {
                return Err(Error::new("flow_snapshot", "invalid workflow continuation"));
            }
        }
        Ok(())
    }
}

fn resolve_step(step: &Step, context: &Value) -> Result<Step> {
    Ok(match step {
        Step::Tool {
            name,
            arguments,
            save,
        } => Step::Tool {
            name: name.clone(),
            arguments: resolve(arguments, context)?,
            save: save.clone(),
        },
        Step::Invoke {
            prompt,
            read_only,
            save,
        } => Step::Invoke {
            prompt: resolve(prompt, context)?,
            read_only: *read_only,
            save: save.clone(),
        },
        Step::Spawn {
            prompt,
            read_only,
            save,
        } => Step::Spawn {
            prompt: resolve(prompt, context)?,
            read_only: *read_only,
            save: save.clone(),
        },
        Step::Join { agents, save } => Step::Join {
            agents: resolve(agents, context)?,
            save: save.clone(),
        },
        Step::Wake { agent, message } => Step::Wake {
            agent: resolve(agent, context)?,
            message: resolve(message, context)?,
        },
        Step::Emit { kind, payload } => Step::Emit {
            kind: kind.clone(),
            payload: resolve(payload, context)?,
        },
        _ => {
            return Err(Error::new(
                "flow_instruction",
                "unexpected effect instruction",
            ));
        }
    })
}

fn put(instance: &mut FlowInstance, name: &str, value: Value) -> Result<()> {
    if name.is_empty() {
        return Ok(());
    }
    let size = instance
        .variables
        .iter()
        .filter(|(key, _)| *key != name)
        .map(|(k, v)| k.len() + v.to_string().len())
        .sum::<usize>();
    if size.saturating_add(value.to_string().len()) > MAX_VARIABLE_BYTES {
        return Err(Error::new(
            "flow_variables",
            "workflow variable state exceeds 256 KiB",
        ));
    }
    instance.variables.insert(name.into(), value);
    Ok(())
}

fn fail(instance: &mut FlowInstance, error: &str) {
    instance.status = FlowStatus::Failed;
    instance.wait = None;
    instance.error = Some(error.chars().take(4096).collect());
}

fn view(state: &Supervisor, event: &Value, vars: &BTreeMap<String, Value>) -> Value {
    let agents: BTreeMap<_, _> = state
        .agents
        .iter()
        .map(|(id, a)| {
            (
                id.clone(),
                json!({
                    "status":a.status,"level":a.level,"task":a.task,"parent":a.parent
                }),
            )
        })
        .collect();
    let tasks: BTreeMap<_,_> = state.tasks.iter().map(|(id,t)| (id.clone(), json!({
        "status":t.status,"owner":t.owner,"generation":t.generation,"level_floor":t.level_floor
    }))).collect();
    json!({"run":{"id":state.id,"status":state.status,"swarm":state.swarm},
        "agents":agents,"tasks":tasks,"event":event,"vars":vars})
}
