"""Experimental, body-preserving local metering proxy for diagnostic use.

It forwards request and response bytes without rewriting JSON or SSE frames.
Only numeric usage and non-secret metadata are persisted. This is not yet a
qualified Harbor integration: see report.md for limitations.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, web
from multidict import CIMultiDict

HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade", "host", "content-length",
}
MAX_FRAME = 4 * 1024 * 1024


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def identifier(value: Any, credential: str = "") -> str | None:
    if not isinstance(value, str) or len(value) > 256:
        return None
    if credential and credential in value:
        return None
    if re.match(r"(?i)^(?:sk-|hf_|bearer\s)", value):
        return None
    return value if re.fullmatch(r"[A-Za-z0-9._:/@+;=\-]+", value) else None


def nonnegative(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def first_number(*values: Any) -> int | None:
    for value in values:
        number = nonnegative(value)
        if number is not None:
            return number
    return None


def mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


class Observation:
    def __init__(self, started: float, request: dict, credential: str):
        self.started = started
        self.credential = credential
        self.requested_model = identifier(request.get("model"), credential)
        self.streamed = bool(request.get("stream"))
        self.request_max_output_tokens = first_number(
            request.get("max_completion_tokens"), request.get("max_tokens"),
            request.get("max_output_tokens"),
        )
        self.response_model = None
        self.response_id = None
        self.finish_reason = None
        self.error_in_stream = False
        self.done_marker = False
        self.first_token = None
        self.last_token = None
        self.generated_events = 0
        self.response_was_sse = False
        self.parse_errors = 0
        self.frame_overflow = False
        self.buffer = bytearray()
        self.usage: dict[str, Any] | None = None

    def _usage(self, usage: dict) -> None:
        # Copy only numeric categories. Cached/reasoning categories are subsets;
        # they must not be added again to input + output.
        input_details = mapping(usage.get("prompt_tokens_details") or usage.get("input_tokens_details"))
        output_details = mapping(usage.get("completion_tokens_details") or usage.get("output_tokens_details"))
        self.usage = {
            "input_tokens": first_number(usage.get("prompt_tokens"), usage.get("input_tokens")),
            "output_tokens": first_number(usage.get("completion_tokens"), usage.get("output_tokens")),
            "provider_total_tokens": nonnegative(usage.get("total_tokens")),
            "cached_input_tokens": first_number(input_details.get("cached_tokens"), usage.get("cached_input_tokens")),
            "cache_read_tokens": first_number(
                input_details.get("cached_tokens"), usage.get("cache_read_input_tokens"),
                usage.get("cache_read_tokens"),
            ),
            "cache_write_tokens": first_number(
                usage.get("cache_creation_input_tokens"), usage.get("cache_write_tokens"),
            ),
            "reasoning_tokens": first_number(
                output_details.get("reasoning_tokens"), usage.get("reasoning_tokens"),
            ),
            "other_output_tokens": {
                name: number for name in (
                    "audio_tokens", "accepted_prediction_tokens", "rejected_prediction_tokens"
                ) if (number := nonnegative(output_details.get(name))) is not None
            },
        }

    def _value(self, value: Any, now: float) -> None:
        if not isinstance(value, dict):
            self.parse_errors += 1
            return
        response = mapping(value.get("response"))
        self.response_model = identifier(value.get("model") or response.get("model"), self.credential) or self.response_model
        self.response_id = identifier(value.get("id") or response.get("id"), self.credential) or self.response_id
        usage = value.get("usage") or response.get("usage")
        if isinstance(usage, dict):
            self._usage(usage)
        kind = value.get("type", "")
        if value.get("error") is not None or kind in {"error", "response.failed", "response.incomplete"}:
            self.error_in_stream = True
        if kind in {"response.completed", "response.failed", "response.incomplete"}:
            self.done_marker = True
        generated = False
        choices = value.get("choices")
        if isinstance(choices, list):
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                reason = choice.get("finish_reason")
                if isinstance(reason, str):
                    self.finish_reason = identifier(reason)
                delta = mapping(choice.get("delta") or choice.get("message"))
                generated |= any(bool(delta.get(k)) for k in (
                    "content", "reasoning_content", "reasoning", "tool_calls", "function_call"
                ))
        if isinstance(kind, str) and kind.endswith(".delta"):
            generated |= bool(value.get("delta"))
        if generated:
            self.generated_events += 1
            if self.first_token is None:
                self.first_token = now
            self.last_token = now

    def _frame(self, frame: bytes, now: float) -> None:
        payload = b"\n".join(
            line[5:].lstrip(b" ") for line in frame.split(b"\n") if line.startswith(b"data:")
        )
        if not payload:
            return
        if payload.strip() == b"[DONE]":
            self.done_marker = True
            return
        try:
            self._value(json.loads(payload), now)
        except (ValueError, UnicodeDecodeError):
            self.parse_errors += 1

    def feed_sse(self, data: bytes, now: float) -> None:
        if self.frame_overflow:
            return
        self.buffer.extend(data)
        self.buffer = bytearray(self.buffer.replace(b"\r\n", b"\n"))
        while b"\n\n" in self.buffer:
            frame, _, rest = self.buffer.partition(b"\n\n")
            self.buffer = bytearray(rest)
            self._frame(frame, now)
        if len(self.buffer) > MAX_FRAME:
            self.frame_overflow = True
            self.buffer.clear()

    def finish_sse(self, now: float) -> None:
        if self.buffer and not self.frame_overflow:
            self._frame(bytes(self.buffer), now)
        self.buffer.clear()

    def json_response(self, data: bytes, now: float) -> None:
        try:
            self._value(json.loads(data), now)
        except (ValueError, UnicodeDecodeError):
            self.parse_errors += 1

    def fields(self, ended: float) -> dict[str, Any]:
        usage = self.usage or {
            "input_tokens": None, "output_tokens": None, "provider_total_tokens": None,
            "cached_input_tokens": None, "cache_read_tokens": None,
            "cache_write_tokens": None, "reasoning_tokens": None, "other_output_tokens": {},
        }
        inp, out = usage["input_tokens"], usage["output_tokens"]
        window = (self.last_token - self.first_token
                  if self.response_was_sse and self.first_token is not None and self.last_token is not None
                  and self.generated_events > 1 else None)
        if window is not None and window <= 0:
            window = None
        return {
            "model_identifier": self.requested_model,
            "response_model_identifier": self.response_model,
            "response_id": self.response_id,
            "request_streamed": self.streamed,
            "request_max_output_tokens": self.request_max_output_tokens,
            **usage,
            "total_tokens": inp + out if inp is not None and out is not None else None,
            "usage_source": "provider_reported" if self.usage is not None else "unavailable",
            "usage_complete": inp is not None and out is not None,
            "response_was_sse": self.response_was_sse,
            "ttft_seconds": (self.first_token - self.started)
            if self.response_was_sse and self.first_token is not None else None,
            "ttft_definition": "proxy request start to first observed generation-bearing event",
            "observed_generation_window_seconds": window,
            "generation_window_definition": "first to last observed generation-bearing event; excludes prefill, network affected",
            "observed_output_tokens_per_second": out / window if out is not None and window else None,
            "request_duration_seconds": ended - self.started,
            "finish_reason": self.finish_reason,
            "stream_done_marker": self.done_marker,
            "stream_error": self.error_in_stream,
            "usage_parse_errors": self.parse_errors,
            "usage_frame_overflow": self.frame_overflow,
            "retry_index": None,
            "retry_index_note": "not identifiable at the wire boundary; correlate native model_retry events",
        }


class Meter:
    def __init__(self, upstream_endpoint: str, records: Path, trial: dict[str, Any]):
        parts = urlsplit(upstream_endpoint)
        if parts.scheme not in {"http", "https"} or not parts.netloc or parts.query or parts.fragment:
            raise ValueError("invalid upstream endpoint")
        if parts.username or parts.password:
            raise ValueError("upstream URL must not contain credentials")
        self.upstream = upstream_endpoint
        self.path = parts.path
        self.records = records
        self.trial = trial
        self.session: ClientSession | None = None

    async def __aenter__(self):
        self.session = ClientSession(
            timeout=ClientTimeout(total=None), auto_decompress=False, trust_env=True,
            skip_auto_headers={"Accept", "Accept-Encoding", "User-Agent", "Content-Type"},
        )
        return self

    async def __aexit__(self, *exc):
        if self.session:
            await self.session.close()

    async def handle(self, request: web.Request) -> web.StreamResponse:
        started = time.monotonic()
        timestamp = utc_now()
        call_id = uuid.uuid4().hex
        status = None
        first_byte = None
        upstream_complete = False
        client_disconnected = False
        transport_error = None
        body = await request.read()
        try:
            parsed = json.loads(body)
            if not isinstance(parsed, dict):
                parsed = {}
        except (ValueError, UnicodeDecodeError):
            parsed = {}
        auth = request.headers.get("Authorization", "")
        credential = auth.removeprefix("Bearer ").strip()
        obs = Observation(started, parsed, credential)
        headers = CIMultiDict((k, v) for k, v in request.headers.items() if k.lower() not in HOP_HEADERS)
        sent: web.StreamResponse | None = None
        try:
            assert self.session is not None
            async with self.session.post(self.upstream, data=body, headers=headers, allow_redirects=False) as upstream:
                status = upstream.status
                downstream_headers = CIMultiDict(
                    (k, v) for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS
                )
                sent = web.StreamResponse(status=status, reason=upstream.reason, headers=downstream_headers)
                await sent.prepare(request)
                content_type = upstream.headers.get("content-type", "").lower()
                sse = "text/event-stream" in content_type
                obs.response_was_sse = sse
                is_json = "application/json" in content_type
                json_buffer = bytearray()
                async for chunk in upstream.content.iter_any():
                    now = time.monotonic()
                    if first_byte is None:
                        first_byte = now
                    if sse:
                        obs.feed_sse(chunk, now)
                    elif is_json and len(json_buffer) <= MAX_FRAME:
                        json_buffer.extend(chunk)
                    if not client_disconnected:
                        try:
                            await sent.write(chunk)
                        except (ConnectionError, RuntimeError):
                            client_disconnected = True
                            # Do not keep generating after the consumer has gone away.
                            # Usage may consequently be absent, which is recorded as such.
                            break
                else:
                    upstream_complete = True
                now = time.monotonic()
                if sse:
                    obs.finish_sse(now)
                elif is_json and len(json_buffer) <= MAX_FRAME:
                    obs.json_response(bytes(json_buffer), now)
                elif is_json:
                    obs.frame_overflow = True
                if not client_disconnected:
                    await sent.write_eof()
        except asyncio.CancelledError:
            transport_error = "cancelled"
            raise
        except Exception as exc:
            # Do not persist exception text: provider URLs or headers may contain secrets.
            transport_error = type(exc).__name__
            if request.transport is not None:
                request.transport.close()
        finally:
            ended = time.monotonic()
            fields = obs.fields(ended)
            record = {
                **self.trial,
                "request_id": call_id,
                "timestamp_utc": timestamp,
                "completed_utc": utc_now(),
                "http_status": status,
                "http_success": status is not None and 200 <= status < 300,
                "upstream_complete": upstream_complete,
                "client_disconnected": client_disconnected,
                "transport_error_kind": transport_error,
                "time_to_first_byte_seconds": first_byte - started if first_byte is not None else None,
                **fields,
            }
            record["request_succeeded"] = bool(
                record["http_success"] and upstream_complete and not client_disconnected
                and not fields["stream_error"]
                and (not fields["request_streamed"] or fields["stream_done_marker"]
                     or fields["finish_reason"] is not None)
            )
            self.records.parent.mkdir(parents=True, exist_ok=True)
            with self.records.open("a", encoding="utf-8", newline="\n") as output:
                output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                output.flush()
        return sent if sent is not None else web.Response(status=502)

    def application(self) -> web.Application:
        app = web.Application(client_max_size=64 * 1024 * 1024)
        app.router.add_post(self.path, self.handle)
        return app
