use mue_core::{Error, Result};
use serde_json::Value;
use std::io::{IsTerminal, Write};

pub fn safe(text: &str) -> String {
    text.chars()
        .filter(|c| !c.is_control() || matches!(c, '\n' | '\t'))
        .collect()
}

pub struct Screen {
    terminal: bool,
}
impl Screen {
    pub fn open(json: bool) -> Self {
        let terminal = !json && std::io::stdout().is_terminal();
        if terminal {
            print!("\x1b[?1049h\x1b[?25l");
        }
        Self { terminal }
    }
    pub fn render(&self, view: &Value, json: bool) -> Result<()> {
        if json {
            return crate::output::write_json(view);
        }
        if self.terminal {
            print!("\x1b[H\x1b[2J");
        }
        let mode = if view["swarm"] == true {
            "swarm"
        } else {
            "solo"
        };
        println!(
            "μe  ·  {mode}  ·  {}",
            view["status"].as_str().unwrap_or("unknown")
        );
        println!(
            "{} model requests   {} charged tokens   {} active effects",
            view["model_requests"], view["charged_tokens"], view["active_effects"]
        );
        println!();
        if let Some(agents) = view["agents"].as_array() {
            for agent in agents {
                let level = agent["level"].as_u64().unwrap_or(1).min(4) as usize;
                let marker = match agent["status"].as_str().unwrap_or("") {
                    "completed" => "✓",
                    "failed" => "!",
                    "waiting" => "·",
                    "cancelled" => "×",
                    _ => "›",
                };
                println!(
                    "{}{} {:<18} {:<12} {}",
                    "  ".repeat(level.saturating_sub(1)),
                    marker,
                    agent["id"].as_str().unwrap_or(""),
                    agent["status"].as_str().unwrap_or(""),
                    agent["task"].as_str().unwrap_or("")
                );
            }
        }
        if let Some(flows) = view["flows"].as_array() {
            println!("\nFlows  ·  {} armed", view["armed_flows"]);
            for flow in flows.iter().take(32) {
                println!(
                    "  {:<28} {:<12} step {}",
                    flow["id"].as_str().unwrap_or(""),
                    flow["status"].as_str().unwrap_or(""),
                    flow["pc"]
                );
                if let Some(error) = flow["error"].as_str() {
                    println!("    {}", safe(error));
                }
            }
        }
        std::io::stdout()
            .flush()
            .map_err(|_| Error::new("stdout", "workbench output disconnected"))
    }
}
impl Drop for Screen {
    fn drop(&mut self) {
        if self.terminal {
            print!("\x1b[?25h\x1b[?1049l");
            let _ = std::io::stdout().flush();
        }
    }
}

pub fn activity(event: &Value) {
    if event["type"] != "run_event" {
        return;
    }
    let source = event["event"]["source"].as_str().unwrap_or("root");
    let kind = event["event"]["kind"].as_str().unwrap_or("");
    let detail = &event["event"]["payload"];
    match kind {
        "agent.created" => eprintln!(
            "  + {} · level {}",
            detail["agent_id"].as_str().unwrap_or("agent"),
            detail["level"]
        ),
        "tool.started" => eprintln!("  {source} › {}", detail["name"].as_str().unwrap_or("tool")),
        "agent.waiting" => eprintln!("  {source} · waiting"),
        "agent.completed" => eprintln!("  {source} ✓ turn finished"),
        "checkpoint.committed" => eprintln!("  commit {}", detail["commit"].as_str().unwrap_or("")),
        "candidate.verified" => eprintln!("  ✓ candidate verified"),
        "candidate.published" => eprintln!(
            "  ✓ pushed to {}/{}",
            detail["remote"].as_str().unwrap_or(""),
            detail["branch"].as_str().unwrap_or("")
        ),
        "run.paused" => eprintln!("  paused · resume the saved run when ready"),
        "flow.failed" | "agent.failed" => eprintln!("  {source} ! {}", safe(&detail.to_string())),
        _ => {}
    }
}
