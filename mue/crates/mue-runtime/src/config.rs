use mue_core::{Api, Error, ModelOptions, ReasoningConfig, Result};
use reqwest::Url;
use serde::Deserialize;
use std::{collections::BTreeMap, fmt, io::Read, path::Path, time::Duration};

#[derive(Default)]
pub struct Environment {
    values: BTreeMap<String, String>,
}

impl Environment {
    pub fn load(path: Option<&Path>) -> Result<Self> {
        let mut values = BTreeMap::new();
        if let Some(path) = path {
            let entries = dotenvy::from_path_iter(path).map_err(|_| {
                Error::new("env_file", "could not open the selected environment file")
            })?;
            for entry in entries {
                let (key, value) = entry
                    .map_err(|_| Error::new("env_file", "could not parse the environment file"))?;
                values.insert(key, value);
            }
        }
        values.extend(std::env::vars());
        Ok(Self { values })
    }

    pub fn get(&self, names: &[&str]) -> Option<String> {
        for name in names {
            if let Some(suffix) = name.strip_prefix("CE_")
                && let Some(value) = self.values.get(&format!("MUE_{suffix}"))
                && !value.is_empty()
            {
                return Some(value.clone());
            }
        }
        names.iter().find_map(|name| {
            self.values
                .get(*name)
                .filter(|value| !value.is_empty())
                .cloned()
        })
    }

    pub fn override_value(&mut self, name: &str, value: Option<String>) {
        if let Some(value) = value {
            if let Some(suffix) = name.strip_prefix("CE_") {
                self.values.insert(format!("MUE_{suffix}"), value.clone());
            }
            self.values.insert(name.to_owned(), value);
        }
    }
}

#[derive(Clone)]
pub struct ProviderConfig {
    pub endpoint: Url,
    pub model: String,
    pub model_options: ModelOptions,
    pub request_timeout: Duration,
    pub idle_timeout: Duration,
    pub output_limit_field: String,
    pub temperature: Option<f64>,
    pub recovery: mue_core::RecoveryPolicy,
    pub run_limits: mue_control::RunLimits,
    api_key: String,
}

impl fmt::Debug for ProviderConfig {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("ProviderConfig")
            .field("model", &self.model)
            .field("model_options", &self.model_options)
            .field("credential_configured", &!self.api_key.is_empty())
            .field("output_limit_field", &self.output_limit_field)
            .finish_non_exhaustive()
    }
}

impl ProviderConfig {
    pub fn is_loopback(&self) -> bool {
        is_loopback(&self.endpoint)
    }

    pub fn from_environment(env: &Environment) -> Result<Self> {
        Self::from_sources(env, None)
    }

    pub fn from_sources(env: &Environment, path: Option<&Path>) -> Result<Self> {
        Self::from_sources_with_slm(env, path, false)
    }

    pub fn from_sources_with_slm(
        env: &Environment,
        path: Option<&Path>,
        slm: bool,
    ) -> Result<Self> {
        let file = match path {
            Some(path) => ModelFile::load(path)?,
            None => ModelFile::default(),
        };
        let api = env
            .get(&["CE_API", "LLM_API"])
            .map(|value| {
                setting::<Api>(&value, "api must be chat_completions, responses or ollama")
            })
            .transpose()?
            .or(file.api);
        let base = env
            .get(&["CE_BASE_URL", "LLM_BASE_URL"])
            .or_else(|| {
                if api == Some(Api::Ollama) {
                    None
                } else {
                    env.get(&["OPENAI_BASE_URL"])
                }
            })
            .or(file.base_url)
            .unwrap_or_else(|| {
                if api == Some(Api::Ollama) {
                    "http://127.0.0.1:11434".into()
                } else {
                    "https://api.openai.com/v1".into()
                }
            });
        let (endpoint, api) = endpoint(&base, api)?;
        // A native connection must never pick up credentials intended for
        // another service through the generic compatibility aliases.
        let key = if api == Api::Ollama {
            env.get(&["CE_API_KEY"])
        } else {
            env.get(&[
                "CE_API_KEY",
                "LLM_API_KEY",
                "OPENAI_API_KEY",
                "AZURE_OPENAI_API_KEY",
            ])
        }
        .or(file.api_key)
        .unwrap_or_default();
        let model = env
            .get(&[
                "CE_MODEL",
                "CE_MODEL_ID",
                "LLM_MODEL_ID",
                "LLM_MODEL",
                "OPENAI_MODEL",
            ])
            .or(file.model)
            .ok_or_else(|| Error::new("model_required", "set LLM_MODEL_ID or pass --model"))?;
        let context_window = env.get(&["CE_CONTEXT_WINDOW", "LLM_CONTEXT_WINDOW"])
            .map(|value| value.parse::<u32>().map_err(|_| Error::new("invalid_config", "context window must be an integer number of tokens")))
            .transpose()?.or(file.context_window)
            .ok_or_else(|| Error::new("context_window_required", "set MUE_CONTEXT_WINDOW or pass --context-window with the model's token capacity"))?;
        let mut reasoning = file.reasoning;
        if let Some(value) = env.get(&["CE_REASONING", "LLM_REASONING"]) {
            if value == "default" {
                reasoning = None;
            } else {
                reasoning.get_or_insert_default().effort =
                    Some(setting(&value, "invalid reasoning effort")?);
            }
        }
        if let Some(value) = env.get(&["CE_REASONING_SUMMARY"]) {
            reasoning.get_or_insert_default().summary =
                Some(setting(&value, "invalid reasoning summary")?);
        }
        if let Some(value) = env.get(&["CE_REASONING_MODE"]) {
            reasoning.get_or_insert_default().mode =
                Some(setting(&value, "invalid reasoning mode")?);
        }
        if let Some(value) = env.get(&["CE_REASONING_CONTEXT"]) {
            reasoning.get_or_insert_default().context =
                Some(setting(&value, "invalid reasoning context")?);
        }
        if let Some(value) = env.get(&["CE_THINKING"]) {
            reasoning.get_or_insert_default().thinking =
                Some(setting(&value, "thinking must be enabled or disabled")?);
        }
        let mut config = Self::new(&base, key, model)?;
        config.endpoint = endpoint;
        config.model_options = ModelOptions {
            api,
            context_window,
            slm,
            reasoning,
            parameters: file.parameters,
        };
        if let Some(parameters) = env.get(&["MUE_MODEL_PARAMETERS"]) {
            let additional: BTreeMap<String, serde_json::Value> = serde_json::from_str(&parameters)
                .map_err(|_| {
                    Error::new(
                        "model_parameters",
                        "MUE_MODEL_PARAMETERS must be a JSON object",
                    )
                })?;
            config.model_options.parameters.extend(additional);
        }
        if slm {
            config.recovery = mue_core::RecoveryPolicy::for_slm();
            config.run_limits = mue_control::RunLimits::for_slm();
        }
        config.recovery = apply_policy(config.recovery, file.recovery)?;
        config.run_limits = apply_policy(config.run_limits, file.run_limits)?;
        macro_rules! number {
            ($name:literal, $target:expr) => {
                if let Some(value) = env.get(&[$name]) {
                    $target = value.parse().map_err(|_| {
                        Error::new(
                            "invalid_config",
                            concat!($name, " must be a nonnegative integer"),
                        )
                    })?;
                }
            };
        }
        if let Some(value) = env.get(&["MUE_RETRIES"]) {
            let retries: u32 = value
                .parse()
                .map_err(|_| Error::new("retry_config", "MUE_RETRIES must be 0..100"))?;
            config.recovery.retry.max_attempts = retries
                .checked_add(1)
                .ok_or_else(|| Error::new("retry_config", "retry count overflow"))?;
        }
        number!("MUE_RETRY_DELAY_MS", config.recovery.retry.initial_delay_ms);
        number!("MUE_RETRY_INCREMENT_MS", config.recovery.retry.increment_ms);
        number!("MUE_RETRY_MAX_DELAY_MS", config.recovery.retry.max_delay_ms);
        number!("MUE_LIMIT_RETRIES", config.recovery.max_step_extensions);
        number!("MUE_STEP_INCREMENT", config.recovery.step_increment);
        number!(
            "MUE_FINALIZATION_REQUESTS",
            config.run_limits.finalization_requests
        );
        number!(
            "MUE_FINALIZATION_TOKENS",
            config.run_limits.finalization_tokens
        );
        number!(
            "MUE_CHILD_MAX_REQUESTS",
            config.run_limits.child_max_requests
        );
        number!("MUE_MAX_CHILDREN", config.run_limits.max_children_per_agent);
        number!("MUE_NO_PROGRESS_LIMIT", config.run_limits.no_progress_limit);
        config.recovery.validate(1)?;
        config.run_limits.validate()?;
        let request_timeout = env
            .get(&["MUE_REQUEST_TIMEOUT_SECONDS"])
            .map(|v| {
                v.parse::<u64>()
                    .map_err(|_| Error::new("invalid_config", "invalid request timeout"))
            })
            .transpose()?
            .or(file.request_timeout_seconds)
            .unwrap_or(120);
        let idle_timeout = env
            .get(&["MUE_IDLE_TIMEOUT_SECONDS"])
            .map(|v| {
                v.parse::<u64>()
                    .map_err(|_| Error::new("invalid_config", "invalid idle timeout"))
            })
            .transpose()?
            .or(file.idle_timeout_seconds)
            .unwrap_or(45);
        if !(1..=86400).contains(&request_timeout) || !(1..=86400).contains(&idle_timeout) {
            return Err(Error::new(
                "invalid_config",
                "provider timeouts must be in 1..86400 seconds",
            ));
        }
        config.request_timeout = Duration::from_secs(request_timeout);
        config.idle_timeout = Duration::from_secs(idle_timeout);
        config.model_options.validate(1)?;
        let output_field = env
            .get(&["CE_OUTPUT_LIMIT_FIELD"])
            .or(file.output_limit_field);
        if let Some(field) = output_field {
            if api != Api::ChatCompletions
                || !matches!(field.as_str(), "max_tokens" | "max_completion_tokens")
            {
                return Err(Error::new(
                    "invalid_config",
                    "output_limit_field is only max_tokens or max_completion_tokens for Chat Completions",
                ));
            }
            config.output_limit_field = field;
        }
        let temperature = env
            .get(&["CE_TEMPERATURE"])
            .map(|value| {
                value
                    .parse::<f64>()
                    .map_err(|_| Error::new("invalid_config", "MUE_TEMPERATURE must be a number"))
            })
            .transpose()?
            .or(file.temperature);
        if let Some(temperature) = temperature {
            if !temperature.is_finite() || !(0.0..=2.0).contains(&temperature) {
                return Err(Error::new(
                    "invalid_config",
                    "MUE_TEMPERATURE must be between 0 and 2",
                ));
            }
            config.temperature = Some(temperature);
        }
        Ok(config)
    }

    pub fn new(base: &str, api_key: String, model: String) -> Result<Self> {
        let (endpoint, api) = endpoint(base, None)?;
        if model.trim().is_empty() || model.len() > 1024 || model.chars().any(char::is_control) {
            return Err(Error::new("invalid_model", "invalid model identifier"));
        }
        if api_key.chars().any(char::is_control) {
            return Err(Error::new(
                "invalid_credential",
                "credential contains control characters",
            ));
        }
        Ok(Self {
            endpoint,
            model,
            model_options: ModelOptions {
                api,
                ..ModelOptions::default()
            },
            request_timeout: Duration::from_secs(120),
            idle_timeout: Duration::from_secs(45),
            output_limit_field: "max_completion_tokens".into(),
            temperature: None,
            recovery: mue_core::RecoveryPolicy::default(),
            run_limits: mue_control::RunLimits::default(),
            api_key,
        })
    }

    pub(crate) fn authorize(&self, request: reqwest::RequestBuilder) -> reqwest::RequestBuilder {
        if self.api_key.is_empty() {
            request
        } else {
            request.bearer_auth(&self.api_key)
        }
    }

    pub(crate) fn validate(&self) -> Result<()> {
        let (normalized, _) = endpoint(self.endpoint.as_str(), Some(self.model_options.api))?;
        if normalized != self.endpoint {
            return Err(Error::new(
                "invalid_endpoint",
                "transport requires a full Chat Completions, Responses or Ollama chat endpoint",
            ));
        }
        if !matches!(
            self.output_limit_field.as_str(),
            "max_tokens" | "max_completion_tokens"
        ) {
            return Err(Error::new(
                "invalid_config",
                "invalid chat output limit field",
            ));
        }
        self.model_options.validate(1)
    }
}

#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct ModelFile {
    base_url: Option<String>,
    api_key: Option<String>,
    #[serde(alias = "model_id")]
    model: Option<String>,
    api: Option<Api>,
    context_window: Option<u32>,
    reasoning: Option<ReasoningConfig>,
    output_limit_field: Option<String>,
    temperature: Option<f64>,
    #[serde(default)]
    parameters: BTreeMap<String, serde_json::Value>,
    recovery: Option<serde_json::Value>,
    run_limits: Option<serde_json::Value>,
    request_timeout_seconds: Option<u64>,
    idle_timeout_seconds: Option<u64>,
}

// A partial profile (including a partial `recovery.retry`) overrides only the
// supplied keys. Deserializing directly would fill the rest with non-SLM limits.
fn apply_policy<T: serde::Serialize + serde::de::DeserializeOwned>(
    defaults: T,
    settings: Option<serde_json::Value>,
) -> Result<T> {
    use serde_json::Value;

    fn fill_defaults(target: &mut Value, defaults: Value) {
        if let (Value::Object(target), Value::Object(defaults)) = (target, defaults) {
            for (key, value) in defaults {
                if let Some(setting) = target.get_mut(&key) {
                    fill_defaults(setting, value);
                } else {
                    target.insert(key, value);
                }
            }
        }
    }

    let Some(mut settings) = settings else {
        return Ok(defaults);
    };
    let invalid = |_| Error::new("model_config", "invalid recovery or run_limits settings");
    fill_defaults(
        &mut settings,
        serde_json::to_value(defaults).map_err(invalid)?,
    );
    serde_json::from_value(settings).map_err(invalid)
}

impl ModelFile {
    fn load(path: &Path) -> Result<Self> {
        let mut bytes = Vec::new();
        std::fs::File::open(path)
            .map_err(|_| Error::new("model_config", "could not open model configuration"))?
            .take(65_537)
            .read_to_end(&mut bytes)
            .map_err(|_| Error::new("model_config", "could not read model configuration"))?;
        if bytes.len() > 65_536 {
            return Err(Error::new(
                "model_config",
                "model configuration exceeds 64 KiB",
            ));
        }
        serde_json::from_slice(&bytes).map_err(|_| {
            Error::new(
                "model_config",
                "invalid model configuration JSON or unknown settings",
            )
        })
    }
}

fn setting<T: serde::de::DeserializeOwned>(value: &str, message: &str) -> Result<T> {
    serde_json::from_value(serde_json::Value::String(value.to_owned()))
        .map_err(|_| Error::new("invalid_config", message))
}

fn endpoint(base: &str, selected: Option<Api>) -> Result<(Url, Api)> {
    let mut endpoint = Url::parse(base)
        .map_err(|_| Error::new("invalid_endpoint", "model endpoint must be an absolute URL"))?;
    let loopback = is_loopback(&endpoint);
    if !endpoint.username().is_empty()
        || endpoint.password().is_some()
        || endpoint.query().is_some()
        || endpoint.fragment().is_some()
        || endpoint.host_str().is_none()
        || !(endpoint.scheme() == "https" || endpoint.scheme() == "http" && loopback)
    {
        return Err(Error::new(
            "invalid_endpoint",
            "use HTTPS, or loopback HTTP, without URL credentials, query, or fragment",
        ));
    }
    let path = endpoint.path().trim_end_matches('/');
    let detected = if path.ends_with("/chat/completions") {
        Some(Api::ChatCompletions)
    } else if path.ends_with("/responses") {
        Some(Api::Responses)
    } else if path.ends_with("/api/chat") {
        Some(Api::Ollama)
    } else {
        None
    };
    if detected.zip(selected).is_some_and(|(a, b)| a != b) {
        return Err(Error::new(
            "invalid_endpoint",
            "selected API conflicts with the endpoint URL",
        ));
    }
    if detected.is_none()
        && (path.ends_with("/messages")
            || path.ends_with("/completions")
            || path.ends_with("/responses/compact")
            || path.ends_with("/generate"))
    {
        return Err(Error::new(
            "invalid_endpoint",
            "only Chat Completions, Responses and Ollama chat endpoints are supported",
        ));
    }
    let api = selected.or(detected).unwrap_or_default();
    let suffix = match api {
        Api::ChatCompletions => "/chat/completions",
        Api::Responses => "/responses",
        Api::Ollama if path.ends_with("/v1") => {
            return Err(Error::new(
                "invalid_endpoint",
                "use the Ollama server root or /api/chat as the native endpoint",
            ));
        }
        Api::Ollama if path.ends_with("/api") => "/chat",
        Api::Ollama => "/api/chat",
    };
    let path = if detected.is_some() {
        path.to_owned()
    } else {
        format!("{path}{suffix}")
    };
    endpoint.set_path(&path);
    Ok((endpoint, api))
}

pub(crate) fn is_loopback(url: &Url) -> bool {
    matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn new_aliases_and_cli_overrides_win_over_legacy_configuration() {
        let mut env = Environment {
            values: BTreeMap::from([
                ("CE_MODEL".into(), "legacy".into()),
                ("MUE_MODEL_ID".into(), "renamed".into()),
                ("MUE_CONTEXT_WINDOW".into(), "32768".into()),
            ]),
        };
        assert_eq!(
            ProviderConfig::from_environment(&env).unwrap().model,
            "renamed"
        );
        env.override_value("CE_MODEL", Some("cli".into()));
        assert_eq!(ProviderConfig::from_environment(&env).unwrap().model, "cli");
    }

    #[test]
    fn endpoint_path_is_normalized_without_redirects_or_credentials() {
        let config = ProviderConfig::new(
            "https://example.test/v1/",
            "secret-value".into(),
            "m".into(),
        )
        .unwrap();
        assert_eq!(
            config.endpoint.as_str(),
            "https://example.test/v1/chat/completions"
        );
        assert!(!format!("{config:?}").contains("secret-value"));
        assert!(ProviderConfig::new("http://example.test/v1", String::new(), "m".into()).is_err());
        assert!(
            ProviderConfig::new(
                "https://user:pass@example.test/v1",
                String::new(),
                "m".into()
            )
            .is_err()
        );
        assert!(
            ProviderConfig::new("https://example.test/v1?key=x", String::new(), "m".into())
                .is_err()
        );
    }

    #[test]
    fn api_selection_never_constructs_nested_or_other_protocol_endpoints() {
        assert_eq!(
            endpoint("https://example.test/v1/responses/", None)
                .unwrap()
                .0
                .as_str(),
            "https://example.test/v1/responses"
        );
        assert_eq!(
            endpoint("https://example.test/v1", Some(Api::Responses))
                .unwrap()
                .0
                .as_str(),
            "https://example.test/v1/responses"
        );
        assert!(
            endpoint(
                "https://example.test/v1/responses",
                Some(Api::ChatCompletions)
            )
            .is_err()
        );
        for url in [
            "https://example.test/v1/messages",
            "https://example.test/v1/completions",
            "https://example.test/v1/responses/compact",
            "https://example.test/generate",
        ] {
            assert!(endpoint(url, None).is_err());
        }
    }

    #[test]
    fn native_ollama_endpoint_inference_and_slm_overrides_are_explicit() {
        for base in [
            "http://localhost:11434",
            "http://localhost:11434/api/",
            "http://localhost:11434/api/chat/",
        ] {
            assert_eq!(
                endpoint(base, Some(Api::Ollama)).unwrap().0.as_str(),
                "http://localhost:11434/api/chat"
            );
        }
        assert_eq!(
            endpoint("http://[::1]:11434/api/chat", None).unwrap().1,
            Api::Ollama
        );
        assert!(endpoint("http://localhost:11434/v1", Some(Api::Ollama)).is_err());
        assert!(endpoint("http://localhost:11434/api/chat", Some(Api::Responses)).is_err());
        let mut env = Environment::default();
        for (key, value) in [
            ("MUE_MODEL", "fixture"),
            ("MUE_API", "ollama"),
            ("MUE_CONTEXT_WINDOW", "4096"),
            ("LLM_API_KEY", "unrelated"),
            ("OPENAI_BASE_URL", "https://example.test/v1"),
            ("OPENAI_API_KEY", "unrelated"),
        ] {
            env.override_value(key, Some(value.into()));
        }
        let cfg = ProviderConfig::from_sources_with_slm(&env, None, true).unwrap();
        assert!(cfg.model_options.slm && cfg.api_key.is_empty());
        assert_eq!(cfg.endpoint.as_str(), "http://127.0.0.1:11434/api/chat");
        assert_eq!(cfg.recovery.retry.max_attempts, 2);
        assert_eq!(cfg.recovery.max_step_extensions, 0);
        assert_eq!(cfg.run_limits.max_models, 1);
        env.override_value("MUE_RETRIES", Some("4".into()));
        env.override_value("MUE_FINALIZATION_REQUESTS", Some("3".into()));
        env.override_value("CE_API_KEY", Some("explicit".into()));
        let cfg = ProviderConfig::from_sources_with_slm(&env, None, true).unwrap();
        assert_eq!(cfg.api_key, "explicit");
        assert_eq!(cfg.run_limits.finalization_requests, 3);
        assert_eq!(cfg.recovery.retry.max_attempts, 5);
    }

    #[test]
    fn model_file_merges_explicit_overrides_and_never_debugs_credentials() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("model.json");
        std::fs::write(
            &path,
            br#"{
            "base_url":"https://example.test/v1", "api":"responses", "model_id":"saved",
            "api_key":"file-secret", "context_window":64000,
            "reasoning":{"effort":"low","summary":"auto","mode":"standard","context":"current_turn"}
        }"#,
        )
        .unwrap();
        let env = Environment {
            values: BTreeMap::from([
                ("CE_MODEL".into(), "chosen".into()),
                ("CE_API_KEY".into(), "env-secret".into()),
                ("CE_CONTEXT_WINDOW".into(), "128000".into()),
                ("CE_REASONING".into(), "high".into()),
            ]),
        };
        let config = ProviderConfig::from_sources(&env, Some(&path)).unwrap();
        assert_eq!(config.model, "chosen");
        assert_eq!(config.api_key, "env-secret");
        assert_eq!(config.model_options.context_window, 128000);
        assert_eq!(
            config.model_options.reasoning.unwrap().effort,
            Some(mue_core::ReasoningEffort::High)
        );
        let config = ProviderConfig::from_sources(&env, Some(&path)).unwrap();
        assert!(!format!("{config:?}").contains("secret"));
    }

    #[test]
    fn missing_context_and_cross_protocol_reasoning_fail_before_http() {
        let mut env = Environment {
            values: BTreeMap::from([("CE_MODEL".into(), "m".into())]),
        };
        assert_eq!(
            ProviderConfig::from_environment(&env).unwrap_err().code,
            "context_window_required"
        );
        env.override_value("CE_CONTEXT_WINDOW", Some("32768".into()));
        env.override_value("CE_API", Some("messages".into()));
        assert!(ProviderConfig::from_environment(&env).is_err());
        env.override_value("CE_API", Some("chat_completions".into()));
        env.override_value("CE_REASONING_SUMMARY", Some("auto".into()));
        assert_eq!(
            ProviderConfig::from_environment(&env).unwrap_err().code,
            "invalid_reasoning"
        );
        env.override_value("CE_API", Some("responses".into()));
        assert!(ProviderConfig::from_environment(&env).is_ok());
        env.override_value("CE_THINKING", Some("enabled".into()));
        assert_eq!(
            ProviderConfig::from_environment(&env).unwrap_err().code,
            "invalid_reasoning"
        );
    }

    #[test]
    fn partial_profiles_retain_unset_slm_defaults_and_validate_unknown_fields() {
        let directory = tempfile::tempdir().unwrap();
        let file = directory.path().join("model.json");
        let mut profile = serde_json::json!({
            "api":"ollama", "model":"local", "context_window":4096,
            "recovery":{"retry":{"increment_ms":200}},
            "run_limits":{"max_agents":2}
        });
        std::fs::write(&file, profile.to_string()).unwrap();
        let load =
            |slm| ProviderConfig::from_sources_with_slm(&Environment::default(), Some(&file), slm);
        let cfg = load(true).unwrap();
        assert_eq!(cfg.recovery.retry.increment_ms, 200);
        assert_eq!(cfg.recovery.retry.initial_delay_ms, 500);
        assert_eq!(cfg.recovery.max_step_extensions, 0);
        assert_eq!(cfg.run_limits.max_agents, 2);
        assert_eq!(cfg.run_limits.max_models, 1);
        assert_eq!(load(false).unwrap().run_limits.max_models, 4);
        profile["recovery"]["retry"]["unexpected"] = serde_json::json!(0);
        std::fs::write(&file, profile.to_string()).unwrap();
        assert_eq!(load(true).unwrap_err().code, "model_config");
    }

    #[test]
    fn custom_parameters_and_recovery_profile_are_validated_and_overridable() {
        let directory = tempfile::tempdir().unwrap();
        let file = directory.path().join("model.json");
        std::fs::write(&file, r#"{
            "model":"fixture","context_window":32768,
            "parameters":{"top_p":0.5,"seed":42},
            "recovery":{"retry":{"max_attempts":4,"initial_delay_ms":100,"increment_ms":50,"max_delay_ms":1000}},
            "run_limits":{"finalization_requests":4}
        }"#).unwrap();
        let mut env = Environment {
            values: BTreeMap::from([
                ("MUE_RETRIES".into(), "5".into()),
                ("MUE_RETRY_DELAY_MS".into(), "10000".into()),
                ("MUE_RETRY_MAX_DELAY_MS".into(), "30000".into()),
                ("MUE_MODEL_PARAMETERS".into(), r#"{"top_p":0.8}"#.into()),
            ]),
        };
        let cfg = ProviderConfig::from_sources(&env, Some(&file)).unwrap();
        assert_eq!(cfg.recovery.retry.max_attempts, 6);
        assert_eq!(cfg.recovery.retry.initial_delay_ms, 10000);
        assert_eq!(
            cfg.model_options.parameters["top_p"],
            serde_json::json!(0.8)
        );
        assert_eq!(cfg.model_options.parameters["seed"], 42);
        assert_eq!(cfg.run_limits.finalization_requests, 4);
        env.override_value("MUE_MODEL_PARAMETERS", Some(r#"{"stream":false}"#.into()));
        assert_eq!(
            ProviderConfig::from_sources(&env, Some(&file))
                .unwrap_err()
                .code,
            "model_parameters"
        );
    }
}
