use crate::{
    EffectRecord, EffectState, ManagedRun,
    managed::{EffectResult, Finished, make_engine, now_ms},
};
use mue_control::{AgentStatus, FlowScope, FlowStatus, FlowWait, MAX_LEVEL, Program, ROOT, Step};
use mue_core::{Error, Result, ToolCall, ToolDefinition, ToolOutput};
use serde_json::{Value, json};
use std::collections::BTreeSet;

pub fn flow_schema() -> Value {
    json!({
        "type":"object", "required":["version","id","on","steps"], "additionalProperties":false,
        "properties":{
            "version":{"type":"integer","enum":[1]},
            "id":{"type":"string"},
            "on":{"type":"object","description":"Event: {type:event,kind,source?}; state: {type:state,condition}; timer: {type:after,milliseconds}"},
            "steps":{"type":"array","items":{"type":"object","description":"op: set, parse_json, assert, if, repeat, tool, invoke, spawn, join, wake, wait, delay, emit, return. References: {ref:vars.name.field}. Conditions: {op:eq,left,right}, ne, gt, ge, lt, le, contains, exists, all, any, not."}},
            "max_activations":{"type":"integer","minimum":1,"maximum":1024},
            "required":{"type":"boolean"},
            "report":{"type":"boolean"}
        }
    })
}

pub fn flow_definitions() -> Vec<ToolDefinition> {
    [
        ("flow_validate", "Validate a native Flow v1 program. No Python/JS runtime is needed.", json!({"program":flow_schema()}), vec!["program"]),
        ("flow_install", "Install an immutable event-driven program under your current scope. Triggers and waits do not call a model. Native tool steps: {op:tool,name,arguments,save}; agent steps: {op:invoke,prompt,read_only:true,save}; assert uses a condition, return uses value.", json!({"program":flow_schema()}), vec!["program"]),
        ("flow_status", "Inspect your owned workflows and the conditions/effects they are waiting for.", json!({}), vec![]),
        ("flow_cancel", "Cancel an optional owned workflow and its pending native effects. Required workflows must finish.", json!({"id":{"type":"string"}}), vec!["id"]),
    ].into_iter().map(|(name, description, properties, required)| ToolDefinition {
        name:name.into(), description:description.into(), idempotent:true, writes:false,
        input_schema:json!({"type":"object","properties":properties,"required":required,"additionalProperties":false}),
    }).collect()
}

pub(crate) fn is_flow_tool(name: &str) -> bool {
    matches!(
        name,
        "flow_validate" | "flow_install" | "flow_status" | "flow_cancel"
    )
}

impl ManagedRun {
    pub fn install_flow(&mut self, creator: &str, program: Program) -> Result<String> {
        let agent = self
            .state
            .agents
            .get(creator)
            .ok_or_else(|| Error::new("agent_missing", "unknown flow creator"))?;
        let scope = FlowScope {
            creator: creator.into(),
            level_floor: agent.level.max(self.state.tasks[&agent.task].level_floor),
            tools: agent.tools.clone(),
            read_only: agent.read_only,
        };
        let id = self
            .metadata
            .flows
            .install(program, scope, &self.state, now_ms())?;
        self.state
            .emit("flow.installed", creator, json!({"flow_id":id}))?;
        Ok(id)
    }

    pub(crate) async fn flow_control(
        &mut self,
        owner: &str,
        call: &ToolCall,
    ) -> Result<ToolOutput> {
        let input: Value = serde_json::from_str(&call.arguments)
            .map_err(|_| Error::new("flow_arguments", "invalid flow arguments"))?;
        let value = match call.name.as_str() {
            "flow_validate" | "flow_install" => {
                let program: Program = serde_json::from_value(input["program"].clone())
                    .map_err(|error| Error::new("flow_program", error.to_string()))?;
                let count = program.compile()?.len();
                if call.name == "flow_install" {
                    // The latest completed reporter supplies the delivery text.
                    // Keep a model-added program from taking over a required report.
                    let programs = &self.metadata.flows.programs;
                    if program.report
                        && !programs.contains_key(&program.id)
                        && programs
                            .values()
                            .any(|p| p.program.required && p.program.report)
                    {
                        return Err(Error::new(
                            "flow_report",
                            "a required workflow already supplies the final report",
                        ));
                    }
                    json!({"flow_id":self.install_flow(owner, program)?,"instructions":count})
                } else {
                    json!({"valid":true,"instructions":count})
                }
            }
            "flow_status" => json!({
                "programs":self.metadata.flows.programs.values().filter(|p| self.state.owns(owner,&p.scope.creator)).collect::<Vec<_>>(),
                "instances":self.metadata.flows.instances.values().filter(|i| self.state.owns(owner,&self.metadata.flows.programs[&i.program].scope.creator)).collect::<Vec<_>>()
            }),
            "flow_cancel" => {
                let id = crate::agent_tools::argument_text(&input, "id")?;
                let installed = self
                    .metadata
                    .flows
                    .programs
                    .get_mut(&id)
                    .ok_or_else(|| Error::new("flow_missing", "unknown program"))?;
                if !self.state.owns(owner, &installed.scope.creator) {
                    return Err(Error::new(
                        "capability_denied",
                        "workflow is outside the caller's subtree",
                    ));
                }
                if installed.program.required {
                    return Err(Error::new(
                        "flow_required",
                        "agents can only cancel optional workflows",
                    ));
                }
                installed.disabled = true;
                let instances: Vec<_> = self
                    .metadata
                    .flows
                    .instances
                    .values()
                    .filter(|i| i.program == id)
                    .map(|i| i.id.clone())
                    .collect();
                for instance in instances {
                    let record = self
                        .metadata
                        .flows
                        .instances
                        .get_mut(&instance)
                        .expect("known instance");
                    if !record.status.terminal() {
                        record.status = FlowStatus::Cancelled;
                        record.wait = None;
                    }
                    if let Some(token) = self.cancellations.get(&format!("flow:{instance}")) {
                        token.cancel();
                    }
                    let effects: Vec<_> = self
                        .pending
                        .values()
                        .filter(|e| {
                            e.owner == format!("flow:{instance}") && !self.active.contains(&e.id)
                        })
                        .cloned()
                        .collect();
                    for effect in effects {
                        self.close_effect(
                            &effect,
                            EffectState::Completed,
                            json!({"cancelled":true}),
                        );
                    }
                }
                json!({"cancelled":id})
            }
            _ => return Err(Error::new("flow_tool", "unknown flow operation")),
        };
        Ok(ToolOutput::success(value.to_string()))
    }

    pub(crate) async fn advance_flows(&mut self) -> Result<()> {
        if self.metadata.flows.programs.is_empty() {
            return Ok(());
        }
        self.metadata.flows.observe(&self.state, &[], now_ms());
        let waits: Vec<_> = self
            .metadata
            .flows
            .instances
            .values()
            .filter_map(|i| match &i.wait {
                Some(FlowWait::Agents {
                    agents,
                    save,
                    single,
                }) if !i.status.terminal() => {
                    Some((i.id.clone(), agents.clone(), save.clone(), *single))
                }
                _ => None,
            })
            .collect();
        for (id, agents, save, single) in waits {
            if !agents.iter().all(|a| {
                self.state
                    .agents
                    .get(a)
                    .is_some_and(|a| a.status.terminal())
            }) {
                continue;
            }
            if single && self.state.agents[&agents[0]].status != AgentStatus::Completed {
                self.metadata
                    .flows
                    .fail(&id, "invoked agent did not complete successfully");
            } else {
                let value = if single {
                    self.state.agents[&agents[0]]
                        .result
                        .clone()
                        .unwrap_or(Value::Null)
                } else {
                    json!(agents.iter().map(|a| json!({"agent_id":a,"status":self.state.agents[a].status,"result":self.state.agents[a].result})).collect::<Vec<_>>())
                };
                if let Err(error) = self.metadata.flows.accept(&id, &save, value) {
                    self.metadata.flows.fail(&id, &error.to_string());
                }
            }
        }
        let commands = self.metadata.flows.advance(&self.state, now_ms());
        for command in commands {
            let id = command.instance.clone();
            if let Err(error) = self.apply_flow_command(command).await {
                self.metadata.flows.fail(&id, &error.to_string());
                self.state
                    .emit("flow.failed", ROOT, json!({"instance_id":id,"error":error}))?;
            }
        }
        let failed_milestones: Vec<_> = self
            .metadata
            .flows
            .instances
            .values()
            .filter(|i| {
                matches!(i.status, FlowStatus::Failed | FlowStatus::Cancelled)
                    && i.event["kind"] == "milestone.ready"
            })
            .filter_map(|i| {
                i.event["payload"]["id"]
                    .as_str()
                    .map(|id| (id.to_owned(), i.error.clone()))
            })
            .collect();
        for (id, error) in failed_milestones {
            if self
                .metadata
                .milestones
                .get(&id)
                .is_some_and(|m| !m.resolved)
            {
                self.release_milestone(
                    &id,
                    ToolOutput::failure(
                        error.unwrap_or_else(|| "Milestone review was cancelled.".into()),
                    ),
                )
                .await?;
            }
        }
        self.metadata.flows.validate(&self.state.limits)?;
        self.persist().await
    }

    async fn apply_flow_command(&mut self, command: mue_control::FlowCommand) -> Result<()> {
        let id = &command.instance;
        let scope = &command.scope;
        let creator = self
            .state
            .agents
            .get(&scope.creator)
            .ok_or_else(|| Error::new("agent_missing", "workflow creator is missing"))?;
        if matches!(creator.status, AgentStatus::Cancelled | AgentStatus::Failed) {
            return Err(Error::new(
                "flow_origin",
                "workflow creator was cancelled or failed",
            ));
        }
        match command.step {
            Step::Tool {
                name,
                arguments,
                save,
            } => {
                if !scope.tools.contains(&name) || !creator.tools.contains(&name) {
                    return Err(Error::new(
                        "capability_denied",
                        "workflow tool is outside its frozen/current scope",
                    ));
                }
                let definition = self
                    .tools
                    .definitions()
                    .into_iter()
                    .find(|d| d.name == name)
                    .ok_or_else(|| Error::new("tool_missing", "workflow tool is not installed"))?;
                if (scope.read_only || creator.read_only) && definition.writes {
                    return Err(Error::new(
                        "capability_denied",
                        "read-only workflow cannot write",
                    ));
                }
                let effect_id = self.state.next_effect()?;
                self.bump_mutation(&name);
                let effect = EffectRecord {
                    id: effect_id.clone(),
                    owner: format!("flow:{id}"),
                    generation: 1,
                    state: EffectState::Pending,
                    idempotent: definition.idempotent,
                    started: false,
                    request: json!({"type":"flow_tool","instance":id,"creator":scope.creator,"name":name,"arguments":arguments,"save":save}),
                    result: None,
                };
                self.metadata
                    .flows
                    .instances
                    .get_mut(id)
                    .expect("known instance")
                    .wait = Some(FlowWait::Effect {
                    id: effect_id.clone(),
                    save,
                });
                self.pending.insert(effect_id, effect.clone());
                self.dirty_effects.push(effect);
            }
            Step::Invoke {
                prompt,
                read_only,
                save,
            }
            | Step::Spawn {
                prompt,
                read_only,
                save,
            } => {
                let single = matches!(
                    &self.metadata.flows.programs[&self.metadata.flows.instances[id].program].code
                        [self.metadata.flows.instances[id].pc],
                    mue_control::Instruction::Step {
                        step: Step::Invoke { .. }
                    }
                );
                if scope.level_floor >= MAX_LEVEL || (scope.read_only && !read_only) {
                    return Err(Error::new(
                        "delegation_depth",
                        "workflow scope cannot create this agent",
                    ));
                }
                let prompt = prompt
                    .as_str()
                    .map(str::to_owned)
                    .unwrap_or_else(|| prompt.to_string());
                let allowed: BTreeSet<_> = self
                    .tools
                    .definitions()
                    .into_iter()
                    .filter(|d| !read_only || !d.writes)
                    .map(|d| d.name)
                    .collect();
                let tools = scope
                    .tools
                    .intersection(&creator.tools)
                    .filter(|t| allowed.contains(*t))
                    .cloned()
                    .collect();
                let key = format!("flow-{id}-{}", self.metadata.flows.instances[id].pc);
                let before = self.state.clone();
                let child = self.state.spawn(
                    &scope.creator,
                    &key,
                    prompt.clone(),
                    Some(tools),
                    read_only,
                )?;
                let workspace = match self
                    .child_workspace(&scope.creator, &child, read_only)
                    .await
                {
                    Ok(path) => path,
                    Err(error) => {
                        self.state = before;
                        return Err(error);
                    }
                };
                let task = self.state.agents[&child].task.clone();
                self.state
                    .tasks
                    .get_mut(&task)
                    .expect("owned task")
                    .level_floor = self.state.tasks[&task]
                    .level_floor
                    .max(scope.level_floor + 1);
                let mut engine = make_engine(&self.metadata, &self.state, &child, &self.tools)?;
                engine.submit(&prompt)?;
                // The workflow consumes this report; it does not wake a model parent.
                self.state
                    .agents
                    .get_mut(&child)
                    .expect("owned child")
                    .reported = true;
                self.metadata.workspaces.insert(child.clone(), workspace);
                self.cancellations
                    .insert(child.clone(), self.context.cancel.child_token());
                self.engines.insert(child.clone(), engine);
                if single
                    && scope.creator == ROOT
                    && self.metadata.flows.programs[&self.metadata.flows.instances[id].program]
                        .program
                        .report
                {
                    self.metadata.finalizers.insert(child.clone());
                    self.metadata.closing.insert(child.clone());
                }
                if single {
                    self.metadata
                        .flows
                        .instances
                        .get_mut(id)
                        .expect("known instance")
                        .wait = Some(FlowWait::Agents {
                        agents: vec![child],
                        save,
                        single: true,
                    });
                } else {
                    self.metadata
                        .flows
                        .accept(id, &save, json!({"agent_id":child}))?;
                }
            }
            Step::Join { agents, save } => {
                let agents: Vec<String> = serde_json::from_value(agents)
                    .map_err(|_| Error::new("flow_join", "join requires an array of agent IDs"))?;
                if agents.is_empty()
                    || agents.len() > self.state.limits.max_agents
                    || agents
                        .iter()
                        .any(|a| !self.state.is_descendant(a, &scope.creator))
                {
                    return Err(Error::new("flow_join", "join requires owned descendants"));
                }
                self.metadata
                    .flows
                    .instances
                    .get_mut(id)
                    .expect("known instance")
                    .wait = Some(FlowWait::Agents {
                    agents,
                    save,
                    single: false,
                });
            }
            Step::Wake { agent, message } => {
                let target = agent
                    .as_str()
                    .ok_or_else(|| Error::new("flow_wake", "wake requires an agent ID"))?;
                if self.state.agents.get(target).is_none_or(|a| {
                    matches!(a.status, AgentStatus::Cancelled | AgentStatus::Failed)
                }) {
                    return Err(Error::new(
                        "flow_wake",
                        "target is missing, failed or cancelled",
                    ));
                }
                self.state.send(
                    &scope.creator,
                    target,
                    message
                        .as_str()
                        .map(str::to_owned)
                        .unwrap_or_else(|| message.to_string()),
                )?;
                self.metadata.flows.accept(id, "", Value::Null)?;
            }
            Step::Emit { kind, payload } => {
                if kind == "signal.milestone_rejected" {
                    let milestone = payload["id"].as_str().ok_or_else(|| {
                        Error::new("milestone_signal", "rejection requires milestone ID")
                    })?;
                    let owner = self
                        .metadata
                        .milestones
                        .get(milestone)
                        .ok_or_else(|| Error::new("milestone_missing", "unknown milestone"))?
                        .agent
                        .clone();
                    if !self.state.owns(&scope.creator, &owner) {
                        return Err(Error::new(
                            "capability_denied",
                            "milestone is outside workflow scope",
                        ));
                    }
                    self.release_milestone(milestone, ToolOutput::failure(payload.to_string()))
                        .await?;
                }
                self.state.emit(&kind, &scope.creator, payload)?;
                self.metadata.flows.accept(id, "", Value::Null)?;
            }
            _ => {
                return Err(Error::new(
                    "flow_instruction",
                    "unexpected effect instruction",
                ));
            }
        }
        Ok(())
    }

    pub(crate) async fn dispatch_flow_effect(&mut self, mut effect: EffectRecord) -> Result<bool> {
        let request = &effect.request;
        let instance = request["instance"]
            .as_str()
            .ok_or_else(|| Error::new("flow_effect", "missing flow instance"))?;
        let record = self
            .metadata
            .flows
            .instances
            .get(instance)
            .ok_or_else(|| Error::new("flow_effect", "unknown flow instance"))?;
        if record.status.terminal() {
            self.close_effect(&effect, EffectState::Completed, json!({"cancelled":true}));
            self.persist().await?;
            return Ok(false);
        }
        let creator = request["creator"]
            .as_str()
            .ok_or_else(|| Error::new("flow_effect", "missing creator"))?;
        let mut context = self.effect_context(&effect, creator)?;
        context.cancel = self
            .cancellations
            .entry(effect.owner.clone())
            .or_insert_with(|| self.context.cancel.child_token())
            .clone();
        let name = request["name"]
            .as_str()
            .ok_or_else(|| Error::new("flow_effect", "missing tool name"))?
            .to_owned();
        let arguments = request["arguments"].to_string();
        let tools = self.tools.clone();
        self.mark_started(&mut effect);
        self.persist().await?;
        self.active.insert(effect.id.clone());
        self.running.push(Box::pin(async move {
            let result = tools.execute(&name, "step", &arguments, &context).await;
            Finished {
                effect: effect.id,
                result: EffectResult::FlowTool(result),
            }
        }));
        Ok(true)
    }

    pub(crate) async fn finish_flow_effect(
        &mut self,
        effect: &EffectRecord,
        result: Result<ToolOutput>,
    ) -> Result<()> {
        let instance = effect.request["instance"]
            .as_str()
            .ok_or_else(|| Error::new("flow_effect", "missing instance"))?;
        let save = effect.request["save"]
            .as_str()
            .ok_or_else(|| Error::new("flow_effect", "missing output binding"))?;
        if matches!(
            self.state.status,
            mue_control::RunStatus::Paused
                | mue_control::RunStatus::Pausing
                | mue_control::RunStatus::Cancelling
        ) && result.as_ref().is_err_and(|e| e.code == "cancelled")
        {
            self.close_effect(
                effect,
                EffectState::Uncertain,
                json!({"error":"interrupted"}),
            );
        } else {
            let output = result.unwrap_or_else(|e| ToolOutput::failure(e.to_string()));
            let creator = effect.request["creator"].as_str().unwrap_or("");
            let name = effect.request["name"].as_str().unwrap_or("");
            self.git_result(creator, name, &output).await?;
            let value = json!({"ok":!output.is_error,"value":serde_json::from_str::<Value>(&output.content).unwrap_or(json!(output.content))});
            if let Err(error) = self.metadata.flows.accept(instance, save, value) {
                self.metadata.flows.fail(instance, &error.to_string());
            }
            self.close_effect(effect, EffectState::Completed, json!(output));
        }
        self.persist().await
    }
}
