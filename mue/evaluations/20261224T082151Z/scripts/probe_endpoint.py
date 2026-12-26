"""Read-only authenticated model-list probe; never print or persist credentials."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from preflight_config import NAMES, get, read_selected_env, safe_model, safe_url, summarize


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main() -> None:
    values = read_selected_env()
    # Respect μe's environment precedence for the diagnostic; the comparison
    # with file-only configuration is recorded by preflight_config.py.
    values.update({k: v for k, v in os.environ.items() if k in NAMES})
    info = summarize(values)
    model = get(values, ["CE_MODEL", "CE_MODEL_ID", "LLM_MODEL_ID", "LLM_MODEL", "OPENAI_MODEL"])
    api = info["api"]
    base = get(values, ["CE_BASE_URL", "LLM_BASE_URL"])
    if not base and api != "ollama":
        base = get(values, ["OPENAI_BASE_URL"])
    base = base or ("http://127.0.0.1:11434" if api == "ollama" else "https://api.openai.com/v1")
    key_names = (["CE_API_KEY"] if api == "ollama" else [
        "CE_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY", "AZURE_OPENAI_API_KEY"
    ])
    key = get(values, key_names)
    parts = urlsplit(base)
    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "configured_model": safe_model(model),
        "sanitized_base_url": safe_url(base),
        "probe": "authenticated GET model list",
        "http_status": None,
        "endpoint_reachable": False,
        "configured_identifier_listed": None,
        "actual_weights_or_revision_verified": False,
    }
    if (parts.username or parts.password or parts.query or parts.fragment
            or parts.scheme not in {"http", "https"} or not parts.hostname):
        result["error_kind"] = "invalid_or_credential_bearing_url"
    else:
        path = parts.path.rstrip("/")
        if api == "ollama":
            path = path.removesuffix("/api/chat").removesuffix("/api") + "/api/tags"
        else:
            path = path.removesuffix("/chat/completions").removesuffix("/responses") + "/models"
        url = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = "Bearer " + key
        try:
            with build_opener(NoRedirect).open(Request(url, headers=headers), timeout=15) as response:
                result["http_status"] = response.status
                result["endpoint_reachable"] = True
                body = response.read(2_000_001)
                if len(body) > 2_000_000:
                    result["error_kind"] = "model_list_too_large"
                else:
                    parsed = json.loads(body)
                    entries = parsed.get("models" if api == "ollama" else "data", [])
                    if isinstance(entries, list):
                        ids = [item.get("name" if api == "ollama" else "id")
                               for item in entries if isinstance(item, dict)]
                        result["configured_identifier_listed"] = model in ids
                        result["model_list_parsed"] = True
                        match = next((item for item in entries if isinstance(item, dict)
                                      and item.get("name" if api == "ollama" else "id") == model), None)
                        if match:
                            metadata = {}
                            for name in ("id", "name", "object", "owned_by", "root", "parent"):
                                value = match.get(name)
                                if isinstance(value, str):
                                    metadata[name] = safe_model(value)
                            for name in ("created", "context_length", "max_model_len"):
                                value = match.get(name)
                                if isinstance(value, int) and not isinstance(value, bool):
                                    metadata[name] = value
                            result["public_model_metadata"] = metadata
                    else:
                        result["model_list_parsed"] = False
        except HTTPError as exc:
            result["http_status"] = exc.code
            result["endpoint_reachable"] = True
            result["error_kind"] = "http_error"
        except (URLError, TimeoutError, OSError) as exc:
            # The exception text can include private URLs; keep only its type.
            result["error_kind"] = type(exc).__name__
        except (ValueError, AttributeError):
            result["error_kind"] = "invalid_json_model_list"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out = Path(__file__).resolve().parents[1] / f"endpoint_probe_{stamp}.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
