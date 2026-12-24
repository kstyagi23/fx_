use mue_core::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub const CONTROL_VERSION: u32 = 3;
pub const MAX_LEVEL: u8 = 4;
pub const ROOT: &str = "root";
pub const MAX_TEXT: usize = 64 * 1024;
// Only the initial task can contain a long user document. Delegation,
// steering, mailboxes, events and Flow inputs keep their smaller bounds.
pub const MAX_ROOT_PROMPT_BYTES: usize = 1024 * 1024;
const ROOT_TASK: &str = "task-1";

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
    pub finalization_requests: u32,
    pub finalization_tokens: u64,
    pub child_max_requests: u32,
    pub max_children_per_agent: usize,
    pub no_progress_limit: u32,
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
            finalization_requests: 8,
            finalization_tokens: 32_768,
            child_max_requests: 12,
            max_children_per_agent: 2,
            no_progress_limit: 3,
        }
    }
}

impl RunLimits {
    pub fn for_slm() -> Self {
        Self {
            max_models: 1,
            max_agents: 4,
            max_model_requests: 32,
            max_tokens: 262_144,
            finalization_requests: 4,
            ..Self::default()
        }
    }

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
            || self.finalization_requests > 1000
            || self.child_max_requests > 100_000
            || self.max_children_per_agent > 256
            || self.no_progress_limit > 100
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
    Pausing,
    Cancelling,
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
    Verifying,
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
    #[serde(default)]
    pub user_mailbox: Vec<String>,
    pub result: Option<Value>,
    #[serde(default)]
    pub reported: bool,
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
    pub fn upgrade(&mut self) -> Result<()> {
        if matches!(self.version, 1 | 2) {
            self.version = CONTROL_VERSION;
        }
        self.validate()
    }
    pub fn new(
        id: String,
        prompt: String,
        tools: BTreeSet<String>,
        swarm: bool,
        limits: RunLimits,
    ) -> Result<Self> {
        limits.validate()?;
        identifier(&id)?;
        bounded_root_prompt(&prompt)?;
        let task = Task {
            id: ROOT_TASK.into(),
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
            user_mailbox: Vec::new(),
            result: None,
            reported: false,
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
        state.validate()?;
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
            for message in agent.mailbox.iter().chain(&agent.user_mailbox) {
                bounded_text(message)?;
            }
            if agent.tools.len() > 128
                || agent.tools.iter().any(|name| {
                    name.is_empty()
                        || name.len() > 64
                        || !name
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
                })
            {
                return Err(Error::new("run_snapshot", "invalid capability names"));
            }
            let task = self
                .tasks
                .get(&agent.task)
                .ok_or_else(|| Error::new("run_snapshot", "agent refers to a missing task"))?;
            if id != &agent.id
                || !(1..=MAX_LEVEL).contains(&agent.level)
                || !(1..=MAX_LEVEL).contains(&task.level_floor)
                || agent.mailbox.len() > self.limits.max_mailbox
                || agent.user_mailbox.len() > self.limits.max_mailbox
                || (task.owner != *id && !agent.status.terminal())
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
            if id == ROOT_TASK {
                bounded_root_prompt(&task.prompt)?;
            } else {
                bounded_text(&task.prompt)?;
            }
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

    pub fn spawn(
        &mut self,
        caller: &str,
        key: &str,
        prompt: String,
        requested_tools: Option<BTreeSet<String>>,
        read_only: bool,
    ) -> Result<String> {
        let key = format!("{caller}/{key}");
        if let Some(existing) = self.creations.get(&key) {
            return Ok(existing.clone());
        }
        bounded_text(&prompt)?;
        if self.status != RunStatus::Running || !self.swarm {
            return Err(Error::new(
                "swarm_disabled",
                "delegation is disabled for this run",
            ));
        }
        let parent = self
            .agents
            .get(caller)
            .ok_or_else(|| Error::new("agent_missing", "unknown creator"))?;
        let floor = self.tasks[&parent.task].level_floor.max(parent.level);
        if floor >= MAX_LEVEL {
            return Err(Error::new(
                "delegation_depth",
                "level four is the final agent level; perform this work locally",
            ));
        }
        if self.agents.len() >= self.limits.max_agents || self.tasks.len() >= self.limits.max_tasks
        {
            return Err(Error::new(
                "agent_limit",
                "run-wide agent/task creation budget exhausted",
            ));
        }
        let siblings: Vec<_> = self
            .agents
            .values()
            .filter(|a| a.parent.as_deref() == Some(caller) && !a.status.terminal())
            .collect();
        if self.limits.max_children_per_agent > 0
            && siblings.len() >= self.limits.max_children_per_agent
        {
            return Err(Error::new(
                "agent_slots",
                "active child limit reached; join existing work before delegating again",
            ));
        }
        let tools = requested_tools.unwrap_or_else(|| parent.tools.clone());
        if !tools.is_subset(&parent.tools) || (parent.read_only && !read_only) {
            return Err(Error::new(
                "capability_denied",
                "a child cannot enlarge its creator's capabilities",
            ));
        }
        let id = format!("agent-{}", self.agents.len());
        let task_id = format!("task-{}", self.tasks.len() + 1);
        let agent = Agent {
            id: id.clone(),
            parent: Some(caller.into()),
            level: parent.level + 1,
            task: task_id.clone(),
            status: AgentStatus::Ready,
            tools,
            read_only,
            wait: None,
            mailbox: Vec::new(),
            user_mailbox: Vec::new(),
            result: None,
            reported: false,
        };
        self.tasks.insert(
            task_id.clone(),
            Task {
                id: task_id,
                prompt,
                owner: id.clone(),
                generation: 1,
                level_floor: floor + 1,
                status: TaskStatus::Running,
                dependencies: Vec::new(),
            },
        );
        self.agents.insert(id.clone(), agent);
        self.creations.insert(key, id.clone());
        self.emit(
            "agent.created",
            caller,
            json!({"agent_id":id,"level":self.agents[&id].level}),
        )?;
        Ok(id)
    }

    pub fn wait_for(&mut self, caller: &str, call_id: String, agents: Vec<String>) -> Result<()> {
        if agents.is_empty()
            || agents.len() > self.limits.max_agents
            || agents.iter().any(|id| !self.is_descendant(id, caller))
        {
            return Err(Error::new(
                "agent_wait",
                "wait requires descendants owned by the caller",
            ));
        }
        let agent = self
            .agents
            .get_mut(caller)
            .ok_or_else(|| Error::new("agent_missing", "unknown caller"))?;
        agent.status = AgentStatus::Waiting;
        agent.wait = Some(Wait { call_id, agents });
        self.emit("agent.waiting", caller, json!({}))
    }

    pub fn send(&mut self, caller: &str, target: &str, message: String) -> Result<()> {
        bounded_text(&message)?;
        if !self.owns(caller, target) {
            return Err(Error::new(
                "capability_denied",
                "message target is outside the caller's subtree",
            ));
        }
        let agent = self
            .agents
            .get_mut(target)
            .ok_or_else(|| Error::new("agent_missing", "unknown target"))?;
        if agent.mailbox.len() >= self.limits.max_mailbox {
            return Err(Error::new("mailbox_full", "agent inbox is full"));
        }
        agent.mailbox.push(message);
        self.emit("agent.message", caller, json!({"agent_id":target}))
    }

    /// The host first quiesces source effects. Generation fencing rejects late
    /// results; a transferred task retains its delegation floor.
    pub fn handoff(&mut self, caller: &str, task_id: &str, target: &str) -> Result<String> {
        let task = self
            .tasks
            .get(task_id)
            .ok_or_else(|| Error::new("task_missing", "unknown task"))?;
        let source = task.owner.clone();
        if source == target || !self.owns(caller, &source) || !self.owns(caller, target) {
            return Err(Error::new(
                "task_owner",
                "handoff requires two owned agents",
            ));
        }
        let from = self
            .agents
            .get(&source)
            .ok_or_else(|| Error::new("agent_missing", "missing source"))?;
        let to = self
            .agents
            .get(target)
            .ok_or_else(|| Error::new("agent_missing", "missing recipient"))?;
        if matches!(from.status, AgentStatus::Running | AgentStatus::Waiting)
            || !to.status.terminal()
            || self
                .agents
                .values()
                .any(|a| self.is_descendant(&a.id, &source) && !a.status.terminal())
        {
            return Err(Error::new(
                "task_busy",
                "source must be quiescent and recipient idle",
            ));
        }
        let tools = from.tools.intersection(&to.tools).cloned().collect();
        let read_only = from.read_only || to.read_only;
        let floor = task.level_floor.max(from.level).max(to.level);
        let task = self.tasks.get_mut(task_id).expect("validated task");
        task.generation += 1;
        task.owner = target.into();
        task.level_floor = floor;
        task.status = TaskStatus::Running;
        let from = self.agents.get_mut(&source).expect("validated source");
        from.status = AgentStatus::Cancelled;
        from.wait = None;
        from.reported = true;
        let to = self.agents.get_mut(target).expect("validated target");
        to.task = task_id.into();
        to.status = AgentStatus::Ready;
        to.tools = tools;
        to.read_only = read_only;
        to.reported = false;
        to.result = None;
        self.emit(
            "task.transferred",
            caller,
            json!({"task_id":task_id,"from":source,"to":target}),
        )?;
        Ok(source)
    }

    pub fn reserve_model(&mut self, effect: &str, tokens: u64) -> Result<()> {
        self.reserve_model_for(ROOT, effect, tokens)
    }

    pub fn reserve_model_for(&mut self, actor: &str, effect: &str, tokens: u64) -> Result<()> {
        if self.reservations.contains_key(effect) {
            return Ok(());
        }
        let reserved: u64 = self
            .reservations
            .values()
            .fold(0u64, |sum, value| sum.saturating_add(*value));
        if self.reservations.len() >= self.limits.max_models {
            return Err(Error::new(
                "model_concurrency",
                "model capacity is occupied; wait for completion",
            ));
        }
        if self.model_requests >= self.limits.max_model_requests {
            return Err(Error::new(
                "request_limit",
                "run model request ceiling reached",
            ));
        }
        let requested = self
            .charged_tokens
            .saturating_add(reserved)
            .saturating_add(tokens);
        if requested > self.limits.max_tokens {
            return Err(Error::new(
                "token_limit",
                "run token ceiling cannot admit this request",
            ));
        }
        if actor != ROOT
            && (self.model_requests
                >= self
                    .limits
                    .max_model_requests
                    .saturating_sub(self.finalization_requests())
                || requested
                    > self
                        .limits
                        .max_tokens
                        .saturating_sub(self.finalization_tokens()))
        {
            return Err(Error::new(
                "finalization_reserve",
                "remaining capacity is reserved for root integration and delivery",
            ));
        }
        self.model_requests += 1;
        self.reservations.insert(effect.into(), tokens);
        Ok(())
    }

    pub fn finalization_requests(&self) -> u32 {
        self.limits
            .finalization_requests
            .min(self.limits.max_model_requests / 4)
    }

    pub fn finalization_tokens(&self) -> u64 {
        self.limits
            .finalization_tokens
            .min(self.limits.max_tokens / 4)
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
        || matches!(value, "." | "..")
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

fn bounded_root_prompt(value: &str) -> Result<()> {
    if value.trim().is_empty() || value.len() > MAX_ROOT_PROMPT_BYTES {
        return Err(Error::new(
            "text_limit",
            "root prompt is empty or exceeds 1 MiB",
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn long_documents_are_confined_to_the_original_task_on_create_and_restore() {
        let create = |size| {
            Supervisor::new(
                "run".into(),
                "x".repeat(size),
                BTreeSet::new(),
                true,
                RunLimits::default(),
            )
        };
        let mut state = create(MAX_ROOT_PROMPT_BYTES).unwrap();
        assert_eq!(
            create(MAX_ROOT_PROMPT_BYTES + 1).unwrap_err().code,
            "text_limit"
        );
        let large = "x".repeat(MAX_TEXT + 1);
        assert_eq!(
            state
                .spawn(ROOT, "long", large.clone(), None, true)
                .unwrap_err()
                .code,
            "text_limit"
        );
        let child = state.spawn(ROOT, "ok", "read".into(), None, true).unwrap();
        let task = state.agents[&child].task.clone();
        state.validate().unwrap();
        state.tasks.get_mut(&task).unwrap().prompt = large;
        assert_eq!(state.validate().unwrap_err().code, "text_limit");
    }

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

    #[test]
    fn child_admission_protects_root_closeout_and_never_resets_consumption() {
        let mut state = Supervisor::new(
            "budget".into(),
            "Finish.".into(),
            BTreeSet::new(),
            true,
            RunLimits {
                max_models: 1,
                max_model_requests: 8,
                finalization_requests: 2,
                finalization_tokens: 0,
                ..RunLimits::default()
            },
        )
        .unwrap();
        let child = state
            .spawn(ROOT, "child", "Inspect.".into(), None, true)
            .unwrap();
        for index in 0..6 {
            let effect = format!("e-{index}");
            state.reserve_model_for(&child, &effect, 1).unwrap();
            state.settle_model(&effect, Some(1));
        }
        assert_eq!(
            state
                .reserve_model_for(&child, "extra", 1)
                .unwrap_err()
                .code,
            "finalization_reserve"
        );
        state.reserve_model("root-closeout", 1).unwrap();
        state.settle_model("root-closeout", Some(1));
        state.reserve_model("root-final", 1).unwrap();
        state.settle_model("root-final", Some(1));
        assert_eq!(
            state.reserve_model("over-limit", 1).unwrap_err().code,
            "request_limit"
        );
        assert_eq!(state.model_requests, 8);
        assert_eq!(state.charged_tokens, 8);
    }
}
