use crate::{
    EffectRecord, ManagedRun, ToolContext,
    git::{GitBinding, digest},
};
use mue_control::{AgentStatus, ROOT, TaskStatus};
use mue_core::{Action, Error, Result, ToolCall, ToolOutput};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::sync::Arc;

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Milestone {
    pub id: String,
    pub agent: String,
    pub snapshot: Value,
    pub resolved: bool,
}

impl ManagedRun {
    pub fn git_binding(&self) -> Option<&GitBinding> {
        self.metadata.git_binding.as_ref()
    }

    pub(crate) fn bump_mutation(&mut self, name: &str) {
        if !matches!(
            name,
            "git_verify" | "git_publish" | "git_snapshot" | "git_run_status"
        ) && self.tool_writes(name)
        {
            self.metadata.mutation_revision = self.metadata.mutation_revision.saturating_add(1);
        }
    }

    pub(crate) fn tool_writes(&self, name: &str) -> bool {
        self.tools
            .definitions()
            .iter()
            .find(|d| d.name == name)
            .is_some_and(|d| d.writes)
    }

    pub(crate) fn write_slot_busy(&self, name: &str) -> bool {
        self.tool_writes(name)
            && self
                .active
                .iter()
                .filter_map(|id| self.pending.get(id))
                .any(|effect| self.tool_writes(effect_name(effect)))
    }

    pub(crate) fn effect_context(
        &self,
        effect: &EffectRecord,
        creator: &str,
    ) -> Result<ToolContext> {
        let mut context = self.context_for(creator)?;
        context.publish_ready = self.publication_ready(Some(effect));
        if let Some(instance) = effect.request["instance"].as_str() {
            let pc = self
                .metadata
                .flows
                .instances
                .get(instance)
                .map_or(0, |i| i.pc);
            context.operation_namespace = format!("{}/flow/{instance}/{pc}", self.state.id);
        }
        Ok(context)
    }

    pub(crate) fn publication_ready(&self, current: Option<&EffectRecord>) -> bool {
        if self.metadata.flows.failed_required() {
            return false;
        }
        let native_actor = current
            .filter(|e| e.request["type"] != "flow_tool")
            .map(|e| e.owner.as_str());
        let current_flow = current.and_then(|e| e.request["instance"].as_str());
        let agents_done = self.state.agents.values().all(|a| {
            if a.read_only || self.state.tasks[&a.task].owner != a.id {
                return true;
            }
            if !a.mailbox.is_empty() || !a.user_mailbox.is_empty() {
                return false;
            }
            a.status == AgentStatus::Completed
                || (Some(a.id.as_str()) == native_actor
                    && a.status == AgentStatus::Running
                    && !self.engines[&a.id].has_queued_tools())
        });
        let pending_writes = self
            .pending
            .values()
            .any(|e| current.is_none_or(|c| c.id != e.id) && self.tool_writes(effect_name(e)));
        let flows_busy = self.metadata.flows.instances.values().any(|i| {
            Some(i.id.as_str()) != current_flow
                && !i.status.terminal()
                && self.metadata.flows.programs[&i.program].program.required
        });
        let latent_writers = self.metadata.flows.programs.values().any(|p| {
            p.program.required
                && !p.disabled
                && p.activations == 0
                && p.code.iter().any(|instruction| match instruction {
                    mue_control::Instruction::Step {
                        step:
                            mue_control::Step::Spawn {
                                read_only: false, ..
                            }
                            | mue_control::Step::Invoke {
                                read_only: false, ..
                            },
                    } => true,
                    mue_control::Instruction::Step {
                        step: mue_control::Step::Tool { name, .. },
                    } => {
                        self.tool_writes(name)
                            && !matches!(name.as_str(), "git_verify" | "git_publish")
                    }
                    _ => false,
                })
        });
        agents_done && !pending_writes && !flows_busy && !latent_writers
    }

    pub(crate) fn populate_scope(&self, agent: &str, context: &mut ToolContext) {
        context.actor = agent.into();
        context.run_id = Some(self.state.id.clone());
        context.owned_workspaces = Arc::new(
            self.metadata
                .workspaces
                .iter()
                .filter(|(id, _)| self.state.owns(agent, id))
                .map(|(_, p)| p.clone())
                .collect(),
        );
        context.mutation_revision = self.metadata.mutation_revision;
        let work: Vec<_> = self
            .state
            .tasks
            .values()
            .filter(|t| !self.state.agents[&t.owner].read_only)
            .map(|t| (&t.id, &t.owner, t.generation, &t.prompt))
            .collect();
        context.workset = digest(&serde_json::to_vec(&work).unwrap_or_default());
        context.operation_namespace = format!(
            "{}/{}/{}/{}",
            self.state.id,
            agent,
            self.state.tasks[&self.state.agents[agent].task].generation,
            self.engines[agent].messages().len()
        );
    }

    pub(crate) async fn begin_milestone(
        &mut self,
        effect: &EffectRecord,
        call: &ToolCall,
        input: &Value,
    ) -> Result<()> {
        if self.git.is_none() {
            return Err(Error::new(
                "milestone_git",
                "milestones require a Git policy",
            ));
        }
        let owner = &effect.owner;
        let summary = crate::agent_tools::argument_text(input, "summary")?;
        if summary.len() > 4096 || summary.trim().is_empty() {
            return Err(Error::new(
                "milestone_summary",
                "milestone summary must contain 1..4096 bytes",
            ));
        }
        if !self.metadata.flows.programs.values().any(|p| !p.disabled
            && p.activations < p.program.max_activations && self.state.owns(&p.scope.creator,owner)
            && matches!(&p.program.on, mue_control::Trigger::Event { kind, source } if kind == "milestone.ready"
                && source.as_ref().is_none_or(|source| source == owner)))
        { return Err(Error::new("milestone_handler", "install a milestone.ready workflow before parking a worker")); }
        let context = self.effect_context(effect, owner)?;
        let output = self
            .tools
            .execute("git_snapshot", &call.id, "{}", &context)
            .await?;
        if output.is_error {
            return Err(Error::new("milestone_snapshot", output.content));
        }
        let snapshot: Value = serde_json::from_str(&output.content)
            .map_err(|_| Error::new("milestone_snapshot", "invalid snapshot result"))?;
        let id = format!("milestone-{}", effect.id);
        self.metadata.milestones.insert(
            id.clone(),
            Milestone {
                id: id.clone(),
                agent: owner.clone(),
                snapshot: snapshot.clone(),
                resolved: false,
            },
        );
        self.state
            .agents
            .get_mut(owner)
            .expect("owned agent")
            .status = AgentStatus::Waiting;
        self.state.emit(
            "milestone.ready",
            owner,
            json!({
                "id":id,"agent_id":owner,"summary":summary,"workspace":snapshot["workspace"],
                "parent":snapshot["parent"],"tree":snapshot["tree"],"diff":snapshot["diff"],
                "diff_truncated":snapshot["diff_truncated"]
            }),
        )?;
        Ok(())
    }

    pub(crate) async fn git_result(
        &mut self,
        creator: &str,
        name: &str,
        output: &ToolOutput,
    ) -> Result<()> {
        if output.is_error || self.git.is_none() {
            return Ok(());
        }
        let Ok(value) = serde_json::from_str::<Value>(&output.content) else {
            return Ok(());
        };
        if name == "git_checkpoint" {
            if let Some(id) = value["milestone"].as_str() {
                let milestone =
                    self.metadata.milestones.get(id).ok_or_else(|| {
                        Error::new("milestone_missing", "unknown commit milestone")
                    })?;
                if !self.state.owns(creator, &milestone.agent)
                    || value["tree"] != milestone.snapshot["tree"]
                    || value["workspace"] != milestone.snapshot["workspace"]
                {
                    return Err(Error::new(
                        "milestone_scope",
                        "commit does not match the owned frozen milestone",
                    ));
                }
                self.release_milestone(id, ToolOutput::success(value.to_string()))
                    .await?;
            }
            self.state.emit("checkpoint.committed", creator, value)?;
        } else if name == "git_verify" {
            if value["evidence"]["passed"] == true {
                for task in self.state.tasks.values_mut() {
                    if task.status == TaskStatus::Submitted {
                        task.status = TaskStatus::Accepted;
                    }
                }
                self.state.emit("candidate.verified", creator, value)?;
            } else {
                self.state.emit("candidate.rejected", creator, value)?;
            }
        } else if name == "git_publish" {
            self.metadata.publication = Some(value.clone());
            self.state.emit("candidate.published", creator, value)?;
        }
        Ok(())
    }

    pub(crate) async fn release_milestone(&mut self, id: &str, output: ToolOutput) -> Result<()> {
        let milestone = self
            .metadata
            .milestones
            .get(id)
            .ok_or_else(|| Error::new("milestone_missing", "unknown milestone"))?
            .clone();
        if milestone.resolved {
            return Ok(());
        }
        if self.state.agents[&milestone.agent].status.terminal() {
            self.metadata
                .milestones
                .get_mut(id)
                .expect("known milestone")
                .resolved = true;
            return Ok(());
        }
        let effect = self
            .pending
            .values()
            .find(|e| e.owner == milestone.agent)
            .cloned()
            .ok_or_else(|| {
                Error::new("milestone_pending", "milestone has no pending worker call")
            })?;
        let Action::Tool { call } = serde_json::from_value(effect.request.clone())
            .map_err(|_| Error::new("milestone_pending", "invalid worker action"))?
        else {
            return Err(Error::new(
                "milestone_pending",
                "worker is not waiting for a tool",
            ));
        };
        if call.name != "milestone" {
            return Err(Error::new(
                "milestone_pending",
                "worker waits for another effect",
            ));
        }
        self.metadata
            .milestones
            .get_mut(id)
            .expect("known milestone")
            .resolved = true;
        // Complete the parked call directly; its effect and the Git result are
        // committed together by the caller's next persist.
        self.engines
            .get_mut(&milestone.agent)
            .expect("owned engine")
            .accept_tool(&call.id, output.clone())?;
        self.state
            .agents
            .get_mut(&milestone.agent)
            .expect("owned agent")
            .status = AgentStatus::Ready;
        self.close_effect(&effect, crate::EffectState::Completed, json!(output));
        self.state.emit(
            "milestone.resolved",
            &milestone.agent,
            json!({"milestone_id":id}),
        )?;
        Ok(())
    }

    pub(crate) async fn finish_git_run(&mut self) -> Result<bool> {
        let Some(service) = self.git.clone() else {
            return Ok(true);
        };
        let mut context = self.context_for(ROOT)?;
        context.publish_ready = self.publication_ready(None);
        let completion = service.completion(&context).await?;
        let complete = completion["complete"] == true;
        self.metadata.publication = Some(completion);
        Ok(complete)
    }
}

pub(crate) fn effect_name(effect: &EffectRecord) -> &str {
    if effect.request["type"] == "flow_tool" {
        effect.request["name"].as_str().unwrap_or("")
    } else {
        effect.request["call"]["name"].as_str().unwrap_or("")
    }
}
