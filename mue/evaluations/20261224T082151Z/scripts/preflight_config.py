"""Inspect only the model configuration needed for this evaluation.

The environment file and process environment are read in memory. Credentials,
unknown variables, URL user-info, query strings and arbitrary parameter values
are never printed or saved. Nothing writes to the original environment file.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = ROOT / ".env"

NAMES = {
    "MUE_BASE_URL", "CE_BASE_URL", "LLM_BASE_URL", "OPENAI_BASE_URL",
    "MUE_API_KEY", "CE_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "MUE_MODEL", "MUE_MODEL_ID", "CE_MODEL", "CE_MODEL_ID", "LLM_MODEL_ID",
    "LLM_MODEL", "OPENAI_MODEL", "MUE_API", "CE_API", "LLM_API",
    "MUE_CONTEXT_WINDOW", "CE_CONTEXT_WINDOW", "LLM_CONTEXT_WINDOW",
    "MUE_REASONING", "CE_REASONING", "LLM_REASONING", "MUE_REASONING_SUMMARY",
    "MUE_REASONING_MODE", "MUE_REASONING_CONTEXT", "MUE_THINKING",
    "MUE_TEMPERATURE", "CE_TEMPERATURE", "MUE_OUTPUT_LIMIT_FIELD",
    "MUE_MODEL_PARAMETERS", "MUE_RETRIES", "MUE_RETRY_DELAY_MS",
    "MUE_RETRY_INCREMENT_MS", "MUE_RETRY_MAX_DELAY_MS", "MUE_LIMIT_RETRIES",
    "MUE_STEP_INCREMENT", "MUE_FINALIZATION_REQUESTS", "MUE_FINALIZATION_TOKENS",
    "MUE_CHILD_MAX_REQUESTS", "MUE_MAX_CHILDREN", "MUE_NO_PROGRESS_LIMIT",
    "MUE_REQUEST_TIMEOUT_SECONDS", "MUE_IDLE_TIMEOUT_SECONDS",
}


def read_selected_env(path: Path = ENV_FILE) -> dict[str, str]:
    selected: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if not match or match.group(1) not in NAMES:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        selected[match.group(1)] = value
    return selected


def get(values: dict[str, str], names: list[str]) -> str | None:
    # Matches mue_runtime::Environment::get alias precedence.
    for name in names:
        if name.startswith("CE_"):
            value = values.get("MUE_" + name[3:])
            if value:
                return value
    return next((values[n] for n in names if values.get(n)), None)


def safe_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if not host or not re.fullmatch(r"[A-Za-z0-9.:-]+", host):
            return "[invalid or redacted URL]"
        netloc = f"[{host}]" if ":" in host else host
        if parts.port:
            netloc += f":{parts.port}"
        safe_parts = {"api", "v1", "chat", "completions", "responses"}
        path_parts = parts.path.split("/")
        path = "/".join(p if not p or p in safe_parts else "[redacted]" for p in path_parts)
        return urlunsplit((parts.scheme, netloc, path, "", ""))
    except ValueError:
        return "[invalid or redacted URL]"


def safe_model(value: str | None) -> str | None:
    if value is None:
        return None
    return value if re.fullmatch(r"[A-Za-z0-9._:/@+\-]{1,256}", value) else "[redacted or invalid]"


def safe_parameters(value: str | None) -> dict | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
        if not isinstance(parsed, dict):
            return {"parse_status": "not an object"}
        result = {}
        for key, item in parsed.items():
            if key in {"temperature", "top_p", "top_k", "seed", "presence_penalty",
                       "frequency_penalty", "min_p", "repetition_penalty"} and (
                isinstance(item, (int, float)) and not isinstance(item, bool)
            ):
                result[key] = item
            else:
                # Report the presence of custom settings, never their values.
                result["other_parameter_count"] = result.get("other_parameter_count", 0) + 1
        return result
    except (ValueError, TypeError):
        return {"parse_status": "invalid JSON"}


def summarize(values: dict[str, str]) -> dict:
    api = get(values, ["CE_API", "LLM_API"])
    base = get(values, ["CE_BASE_URL", "LLM_BASE_URL"])
    if not base and api != "ollama":
        base = get(values, ["OPENAI_BASE_URL"])
    if not base:
        base = "http://127.0.0.1:11434" if api == "ollama" else "https://api.openai.com/v1"
    if not api:
        path = urlsplit(base).path.rstrip("/")
        api = ("responses" if path.endswith("/responses")
               else "ollama" if path.endswith("/api/chat")
               else "chat_completions")
    key_names = ["CE_API_KEY"] if api == "ollama" else [
        "CE_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY", "AZURE_OPENAI_API_KEY"
    ]
    runtime_names = sorted(
        n for n in NAMES
        if n.startswith("MUE_")
        and re.fullmatch(
            r"MUE_(?:RETRIES|RETRY_DELAY_MS|RETRY_INCREMENT_MS|RETRY_MAX_DELAY_MS|"
            r"LIMIT_RETRIES|STEP_INCREMENT|FINALIZATION_REQUESTS|FINALIZATION_TOKENS|"
            r"CHILD_MAX_REQUESTS|MAX_CHILDREN|NO_PROGRESS_LIMIT|REQUEST_TIMEOUT_SECONDS|"
            r"IDLE_TIMEOUT_SECONDS)", n
        )
    )
    numbers = {n: int(values[n]) for n in runtime_names
               if values.get(n, "").isdigit()}
    number = get(values, ["CE_CONTEXT_WINDOW", "LLM_CONTEXT_WINDOW"])
    temperature = get(values, ["CE_TEMPERATURE"])
    return {
        "model_identifier": safe_model(get(values, [
            "CE_MODEL", "CE_MODEL_ID", "LLM_MODEL_ID", "LLM_MODEL", "OPENAI_MODEL"
        ])),
        "base_url_sanitized": safe_url(base),
        "api": api if api in {"chat_completions", "responses", "ollama"} else "[invalid]",
        "context_window_tokens": int(number) if number and number.isdigit() else None,
        "reasoning_effort": (
            get(values, ["CE_REASONING", "LLM_REASONING"])
            if get(values, ["CE_REASONING", "LLM_REASONING"])
            in {"none", "minimal", "low", "medium", "high", "xhigh", "max", "default"}
            else None
        ),
        "reasoning_summary": values.get("MUE_REASONING_SUMMARY")
        if values.get("MUE_REASONING_SUMMARY") in {"auto", "concise", "detailed"} else None,
        "reasoning_mode": values.get("MUE_REASONING_MODE")
        if values.get("MUE_REASONING_MODE") in {"standard", "pro"} else None,
        "reasoning_context": values.get("MUE_REASONING_CONTEXT")
        if values.get("MUE_REASONING_CONTEXT") in {"auto", "current_turn", "all_turns"} else None,
        "thinking": values.get("MUE_THINKING")
        if values.get("MUE_THINKING") in {"enabled", "disabled"} else None,
        "temperature": float(temperature) if temperature and re.fullmatch(r"\d+(?:\.\d+)?", temperature) else None,
        "output_limit_field": get(values, ["CE_OUTPUT_LIMIT_FIELD"])
        if get(values, ["CE_OUTPUT_LIMIT_FIELD"]) in {"max_tokens", "max_completion_tokens"} else None,
        "model_parameters": safe_parameters(values.get("MUE_MODEL_PARAMETERS")),
        "runtime_overrides": numbers,
        "credential_configured": bool(get(values, key_names)),
    }


def main() -> None:
    file_values = read_selected_env()
    effective = {**file_values, **{k: v for k, v in os.environ.items() if k in NAMES}}
    print(json.dumps({
        "file_configuration": summarize(file_values),
        "normal_cli_effective_configuration": summarize(effective),
        "process_environment_overrides_present": sorted(
            k for k in NAMES if k in os.environ and k in file_values and os.environ[k] != file_values[k]
            and not any(secret in k for secret in ("KEY", "TOKEN", "PASSWORD"))
        ),
        "note": "Credential values and unrecognized configuration values are omitted.",
    }, indent=2))


if __name__ == "__main__":
    main()
