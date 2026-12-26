"""Run one local, non-benchmark μe tool/meter/resource diagnostic.

This does not stand in for an isolated Harbor trial. The model, endpoint,
credentials, reasoning settings and agent implementation come from the
original environment file and checkout; only the endpoint is routed through
the loopback metering proxy. The diagnostic restricts tools to calculate.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from aiohttp import web

from meter import Meter, identifier
from preflight_config import NAMES, get, read_selected_env, summarize

EVAL = Path(__file__).resolve().parents[1]
MUE = Path(__file__).resolve().parents[3]
TEMP = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"
EXE = TEMP / f"mue-build-{EVAL.name}" / "release" / "mue.exe"
TRIAL_ID = "diagnostic-model-tool-01"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def upstream_chat(values: dict[str, str]) -> str:
    api = summarize(values)["api"]
    if api != "chat_completions":
        raise ValueError("this diagnostic proxy is configured only for Chat Completions")
    base = get(values, ["CE_BASE_URL", "LLM_BASE_URL"]) or get(values, ["OPENAI_BASE_URL"])
    base = base or "https://api.openai.com/v1"
    parsed = urlsplit(base)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("credential-bearing or query-bearing endpoint is not supported")
    path = parsed.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def set_phase(path: Path, phase: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"phase": phase, "timestamp_utc": utc_now()}), encoding="utf-8")
    os.replace(tmp, path)


def safe_event(event: dict, secret: str) -> dict | None:
    kind = event.get("type")
    if kind in {"text_delta", "reasoning_delta"}:
        return None
    if kind == "turn_end":
        result = event.get("result") if isinstance(event.get("result"), dict) else {}
        text = result.get("text", "")
        answer = text if isinstance(text, str) else ""
        return {
            "type": kind,
            "result": {k: result.get(k) for k in (
                "stop_reason", "usage", "model_steps", "tool_calls", "compactions"
            )},
            "answer_contains_expected": bool(re.search(r"(?<!\d)139\.65(?!\d)", answer)),
            "answer_bytes": len(answer.encode("utf-8")),
        }
    if kind in {"turn_start", "model_start", "request_metadata", "tool_start", "tool_end",
                "model_retry", "text_reset", "context_window", "compaction_start", "compaction_end"}:
        output = {"type": kind}
        for key in ("resumed", "step", "request_bytes", "message_count", "system_bytes",
                    "max_output_tokens", "attempt", "delay_ms", "is_error", "omitted_messages",
                    "from_message", "through_message", "summary_bytes"):
            if key in event and isinstance(event[key], (int, bool)):
                output[key] = event[key]
        for key in ("id", "name"):
            if key in event:
                output[key] = identifier(event[key], secret)
        if isinstance(event.get("tool_names"), list):
            output["tool_names"] = [identifier(x, secret) for x in event["tool_names"]]
        return output
    # Notices can contain arbitrary external content; the type alone is safe.
    return {"type": "notice_redacted"} if kind == "notice" else None


async def main() -> None:
    if not EXE.is_file():
        raise SystemExit("isolated release executable not found; build it first")
    values = read_selected_env()
    config = summarize(values)
    if not config["model_identifier"] or not config["credential_configured"]:
        raise SystemExit("model or credential is not configured")
    upstream = upstream_chat(values)
    secret = get(values, ["CE_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY", "AZURE_OPENAI_API_KEY"]) or ""
    workspace = Path(tempfile.mkdtemp(prefix="mue-diagnostic-", dir=TEMP))
    log_dir = EVAL / "task_logs" / TRIAL_ID
    log_dir.mkdir(parents=True, exist_ok=True)
    events_path = log_dir / "events.jsonl"
    phase_path = log_dir / "phase.json"
    stop_path = log_dir / "monitor.stop"
    metrics_path = EVAL / "resource_metrics.csv"
    call_path = EVAL / "model_calls.jsonl"
    if any(p.exists() for p in (events_path, stop_path)):
        raise SystemExit("diagnostic already exists; use a new evaluation directory")
    set_phase(phase_path, "startup")
    start_time = time.monotonic()
    started_utc = utc_now()
    trial = {"benchmark": "diagnostic", "task_id": TRIAL_ID, "attempt": 1}
    async with Meter(upstream, call_path, trial) as meter:
        runner = web.AppRunner(meter.application(), access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        # Supplying a full endpoint causes μe to infer the same Chat API path.
        proxy_endpoint = f"http://127.0.0.1:{port}{urlsplit(upstream).path}"
        command = [
            str(EXE), "ask", "--env-file", str(MUE / ".env"), "--base-url", proxy_endpoint,
            "--workspace", str(workspace), "--ephemeral", "--tools", "calculate", "--events",
            "Use the calculate tool to compute 19.95 * 7. Return the number.",
        ]
        # Prevent inherited config aliases from overriding the specified file.
        env = {k: v for k, v in os.environ.items()
               if k not in NAMES and not k.startswith(("MUE_", "CE_", "LLM_", "OPENAI_"))}
        agent_started = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            *command, cwd=str(workspace), env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        monitor_error = (log_dir / "monitor-stderr.txt").open("w", encoding="utf-8")
        monitor = subprocess.Popen([
            sys.executable, str(EVAL / "scripts" / "resource_monitor.py"),
            "--pid", str(proc.pid), "--output", str(metrics_path),
            "--phase-file", str(phase_path), "--stop-file", str(stop_path),
            "--trial-id", TRIAL_ID, "--scope", "diagnostic", "--gpu",
        ], cwd=str(workspace), stdout=subprocess.DEVNULL, stderr=monitor_error,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        event_counts: dict[str, int] = {}
        final = None
        tool_starts: dict[str, float] = {}
        tool_seconds = 0.0
        first_model_event = None
        text_delta_bytes = 0
        reasoning_delta_bytes = 0
        tool_failures = 0

        async def read_events():
            nonlocal final, tool_seconds, first_model_event, text_delta_bytes, reasoning_delta_bytes, tool_failures
            assert proc.stdout is not None
            with events_path.open("a", encoding="utf-8", newline="\n") as log:
                while line := await proc.stdout.readline():
                    now = time.monotonic()
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        log.write(json.dumps({"timestamp_utc": utc_now(), "type": "unparseable_event"}) + "\n")
                        log.flush()
                        continue
                    if not isinstance(event, dict):
                        continue
                    kind = event.get("type", "unknown")
                    event_counts[kind] = event_counts.get(kind, 0) + 1
                    if kind == "text_delta":
                        text_delta_bytes += len(str(event.get("delta", "")).encode("utf-8"))
                    elif kind == "reasoning_delta":
                        reasoning_delta_bytes += len(str(event.get("delta", "")).encode("utf-8"))
                    elif kind == "model_start":
                        if first_model_event is None:
                            first_model_event = now - start_time
                        set_phase(phase_path, "model_or_transition")
                    elif kind == "tool_start":
                        tool_starts[str(event.get("id", ""))] = now
                        set_phase(phase_path, "tool")
                    elif kind == "tool_end":
                        tool_failures += int(bool(event.get("is_error")))
                        begin = tool_starts.pop(str(event.get("id", "")), None)
                        if begin is not None:
                            tool_seconds += now - begin
                        set_phase(phase_path, "between_calls")
                    elif kind == "turn_end":
                        set_phase(phase_path, "finished")
                    cleaned = safe_event(event, secret)
                    if cleaned:
                        cleaned["timestamp_utc"] = utc_now()
                        cleaned["elapsed_seconds"] = now - start_time
                        log.write(json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")) + "\n")
                        log.flush()
                        if kind == "turn_end":
                            final = cleaned

        async def read_errors():
            assert proc.stderr is not None
            return await proc.stderr.read()

        try:
            _, errors = await asyncio.gather(read_events(), read_errors())
            exit_code = await proc.wait()
            agent_ended = time.monotonic()
        finally:
            set_phase(phase_path, "finished")
            stop_path.write_text("stop\n", encoding="utf-8")
            try:
                await asyncio.to_thread(monitor.wait, 5)
            except subprocess.TimeoutExpired:
                monitor.terminate()
                await asyncio.to_thread(monitor.wait)
            monitor_error.close()
            await runner.cleanup()
    # Persist only an error code and byte count, not arbitrary provider output.
    error_text = errors.decode("utf-8", errors="replace")
    error_codes = re.findall(r"(?m)^([a-z][a-z0-9_]{1,63}):", error_text)
    calls = [json.loads(line) for line in call_path.read_text(encoding="utf-8").splitlines()] if call_path.exists() else []
    result = {
        "scope": "diagnostic_not_benchmark",
        "trial_id": TRIAL_ID,
        "started_utc": started_utc,
        "ended_utc": utc_now(),
        "wall_seconds_including_startup_and_monitor_shutdown": time.monotonic() - start_time,
        "agent_wall_seconds": agent_ended - agent_started,
        "model_identifier": config["model_identifier"],
        "executable_sha256": hashlib.sha256(EXE.read_bytes()).hexdigest(),
        "executable_version": "0.3.0",
        "prompt": "Use the calculate tool to compute 19.95 * 7. Return the number.",
        "tool_selection": ["calculate"],
        "ephemeral": True,
        "concurrency": 1,
        "exit_code": exit_code,
        "stderr_error_codes": error_codes,
        "stderr_bytes": len(errors),
        "monitor_exit_code": monitor.returncode,
        "sampler_source_sha256": hashlib.sha256(
            (EVAL / "scripts" / "resource_monitor.py").read_bytes()
        ).hexdigest(),
        "first_model_start_seconds": first_model_event,
        "tool_execution_seconds_observed": tool_seconds,
        "events": event_counts,
        "text_delta_bytes": text_delta_bytes,
        "reasoning_delta_bytes": reasoning_delta_bytes,
        "final_event": final,
        "model_call_records": len(calls),
        "successful_model_calls": sum(bool(c.get("request_succeeded")) for c in calls),
        "model_calls_with_complete_provider_usage": sum(bool(c.get("usage_complete")) for c in calls),
        "token_usage_complete": bool(calls) and all(c.get("usage_complete") for c in calls),
        "input_tokens_provider_reported": sum(c["input_tokens"] for c in calls) if calls and all(c.get("input_tokens") is not None for c in calls) else None,
        "output_tokens_provider_reported": sum(c["output_tokens"] for c in calls) if calls and all(c.get("output_tokens") is not None for c in calls) else None,
        "tool_call_observed": event_counts.get("tool_start", 0) > 0,
        "tool_calls_failed": tool_failures,
        "benchmark_verdict": None,
    }
    (log_dir / "diagnostic.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
