use mue_core::{Error, Result};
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
  mue tool <name> <json|->  Invoke a tool; - reads its JSON arguments from stdin
  mue --version

Options:
  --config <path>            JSON model configuration
  --env-file <path>          Provider settings; defaults to .env in cwd or parent
  --base-url <url>           OpenAI-compatible API base URL
  --api-key <key>            API key (or MUE_API_KEY / LLM_API_KEY)
  --api <type>               chat_completions or responses; inferred from full URL
  --model <id>               Model ID (otherwise LLM_MODEL_ID from environment)
  --context-window <tokens>  Required model context capacity (or MUE_CONTEXT_WINDOW)
  --reasoning <effort>       none|minimal|low|medium|high|xhigh|max; default omits it
  --reasoning-summary <type> Responses: auto|concise|detailed
  --reasoning-mode <mode>    Responses: standard|pro, when supported
  --reasoning-context <type> Responses: auto|current_turn|all_turns
  --thinking <type>          Chat-compatible extension: enabled|disabled
  --output-limit-field <key> Chat: max_completion_tokens (default) or max_tokens
  --workspace <path>         Working directory for native tools
  --instructions <text>      System instructions
  --instructions-file <path> Read system instructions from a UTF-8 file
  --tools <names>            Comma-separated capability allowlist, or none
  --toolkit <manifest>       Install a command toolkit; repeatable
  --system-paths             Permit file tools to access paths outside workspace
  --session <id>             Stable saved conversation ID
  --session-file <path>      Explicit checkpoint path
  --state-dir <path>         Session storage directory
  --ephemeral               Keep this conversation in memory
  --max-steps <n>            Maximum model requests per turn (default 32)
  --max-output-tokens <n>    Requested model output limit (default 4096)
  --context-bytes <n>        Request context byte budget (default 262144)
  --no-compact              Disable automatic context summarization
  --compact-percent <n>      Compaction threshold, 50..95 (default 80)
  --timeout-seconds <n>      Whole-turn deadline (default 300)
  --tool-timeout-seconds <n> Tool deadline (default 30)
  --json                    Print one JSON result
  --events                  Stream NDJSON events
  --swarm                   Enable autonomous delegation, at most four levels
  --run-file <path>          Supervised run database (also used by resume/status)
  --concurrency <n>          Concurrent model requests (default 4)
  --max-agents <n>           Total run agent creation limit (default 32)
  --max-requests <n>         Run-wide model request budget (default 256)
  --max-tokens <n>           Run-wide token admission budget (default 1000000)
  --tree                    Show the agent tree in status output
  --flow <path>             Install a Flow program in this run; repeatable
  --git-policy <path>       Pinned checks and publication target; isolated Git run
  --watch                   Live event-driven workbench for status
  --detach                  Run in the background; prints its run path
  --retries <n>             Model retries after the first attempt (default 5)
  --retry-delay-ms <n>      Initial retry delay (default 10000)
  --retry-increment-ms <n>  Added delay per retry (default 5000)
  --retry-max-delay-ms <n>  Local delay cap; Retry-After is still respected
  --limit-retries <n>       Soft turn-limit extensions (default 5)
  --step-increment <n>      Steps per extension (default 5)
  --reserve-requests <n>    Requests protected for root finalization (default 8)
  --reserve-tokens <n>      Tokens protected for root finalization (default 32768)
  --child-max-requests <n>  Per-child request allowance (default 12; 0 disables)
  --max-children <n>        Concurrent children per agent (default 2; 0 disables)
  --no-progress-limit <n>   Identical-effect threshold for closing guidance
  --model-param <key=json>  Provider-specific request parameter; repeatable
  --contract <path>         Pinned native artifact/JSON acceptance contract
  --request-timeout-seconds <n> Provider request deadline (default 120)
  --idle-timeout-seconds <n>    Provider stream idle deadline (default 45)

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
    Tool {
        name: String,
        input: String,
    },
}

#[derive(Clone)]
pub struct Options {
    pub command: Command,
    pub workspace: PathBuf,
    pub env_file: Option<PathBuf>,
    pub config_file: Option<PathBuf>,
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
    pub system_paths: bool,
    pub session: Option<String>,
    pub session_file: Option<PathBuf>,
    pub state_dir: Option<PathBuf>,
    pub ephemeral: bool,
    pub max_steps: u32,
    pub max_output_tokens: u32,
    pub context_bytes: usize,
    pub compact: bool,
    pub compact_percent: u32,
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
            env_file: None,
            config_file: None,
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
            system_paths: false,
            session: None,
            session_file: None,
            state_dir: None,
            ephemeral: false,
            max_steps: 32,
            max_output_tokens: 4096,
            context_bytes: 256 * 1024,
            compact: true,
            compact_percent: 80,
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
                "--max-output-tokens" => options.max_output_tokens = number(&mut args, &arg)?,
                "--context-bytes" => options.context_bytes = number(&mut args, &arg)?,
                "--no-compact" => options.compact = false,
                "--compact-percent" => options.compact_percent = number(&mut args, &arg)?,
                "--timeout-seconds" => options.timeout_seconds = number(&mut args, &arg)?,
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
