use mue_core::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub const CONTROL_VERSION: u32 = 1;
pub const MAX_LEVEL: u8 = 4;
pub const ROOT: &str = "root";
pub const MAX_TEXT: usize = 64 * 1024;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct RunLimits {
    pub max_agents: usize,
    pub max_tasks: usize,
    pub max_models: usize,
    pub max_processes: usize,
    pub max_model_requests: u32,
    pub max_tokens: u64,
    pub max_flows: usize,
    pub max_activations: u32,
    pub max_events: u64,
    pub max_mailbox: usize,
}

impl Default for RunLimits {
    fn default() -> Self {
        Self {
            max_agents: 32,
            max_tasks: 128,
            max_models: 4,
            max_processes: 4,
            max_model_requests: 256,
            max_tokens: 1_000_000,
            max_flows: 64,
            max_activations: 1024,
            max_events: 65_536,
            max_mailbox: 32,
        }
    }
}

impl RunLimits {
    pub fn validate(&self) -> Result<()> {
        if !(1..=256).contains(&self.max_agents)
            || !(1..=4096).contains(&self.max_tasks)
            || !(1..=64).contains(&self.max_models)
            || !(1..=64).contains(&self.max_processes)
            || !(1..=100_000).contains(&self.max_model_requests)
            || self.max_tokens == 0
            || !(1..=1024).contains(&self.max_flows)
            || !(1..=100_000).contains(&self.max_activations)
            || !(1..=1_000_000).contains(&self.max_events)
            || !(1..=128).contains(&self.max_mailbox)
        {
            return Err(Error::new("run_limits", "invalid run resource bounds"));
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RunStatus {
    Running,
    Paused,
    Completed,
    Failed,
    Cancelled,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum AgentStatus {
    Ready,
    Running,
    Waiting,
    Completed,
    Failed,
    Cancelled,
}

impl AgentStatus {
    pub fn terminal(self) -> bool {
        matches!(self, Self::Completed | Self::Failed | Self::Cancelled)
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum TaskStatus {
    Queued,
    Running,
    Submitted,
    Accepted,
    Failed,
    Cancelled,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Wait {
    pub call_id: String,
    pub agents: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Agent {
    pub id: String,
    pub parent: Option<String>,
    pub level: u8,
    pub task: String,
    pub status: AgentStatus,
    pub tools: BTreeSet<String>,
    pub read_only: bool,
    pub wait: Option<Wait>,
    pub mailbox: Vec<String>,
    pub result: Option<Value>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Task {
    pub id: String,
    pub prompt: String,
    pub owner: String,
    pub generation: u64,
    pub level_floor: u8,
    pub status: TaskStatus,
    pub dependencies: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DomainEvent {
    pub sequence: u64,
    pub kind: String,
    pub source: String,
    pub payload: Value,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Supervisor {
    pub version: u32,
    pub id: String,
    pub status: RunStatus,
    pub swarm: bool,
    pub limits: RunLimits,
    pub agents: BTreeMap<String, Agent>,
    pub tasks: BTreeMap<String, Task>,
    pub sequence: u64,
    pub effect_counter: u64,
    pub model_requests: u32,
    pub charged_tokens: u64,
    pub reservations: BTreeMap<String, u64>,
    pub creations: BTreeMap<String, String>,
    #[serde(skip)]
    pub events: Vec<DomainEvent>,
}

impl Supervisor {
    pub fn new(
        id: String,
        prompt: String,
        tools: BTreeSet<String>,
        swarm: bool,
        limits: RunLimits,
    ) -> Result<Self> {
        limits.validate()?;
        identifier(&id)?;
        bounded_text(&prompt)?;
        let task = Task {
            id: "task-1".into(),
            prompt,
            owner: ROOT.into(),
            generation: 1,
            level_floor: 1,
            status: TaskStatus::Running,
            dependencies: Vec::new(),
        };
        let root = Agent {
            id: ROOT.into(),
            parent: None,
            level: 1,
            task: task.id.clone(),
            status: AgentStatus::Ready,
            tools,
            read_only: false,
            wait: None,
            mailbox: Vec::new(),
            result: None,
        };
        let mut state = Self {
            version: CONTROL_VERSION,
            id,
            status: RunStatus::Running,
            swarm,
            limits,
            agents: BTreeMap::from([(root.id.clone(), root)]),
            tasks: BTreeMap::from([(task.id.clone(), task)]),
            sequence: 0,
            effect_counter: 0,
            model_requests: 0,
            charged_tokens: 0,
            reservations: BTreeMap::new(),
            creations: BTreeMap::new(),
            events: Vec::new(),
        };
        state.emit("run.started", ROOT, json!({"swarm": swarm}))?;
        Ok(state)
    }

    pub fn validate(&self) -> Result<()> {
        self.limits.validate()?;
        identifier(&self.id)?;
        if self.version != CONTROL_VERSION
            || self.agents.is_empty()
            || self.agents.len() > self.limits.max_agents
            || self.tasks.len() > self.limits.max_tasks
            || self.sequence > self.limits.max_events
            || self.model_requests > self.limits.max_model_requests
            || self.reservations.len() > self.limits.max_models
        {
            return Err(Error::new(
                "run_snapshot",
                "invalid control state bounds/version",
            ));
        }
        for (id, agent) in &self.agents {
            let task = self
                .tasks
                .get(&agent.task)
                .ok_or_else(|| Error::new("run_snapshot", "agent refers to a missing task"))?;
            if id != &agent.id
                || !(1..=MAX_LEVEL).contains(&agent.level)
                || !(1..=MAX_LEVEL).contains(&task.level_floor)
                || agent.mailbox.len() > self.limits.max_mailbox
                || task.owner != *id
            {
                return Err(Error::new(
                    "run_snapshot",
                    "invalid agent identity or ownership",
                ));
            }
            match &agent.parent {
                None if id == ROOT && agent.level == 1 => {}
                Some(parent)
                    if self
                        .agents
                        .get(parent)
                        .is_some_and(|p| p.level + 1 == agent.level) => {}
                _ => return Err(Error::new("run_snapshot", "invalid delegation lineage")),
            }
            if let Some(wait) = &agent.wait {
                if agent.status != AgentStatus::Waiting || wait.agents.is_empty() {
                    return Err(Error::new("run_snapshot", "invalid wait state"));
                }
                for child in &wait.agents {
                    if !self.is_descendant(child, id) {
                        return Err(Error::new("run_snapshot", "wait escapes owned subtree"));
                    }
                }
            }
        }
        for (id, task) in &self.tasks {
            bounded_text(&task.prompt)?;
            if id != &task.id || task.generation == 0 || !self.agents.contains_key(&task.owner) {
                return Err(Error::new("run_snapshot", "invalid task identity"));
            }
        }
        Ok(())
    }

    pub fn emit(&mut self, kind: &str, source: &str, payload: Value) -> Result<()> {
        if self.sequence >= self.limits.max_events || payload.to_string().len() > MAX_TEXT {
            return Err(Error::new("event_limit", "run event budget exceeded"));
        }
        self.sequence += 1;
        self.events.push(DomainEvent {
            sequence: self.sequence,
            kind: kind.into(),
            source: source.into(),
            payload,
        });
        Ok(())
    }

    pub fn next_effect(&mut self) -> Result<String> {
        if self.effect_counter >= self.limits.max_events {
            return Err(Error::new("effect_limit", "run effect budget exceeded"));
        }
        self.effect_counter += 1;
        Ok(format!("effect-{}", self.effect_counter))
    }

    pub fn reserve_model(&mut self, effect: &str, tokens: u64) -> Result<()> {
        if self.reservations.contains_key(effect) {
            return Ok(());
        }
        let reserved: u64 = self.reservations.values().copied().sum();
        if self.model_requests >= self.limits.max_model_requests
            || self.reservations.len() >= self.limits.max_models
            || self
                .charged_tokens
                .saturating_add(reserved)
                .saturating_add(tokens)
                > self.limits.max_tokens
        {
            return Err(Error::new(
                "model_budget",
                "run model budget or concurrency exhausted",
            ));
        }
        self.model_requests += 1;
        self.reservations.insert(effect.into(), tokens);
        Ok(())
    }

    /// Unknown billing remains conservatively charged, including after a crash.
    pub fn settle_model(&mut self, effect: &str, actual: Option<u64>) {
        if let Some(reserved) = self.reservations.remove(effect) {
            self.charged_tokens = self
                .charged_tokens
                .saturating_add(actual.unwrap_or(reserved));
        }
    }

    pub fn is_descendant(&self, child: &str, ancestor: &str) -> bool {
        let mut current = self.agents.get(child);
        for _ in 0..MAX_LEVEL {
            match current.and_then(|agent| agent.parent.as_deref()) {
                Some(parent) if parent == ancestor => return true,
                Some(parent) => current = self.agents.get(parent),
                None => return false,
            }
        }
        false
    }

    pub fn owns(&self, caller: &str, target: &str) -> bool {
        caller == target || self.is_descendant(target, caller)
    }

    pub fn terminal(&self) -> bool {
        matches!(
            self.status,
            RunStatus::Completed | RunStatus::Failed | RunStatus::Cancelled
        )
    }
}

pub fn identifier(value: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 128
        || !value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'.'))
    {
        return Err(Error::new("identifier", "use a bounded ASCII identifier"));
    }
    Ok(())
}

pub fn bounded_text(value: &str) -> Result<()> {
    if value.trim().is_empty() || value.len() > MAX_TEXT {
        return Err(Error::new("text_limit", "text is empty or exceeds 64 KiB"));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn root_budget_counts_reservations_and_unknown_outcomes() {
        let mut state = Supervisor::new(
            "run".into(),
            "task".into(),
            BTreeSet::new(),
            true,
            RunLimits {
                max_tokens: 100,
                ..RunLimits::default()
            },
        )
        .unwrap();
        state.reserve_model("one", 60).unwrap();
        assert!(state.reserve_model("two", 50).is_err());
        state.settle_model("one", None);
        assert_eq!(state.charged_tokens, 60);
        assert!(state.reserve_model("two", 50).is_err());
        state.reserve_model("two", 40).unwrap();
        state.settle_model("two", Some(10));
        assert_eq!(state.charged_tokens, 70);
    }

    #[test]
    fn restored_state_rejects_foreign_versions_and_lineage() {
        let mut state = Supervisor::new(
            "run".into(),
            "task".into(),
            BTreeSet::new(),
            false,
            RunLimits::default(),
        )
        .unwrap();
        state.validate().unwrap();
        state.agents.get_mut(ROOT).unwrap().level = 0;
        assert!(state.validate().is_err());
    }
}
