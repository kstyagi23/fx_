use mue_core::{Api, Error, Limits, ModelOptions, Result};
use std::path::PathBuf;

pub const HELP: &str = "\
μe (Mew-ee) - native agent harness

Usage:
  mue                        Start a persistent conversation
  mue ask [options] <prompt>  Run one task; use - to read the prompt from stdin
  mue run [options] <prompt>  Run a durable supervised task (solo or --swarm)
  mue status --run-file <db> Inspect a supervised run
  mue pause --run-file <db>  Pause a live run at durable effect boundaries
  mue cancel --run-file <db> Cancel a live run and its descendants
  mue swarm on|off --run-file <db>
  mue message --run-file <db> <text>
  mue explain --run-file <db> [agent-or-flow]
  mue runs                   List default supervised run checkpoints
  mue flow validate <file>   Validate a native Flow program
  mue flow schema            Print the Flow program schema
  mue resume [options]       Continue an interrupted saved session
  mue worker [options]       Run the NDJSON host protocol over stdin/stdout
  mue tools [options]        Print the installed tool contracts as JSON
  mue skills [options]       Print the discovered skill catalog and diagnostics
  mue tool <name> <json|->  Invoke a tool; - reads its JSON arguments from stdin
  mue --version

Options:
  --config <path>            JSON model configuration
  --env-file <path>          Provider settings; defaults to .env in cwd or parent
  --ollama <model>           Local /api/chat, 16384 context, ignore provider env
  --slm                      Small-model prompts and budgets; read-only built-ins
  --slm-rows                 Show filter and unique_by in the --slm calculator schema
  --base-url <url>           Model server base URL
  --api-key <key>            API key (or MUE_API_KEY / LLM_API_KEY)
  --api <type>               chat_completions, responses or ollama; infer from URL
  --model <id>               Model ID (otherwise LLM_MODEL_ID from environment)
  --context-window <tokens>  Total tokens; required unless set by profile or --ollama
  --reasoning <effort>       none|minimal|low|medium|high|xhigh|max; default omits it
  --reasoning-summary <type> Responses: auto|concise|detailed
  --reasoning-mode <mode>    Responses: standard|pro, when supported
  --reasoning-context <type> Responses: auto|current_turn|all_turns
  --thinking <type>          Chat extension or Ollama: enabled|disabled
  --output-limit-field <key> Chat: max_completion_tokens (default) or max_tokens
  --workspace <path>         Working directory for native tools
  --write-path <file>        Limit file mutations to this relative path; repeatable
  --retrieve <file>          Include matching lines from one workspace file in ask/run
  --instructions <text>      System instructions
  --instructions-file <path> Read system instructions from a UTF-8 file
  --tools <names>            Comma-separated capability allowlist, or none
  --toolkit <manifest>       Install a command toolkit; repeatable
  --skills                  Discover trusted project/user Agent Skills
  --skills-dir <path>        Add a trusted skill directory or root; repeatable
  --mcp-config <path>        Connect explicitly configured MCP servers; repeatable
  --system-paths             Permit file tools to access paths outside workspace
  --session <id>             Stable saved conversation ID
  --session-file <path>      Explicit checkpoint path
  --state-dir <path>         Session storage directory
  --ephemeral               Keep this conversation in memory
  --max-steps <n>            Model steps per turn (32; --slm 12)
  --max-output-tokens <n>    Default: 1/4 of window, up to 4096 (--slm 2048)
  --context-bytes <n>        Request byte cap (256 KiB; scales for large Ollama windows)
  --no-compact              Disable automatic context summarization
  --compact-percent <n>      50..95 (default 80; native Ollama --slm from 16K: 95)
  --timeout-seconds <n>      Whole-turn deadline (normally 300)
  --tool-timeout-seconds <n> Tool deadline (default 30)
  --json                    Print one JSON result
  --events                  Stream NDJSON events
  --swarm                   Enable autonomous delegation, at most four levels
  --run-file <path>          Supervised run database (also used by resume/status)
  --concurrency <n>          Concurrent model requests (4; --slm 1)
  --max-agents <n>           Total run agent creation limit (32; --slm 4)
  --max-requests <n>         Run-wide model request budget (256; --slm 32)
  --max-tokens <n>           Run-wide token admission budget (1000000; --slm 262144)
  --tree                    Show the agent tree in status output
  --flow <path>             Install a Flow program in this run; repeatable
  --git-policy <path>       Pinned checks and publication target; isolated Git run
  --watch                   Live event-driven workbench for status
  --detach                  Run in the background; prints its run path
  --retries <n>             Model retries after the first attempt (5; --slm 1)
  --retry-delay-ms <n>      Initial retry delay (10000; --slm 500)
  --retry-increment-ms <n>  Added delay per retry (default 5000)
  --retry-max-delay-ms <n>  Local delay cap; Retry-After is still respected
  --limit-retries <n>       Soft turn-limit extensions (5; --slm 0)
  --step-increment <n>      Steps per extension (default 5)
  --reserve-requests <n>    Requests protected for root finalization (8; --slm 4)
  --reserve-tokens <n>      Tokens protected for root finalization (default 32768)
  --child-max-requests <n>  Per-child request allowance (default 12; 0 disables)
  --max-children <n>        Concurrent children per agent (default 2; 0 disables)
  --no-progress-limit <n>   Identical-effect threshold for closing guidance
  --model-param <key=json>  Provider-specific request parameter; repeatable
  --contract <path>         Pinned artifact, calculation or reply checks
  --request-timeout-seconds <n> Provider request deadline (normally 120)
  --idle-timeout-seconds <n>    Provider stream idle deadline (normally 45)

  --ollama defaults above 32768 tokens (turn/request/idle seconds):
  through 65536: 380/300/290; above 65536: 600/540/530.

Provider variables: MUE_BASE_URL, MUE_API_KEY, MUE_MODEL, MUE_CONTEXT_WINDOW.
Legacy CE_*, LLM_* and OPENAI_* aliases remain supported.
";

#[derive(Debug, Clone)]
pub enum Command {
    Help,
    Version,
    Chat,
    Ask {
        prompt: String,
    },
    Run {
        prompt: String,
    },
    Status,
    Pause,
    Cancel,
    Swarm {
        enabled: bool,
    },
    Message {
        text: String,
    },
    Explain {
        target: String,
    },
    Runs,
    Flow {
        action: String,
        path: Option<PathBuf>,
    },
    Resume,
    Worker,
    Tools,
    Skills,
    Tool {
        name: String,
        input: String,
    },
}

#[derive(Clone)]
pub struct Options {
    pub command: Command,
    pub workspace: PathBuf,
    pub write_paths: Vec<String>,
    pub retrieve: Option<String>,
    pub env_file: Option<PathBuf>,
    pub config_file: Option<PathBuf>,
    pub ollama: bool,
    pub slm: bool,
    pub slm_rows: bool,
    pub base_url: Option<String>,
    pub api_key: Option<String>,
    pub api: Option<String>,
    pub model: Option<String>,
    pub context_window: Option<String>,
    pub reasoning: Option<String>,
    pub reasoning_summary: Option<String>,
    pub reasoning_mode: Option<String>,
    pub reasoning_context: Option<String>,
    pub thinking: Option<String>,
    pub output_limit_field: Option<String>,
    pub instructions: Option<String>,
    pub instructions_file: Option<PathBuf>,
    pub tools: Option<Vec<String>>,
    pub toolkits: Vec<PathBuf>,
    pub skills: bool,
    pub skill_dirs: Vec<PathBuf>,
    pub mcp_configs: Vec<PathBuf>,
    pub system_paths: bool,
    pub session: Option<String>,
    pub session_file: Option<PathBuf>,
    pub state_dir: Option<PathBuf>,
    pub ephemeral: bool,
    pub max_steps: u32,
    pub max_output_tokens: Option<u32>,
    pub context_bytes: Option<usize>,
    pub compact: bool,
    pub compact_percent: Option<u32>,
    pub timeout_seconds: u64,
    pub tool_timeout_seconds: u64,
    pub json: bool,
    pub events: bool,
    pub swarm: bool,
    pub run_file: Option<PathBuf>,
    pub run_limits: mue_control::RunLimits,
    pub tree: bool,
    pub flows: Vec<PathBuf>,
    pub git_policy: Option<PathBuf>,
    pub watch: bool,
    pub detach: bool,
    pub background_log: Option<PathBuf>,
    pub policy_overrides: Vec<(String, String)>,
    pub limit_overrides: Vec<String>,
    pub model_parameters: std::collections::BTreeMap<String, serde_json::Value>,
    pub contract: Option<PathBuf>,
}

impl Options {
    pub fn parse(args: impl Iterator<Item = String>) -> Result<Self> {
        let mut options = Self {
            command: Command::Chat,
            workspace: PathBuf::from("."),
            write_paths: Vec::new(),
            retrieve: None,
            env_file: None,
            config_file: None,
            ollama: false,
            slm: false,
            slm_rows: false,
            base_url: None,
            api_key: None,
            api: None,
            model: None,
            context_window: None,
            reasoning: None,
            reasoning_summary: None,
            reasoning_mode: None,
            reasoning_context: None,
            thinking: None,
            output_limit_field: None,
            instructions: None,
            instructions_file: None,
            tools: None,
            toolkits: Vec::new(),
            skills: false,
            skill_dirs: Vec::new(),
            mcp_configs: Vec::new(),
            system_paths: false,
            session: None,
            session_file: None,
            state_dir: None,
            ephemeral: false,
            max_steps: 32,
            max_output_tokens: None,
            context_bytes: None,
            compact: true,
            compact_percent: None,
            timeout_seconds: 300,
            tool_timeout_seconds: 30,
            json: false,
            events: false,
            swarm: false,
            run_file: None,
            run_limits: mue_control::RunLimits::default(),
            tree: false,
            flows: Vec::new(),
            git_policy: None,
            watch: false,
            detach: false,
            background_log: None,
            policy_overrides: Vec::new(),
            limit_overrides: Vec::new(),
            model_parameters: std::collections::BTreeMap::new(),
            contract: None,
        };
        let mut args = args.peekable();
        let name = if args.peek().is_some_and(|arg| !arg.starts_with('-')) {
            args.next().unwrap_or_default()
        } else {
            String::new()
        };
        let mut positional = Vec::new();
        let mut ollama = None;
        let mut turn_timeout = None;
        while let Some(arg) = args.next() {
            if matches!(
                arg.as_str(),
                "--concurrency"
                    | "--max-agents"
                    | "--max-requests"
                    | "--max-tokens"
                    | "--max-steps"
            ) {
                options.limit_overrides.push(arg.clone());
            }
            match arg.as_str() {
                "--write-path" => {
                    if options.write_paths.len() >= 32 {
                        return Err(Error::new("usage", "at most 32 --write-path entries"));
                    }
                    options.write_paths.push(next(&mut args, &arg)?);
                }
                "--retrieve" => {
                    if options.retrieve.is_some() {
                        return Err(Error::new("usage", "--retrieve accepts one file"));
                    }
                    options.retrieve = Some(next(&mut args, &arg)?);
                }
                "--contract" => options.contract = Some(next(&mut args, &arg)?.into()),
                "--model-param" => {
                    let value = next(&mut args, &arg)?;
                    let (key, json) = value
                        .split_once('=')
                        .ok_or_else(|| Error::new("usage", "--model-param requires key=JSON"))?;
                    let parsed = serde_json::from_str(json)
                        .map_err(|_| Error::new("usage", "model parameter value must be JSON"))?;
                    options.model_parameters.insert(key.into(), parsed);
                }
                "--retries"
                | "--retry-delay-ms"
                | "--retry-increment-ms"
                | "--retry-max-delay-ms"
                | "--limit-retries"
                | "--step-increment"
                | "--reserve-requests"
                | "--reserve-tokens"
                | "--child-max-requests"
                | "--max-children"
                | "--no-progress-limit"
                | "--request-timeout-seconds"
                | "--idle-timeout-seconds" => {
                    let name = match arg.as_str() {
                        "--retries" => "MUE_RETRIES",
                        "--retry-delay-ms" => "MUE_RETRY_DELAY_MS",
                        "--retry-increment-ms" => "MUE_RETRY_INCREMENT_MS",
                        "--retry-max-delay-ms" => "MUE_RETRY_MAX_DELAY_MS",
                        "--limit-retries" => "MUE_LIMIT_RETRIES",
                        "--step-increment" => "MUE_STEP_INCREMENT",
                        "--reserve-requests" => "MUE_FINALIZATION_REQUESTS",
                        "--reserve-tokens" => "MUE_FINALIZATION_TOKENS",
                        "--child-max-requests" => "MUE_CHILD_MAX_REQUESTS",
                        "--max-children" => "MUE_MAX_CHILDREN",
                        "--request-timeout-seconds" => "MUE_REQUEST_TIMEOUT_SECONDS",
                        "--idle-timeout-seconds" => "MUE_IDLE_TIMEOUT_SECONDS",
                        _ => "MUE_NO_PROGRESS_LIMIT",
                    };
                    options
                        .policy_overrides
                        .push((name.into(), next(&mut args, &arg)?));
                }
                "--help" | "-h" => {
                    options.command = Command::Help;
                    return Ok(options);
                }
                "--version" | "-V" => {
                    options.command = Command::Version;
                    return Ok(options);
                }
                "--" => {
                    positional.extend(args);
                    break;
                }
                "--env-file" => options.env_file = Some(next(&mut args, &arg)?.into()),
                "--config" => options.config_file = Some(next(&mut args, &arg)?.into()),
                "--ollama" if ollama.is_none() => ollama = Some(next(&mut args, &arg)?),
                "--ollama" => return Err(Error::new("usage", "choose one --ollama model")),
                "--slm" => options.slm = true,
                "--slm-rows" => options.slm_rows = true,
                "--workspace" => options.workspace = next(&mut args, &arg)?.into(),
                "--base-url" => options.base_url = Some(next(&mut args, &arg)?),
                "--api-key" => options.api_key = Some(next(&mut args, &arg)?),
                "--api" => options.api = Some(next(&mut args, &arg)?),
                "--model" | "--model-id" => options.model = Some(next(&mut args, &arg)?),
                "--context-window" => options.context_window = Some(next(&mut args, &arg)?),
                "--reasoning" => options.reasoning = Some(next(&mut args, &arg)?),
                "--reasoning-summary" => options.reasoning_summary = Some(next(&mut args, &arg)?),
                "--reasoning-mode" => options.reasoning_mode = Some(next(&mut args, &arg)?),
                "--reasoning-context" => options.reasoning_context = Some(next(&mut args, &arg)?),
                "--thinking" => options.thinking = Some(next(&mut args, &arg)?),
                "--output-limit-field" => options.output_limit_field = Some(next(&mut args, &arg)?),
                "--instructions" => options.instructions = Some(next(&mut args, &arg)?),
                "--instructions-file" => {
                    options.instructions_file = Some(next(&mut args, &arg)?.into())
                }
                "--toolkit" => options.toolkits.push(next(&mut args, &arg)?.into()),
                "--skills" => options.skills = true,
                "--skills-dir" => options.skill_dirs.push(next(&mut args, &arg)?.into()),
                "--mcp-config" => options.mcp_configs.push(next(&mut args, &arg)?.into()),
                "--tools" => {
                    let value = next(&mut args, &arg)?;
                    options.tools = Some(if value == "none" {
                        Vec::new()
                    } else {
                        value.split(',').map(str::to_owned).collect()
                    });
                }
                "--system-paths" => options.system_paths = true,
                "--session" => options.session = Some(next(&mut args, &arg)?),
                "--session-file" => options.session_file = Some(next(&mut args, &arg)?.into()),
                "--state-dir" => options.state_dir = Some(next(&mut args, &arg)?.into()),
                "--ephemeral" => options.ephemeral = true,
                "--max-steps" => options.max_steps = number(&mut args, &arg)?,
                "--max-output-tokens" => options.max_output_tokens = Some(number(&mut args, &arg)?),
                "--context-bytes" => options.context_bytes = Some(number(&mut args, &arg)?),
                "--no-compact" => options.compact = false,
                "--compact-percent" => options.compact_percent = Some(number(&mut args, &arg)?),
                "--timeout-seconds" => turn_timeout = Some(number(&mut args, &arg)?),
                "--tool-timeout-seconds" => options.tool_timeout_seconds = number(&mut args, &arg)?,
                "--json" => options.json = true,
                "--events" => options.events = true,
                "--swarm" => options.swarm = true,
                "--run-file" => options.run_file = Some(next(&mut args, &arg)?.into()),
                "--concurrency" => options.run_limits.max_models = number(&mut args, &arg)?,
                "--max-agents" => options.run_limits.max_agents = number(&mut args, &arg)?,
                "--max-requests" => {
                    options.run_limits.max_model_requests = number(&mut args, &arg)?
                }
                "--max-tokens" => options.run_limits.max_tokens = number(&mut args, &arg)?,
                "--tree" => options.tree = true,
                "--flow" => options.flows.push(next(&mut args, &arg)?.into()),
                "--git-policy" => options.git_policy = Some(next(&mut args, &arg)?.into()),
                "--watch" => options.watch = true,
                "--detach" => options.detach = true,
                "--background-log" => options.background_log = Some(next(&mut args, &arg)?.into()),
                "-" => positional.push(arg),
                value if value.starts_with('-') => {
                    return Err(Error::new("usage", format!("unknown option: {value}")));
                }
                _ => positional.push(arg),
            }
        }
        options.command = match name.as_str() {
            "" | "chat" => Command::Chat,
            "help" => Command::Help,
            "version" => Command::Version,
            "ask" if !positional.is_empty() => Command::Ask {
                prompt: positional.join(" "),
            },
            "ask" => return Err(Error::new("usage", "mue ask needs a prompt")),
            "run" if !positional.is_empty() => Command::Run {
                prompt: positional.join(" "),
            },
            "run" => return Err(Error::new("usage", "mue run needs a prompt")),
            "status" => Command::Status,
            "pause" => Command::Pause,
            "cancel" => Command::Cancel,
            "swarm" if positional.len() == 1 && matches!(positional[0].as_str(), "on" | "off") => {
                Command::Swarm {
                    enabled: positional[0] == "on",
                }
            }
            "message" if !positional.is_empty() => Command::Message {
                text: positional.join(" "),
            },
            "explain" => Command::Explain {
                target: positional.join(" "),
            },
            "runs" => Command::Runs,
            "flow"
                if positional.first().is_some_and(|p| p == "schema") && positional.len() == 1 =>
            {
                Command::Flow {
                    action: "schema".into(),
                    path: None,
                }
            }
            "flow"
                if positional.first().is_some_and(|p| p == "validate") && positional.len() == 2 =>
            {
                Command::Flow {
                    action: "validate".into(),
                    path: Some(positional[1].clone().into()),
                }
            }
            "flow" => {
                return Err(Error::new(
                    "usage",
                    "use flow schema or flow validate <file>",
                ));
            }
            "resume" => Command::Resume,
            "worker" => Command::Worker,
            "tools" => Command::Tools,
            "skills" => Command::Skills,
            "tool" if positional.len() == 2 => Command::Tool {
                name: positional[0].clone(),
                input: positional[1].clone(),
            },
            "tool" => {
                return Err(Error::new(
                    "usage",
                    "mue tool needs a name and one JSON argument",
                ));
            }
            _ => return Err(Error::new("usage", format!("unknown command: {name}"))),
        };
        if options.retrieve.is_some()
            && !matches!(options.command, Command::Ask { .. } | Command::Run { .. })
        {
            return Err(Error::new("usage", "--retrieve requires ask or run"));
        }
        if options.slm_rows && !options.slm {
            return Err(Error::new("usage", "--slm-rows requires --slm"));
        }
        if !options.write_paths.is_empty() {
            let tools = options.tools.as_deref().unwrap_or_default();
            if !tools
                .iter()
                .any(|name| matches!(name.as_str(), "write_file" | "edit_file" | "apply_patch"))
            {
                return Err(Error::new(
                    "usage",
                    "--write-path requires an explicit --tools grant of write_file, edit_file or apply_patch",
                ));
            }
            if options.system_paths
                || options.git_policy.is_some()
                || !options.toolkits.is_empty()
                || !options.mcp_configs.is_empty()
                || options.skills
                || !options.skill_dirs.is_empty()
                || tools
                    .iter()
                    .any(|t| matches!(t.as_str(), "run_command" | "http_request"))
                || !matches!(
                    options.command,
                    Command::Chat
                        | Command::Ask { .. }
                        | Command::Run { .. }
                        | Command::Resume
                        | Command::Worker
                        | Command::Tool { .. }
                        | Command::Tools
                )
            {
                return Err(Error::new(
                    "usage",
                    "--write-path requires native workspace tools only; omit commands, HTTP, extensions, Git policies and --system-paths",
                ));
            }
        }
        if let Some(model) = ollama {
            if model.trim().is_empty() || model.starts_with('-') {
                return Err(Error::new("usage", "--ollama needs a model name"));
            }
            if options.env_file.is_some()
                || options.config_file.is_some()
                || options.model.is_some()
                || options.api.is_some()
                || options.api_key.is_some()
            {
                return Err(Error::new(
                    "usage",
                    "--ollama selects a local model; omit --env-file, --config, --api, --api-key and --model",
                ));
            }
            options.ollama = true;
            options.model = Some(model);
            options.api = Some("ollama".into());
            options
                .base_url
                .get_or_insert_with(|| "http://127.0.0.1:11434".into());
            options.context_window.get_or_insert_with(|| "16384".into());
        }
        if let Some((turn, _, _)) = options.long_ollama_timeouts() {
            options.timeout_seconds = turn;
        }
        if let Some(seconds) = turn_timeout {
            options.timeout_seconds = seconds;
        }
        if options.slm && !options.limit_overrides.iter().any(|f| f == "--max-steps") {
            options.max_steps = 12;
        }
        if !(1..=365 * 24 * 60 * 60).contains(&options.timeout_seconds)
            || !(1..=365 * 24 * 60 * 60).contains(&options.tool_timeout_seconds)
        {
            return Err(Error::new(
                "usage",
                "timeouts must be positive and at most one year",
            ));
        }
        if matches!(options.command, Command::Resume)
            && options.session.is_none()
            && options.session_file.is_none()
            && options.run_file.is_none()
        {
            return Err(Error::new(
                "usage",
                "resume requires --session or --session-file",
            ));
        }
        if options.ephemeral && (options.session.is_some() || options.session_file.is_some()) {
            return Err(Error::new(
                "usage",
                "--ephemeral cannot select a saved session",
            ));
        }
        if options.json && options.events {
            return Err(Error::new("usage", "choose --json or --events"));
        }
        options.run_limits.validate()?;
        if matches!(
            options.command,
            Command::Status
                | Command::Pause
                | Command::Cancel
                | Command::Swarm { .. }
                | Command::Message { .. }
                | Command::Explain { .. }
        ) && options.run_file.is_none()
        {
            return Err(Error::new("usage", "status requires --run-file"));
        }
        if options.watch && !matches!(options.command, Command::Status) {
            return Err(Error::new("usage", "--watch is used with status"));
        }
        if options.ephemeral && options.run_file.is_some() {
            return Err(Error::new("usage", "--ephemeral cannot select a saved run"));
        }
        if options.ephemeral && options.git_policy.is_some() {
            return Err(Error::new("usage", "Git workflows require a durable run"));
        }
        Ok(options)
    }

    pub fn output_tokens(&self, window: u32) -> u32 {
        self.max_output_tokens
            .unwrap_or_else(|| (window / 4).min(if self.slm { 2048 } else { 4096 }))
    }

    // A cold local prefill can take minutes before the first streamed token.
    // These are bounded defaults for the loopback shortcut only. Profiles
    // and explicit flags keep control of their own timeouts.
    fn long_ollama_timeouts(&self) -> Option<(u64, u64, u64)> {
        if !self.ollama {
            return None;
        }
        match self.context_window.as_deref()?.parse::<u32>().ok()? {
            ..=32_768 => None,
            32_769..=65_536 => Some((380, 300, 290)),
            _ => Some((600, 540, 530)),
        }
    }

    pub fn apply_policy(&self, env: &mut mue_runtime::Environment) {
        if let Some((_, request, idle)) = self.long_ollama_timeouts() {
            env.override_value("MUE_REQUEST_TIMEOUT_SECONDS", Some(request.to_string()));
            env.override_value("MUE_IDLE_TIMEOUT_SECONDS", Some(idle.to_string()));
        }
        for (key, value) in &self.policy_overrides {
            env.override_value(key, Some(value.clone()));
        }
    }

    pub fn input_limits(&self, model: &ModelOptions) -> (usize, usize) {
        // Match the initial estimate of roughly three bytes per token. The
        // engine still accounts for instructions, tools, reserves and history.
        let scaled = if model.api == Api::Ollama {
            (model.context_window as usize * 3).min(mue_control::MAX_ROOT_PROMPT_BYTES)
        } else {
            0
        };
        let defaults = Limits::default();
        let context = self
            .context_bytes
            .unwrap_or(defaults.max_context_bytes.max(scaled));
        (defaults.max_prompt_bytes.max(scaled.min(context)), context)
    }

    pub fn compaction_trigger(&self, model: &ModelOptions) -> u32 {
        // Keep a recently supplied document available for follow-up questions.
        // The hard byte, output, safety and provider limits still apply.
        self.compact_percent.unwrap_or(
            if self.slm && model.api == Api::Ollama && model.context_window >= 16_384 {
                95
            } else {
                80
            },
        )
    }
}

fn next(args: &mut impl Iterator<Item = String>, flag: &str) -> Result<String> {
    args.next()
        .ok_or_else(|| Error::new("usage", format!("{flag} needs a value")))
}

fn number<T: std::str::FromStr>(args: &mut impl Iterator<Item = String>, flag: &str) -> Result<T> {
    next(args, flag)?
        .parse()
        .map_err(|_| Error::new("usage", format!("{flag} needs a positive integer")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn file_destinations_limit_explicit_local_mutation_tools_only() {
        let parse = |args: &[&str]| Options::parse(args.iter().map(|s| s.to_string()));
        let options = parse(&[
            "run",
            "--slm",
            "--tools",
            "read_file,edit_file",
            "--write-path",
            "src/main.c",
            "--write-path",
            "src/main.h",
            "update both",
        ])
        .unwrap();
        assert_eq!(options.write_paths, ["src/main.c", "src/main.h"]);
        for args in [
            vec!["tools", "--write-path", "out", "--slm"],
            vec!["tools", "--write-path", "out", "--tools", "read_file"],
            vec![
                "tools",
                "--write-path",
                "out",
                "--tools",
                "write_file,run_command",
            ],
            vec![
                "tools",
                "--write-path",
                "out",
                "--tools",
                "http_request,edit_file",
            ],
        ] {
            assert_eq!(parse(&args).err().unwrap().code, "usage");
        }
        for extra in [
            vec!["--system-paths"],
            vec!["--skills"],
            vec!["--skills-dir", "dir"],
            vec!["--toolkit", "file"],
            vec!["--mcp-config", "file"],
            vec!["--git-policy", "file"],
        ] {
            let mut args = vec!["tools", "--write-path", "out", "--tools", "apply_patch"];
            args.extend(extra);
            assert_eq!(parse(&args).err().unwrap().code, "usage");
        }
    }

    #[test]
    fn local_prefill_deadlines_respect_each_override_and_exclude_other_apis() {
        let timeouts = |args: &[&str]| {
            let options = Options::parse(args.iter().map(|s| s.to_string())).unwrap();
            let mut env = mue_runtime::Environment::default();
            options.apply_policy(&mut env);
            (
                options.timeout_seconds,
                env.get(&["MUE_REQUEST_TIMEOUT_SECONDS"]),
                env.get(&["MUE_IDLE_TIMEOUT_SECONDS"]),
            )
        };
        assert_eq!(timeouts(&["--context-window", "131072"]), (300, None, None));
        assert_eq!(
            timeouts(&["--ollama", "m", "--context-window", "32768"]),
            (300, None, None)
        );
        assert_eq!(
            timeouts(&["--ollama", "m", "--context-window", "65536"]),
            (380, Some("300".into()), Some("290".into()))
        );
        assert_eq!(
            timeouts(&["--ollama", "m", "--context-window", "131072", "--slm"]),
            (600, Some("540".into()), Some("530".into()))
        );
        assert_eq!(
            timeouts(&[
                "--timeout-seconds",
                "300",
                "--context-window",
                "131072",
                "--request-timeout-seconds",
                "25",
                "--ollama",
                "m",
                "--idle-timeout-seconds",
                "12"
            ]),
            (300, Some("25".into()), Some("12".into()))
        );
    }

    #[test]
    fn later_compaction_is_confined_to_large_native_slm_sessions() {
        let options = Options::parse(["--slm".into()].into_iter()).unwrap();
        let mut model = ModelOptions {
            api: Api::Ollama,
            context_window: 16384,
            ..ModelOptions::default()
        };
        assert_eq!(options.compaction_trigger(&model), 95);
        let explicit = Options::parse(
            ["--slm", "--compact-percent", "76"]
                .into_iter()
                .map(str::to_owned),
        )
        .unwrap();
        assert_eq!(explicit.compaction_trigger(&model), 76);
        assert_eq!(
            Options::parse(std::iter::empty())
                .unwrap()
                .compaction_trigger(&model),
            80
        );
        model.context_window = 4096;
        assert_eq!(options.compaction_trigger(&model), 80);
        assert_eq!(options.compaction_trigger(&ModelOptions::default()), 80);
    }

    #[test]
    fn only_native_ollama_scales_initial_input_limits() {
        let options = Options::parse(std::iter::empty()).unwrap();
        let mut model = ModelOptions {
            api: Api::Ollama,
            ..ModelOptions::default()
        };
        for (window, prompt, context) in [
            (4096, 64, 256),
            (16384, 64, 256),
            (32768, 96, 256),
            (65536, 192, 256),
            (131072, 384, 384),
            (16_777_216, 1024, 1024),
        ] {
            model.context_window = window;
            assert_eq!(
                options.input_limits(&model),
                (prompt * 1024, context * 1024)
            );
        }
        let smaller =
            Options::parse(["--context-bytes".into(), "85000".into()].into_iter()).unwrap();
        assert_eq!(smaller.input_limits(&model), (85000, 85000));
        model.api = Api::Responses;
        assert_eq!(options.input_limits(&model), (65536, 262144));
    }

    #[test]
    fn local_shortcut_and_small_model_settings_are_independent() {
        let parse = |args: &[&str]| Options::parse(args.iter().map(|s| s.to_string()));
        let options = parse(&["--ollama", "local:tag"]).unwrap();
        assert!(options.ollama && !options.slm);
        assert_eq!(options.model.as_deref(), Some("local:tag"));
        assert_eq!(options.context_window.as_deref(), Some("16384"));
        assert_eq!(options.output_tokens(16384), 4096);
        assert_eq!(options.output_tokens(4096), 1024);
        let compact = parse(&["--slm"]).unwrap();
        assert!(!compact.ollama);
        assert_eq!(compact.max_steps, 12);
        assert_eq!(compact.output_tokens(32768), 2048);
        assert_eq!(compact.output_tokens(4096), 1024);
        let explicit = parse(&[
            "--max-steps",
            "19",
            "--context-window",
            "8192",
            "--ollama",
            "m",
            "--max-output-tokens",
            "650",
            "--slm",
        ])
        .unwrap();
        assert_eq!(explicit.max_steps, 19);
        assert_eq!(explicit.context_window.as_deref(), Some("8192"));
        assert_eq!(explicit.output_tokens(8192), 650);
        for flag in [
            "--api",
            "--api-key",
            "--config",
            "--env-file",
            "--model",
            "--ollama",
        ] {
            assert!(parse(&[flag, "x", "--ollama", "m"]).is_err());
            assert!(parse(&["--ollama", "m", flag, "x"]).is_err());
        }
        assert!(parse(&["--ollama", "--slm"]).is_err());
    }

    #[test]
    fn extensions_are_opt_in_and_accept_repeatable_explicit_sources() {
        let defaults = Options::parse(["tools".into()].into_iter()).unwrap();
        assert!(!defaults.skills);
        assert!(defaults.skill_dirs.is_empty());
        assert!(defaults.mcp_configs.is_empty());
        let options = Options::parse(
            [
                "skills",
                "--skills",
                "--skills-dir",
                "first",
                "--skills-dir",
                "second",
                "--mcp-config",
                "one.json",
                "--mcp-config",
                "two.json",
            ]
            .into_iter()
            .map(str::to_owned),
        )
        .unwrap();
        assert!(matches!(options.command, Command::Skills));
        assert!(options.skills);
        assert_eq!(
            options.skill_dirs,
            [PathBuf::from("first"), PathBuf::from("second")]
        );
        assert_eq!(options.mcp_configs.len(), 2);
        for flag in ["--skills-dir", "--mcp-config"] {
            assert!(Options::parse(["tools", flag].into_iter().map(str::to_owned)).is_err());
        }
    }
}
