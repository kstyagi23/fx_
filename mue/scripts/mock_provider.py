"""Deterministic, loopback-only model fixtures for tests and benchmarks."""

import contextlib
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from model_fixtures import handle as handle_model_fixture


NUMBERS = [3, 8, 13, 21, 34]
EXPECTED = {"sum": 79, "count": 5}


class Scenario:
    def __init__(self, mode="tools"):
        self.mode = mode
        self.requests = []
        self.errors = []
        self.started = threading.Event()
        self.disconnected = threading.Event()
        self.release = threading.Event()
        self.tool_started = threading.Event()
        self.tool_pids = []
        self.lock = threading.Lock()
        self.state = {}


def response(text="", calls=None, finish=None):
    calls = calls or []
    return {
        "id": "fixture-response",
        "object": "chat.completion.chunk",
        "choices": [{
            "index": 0,
            "delta": {"role": "assistant", "content": text, "tool_calls": calls},
            "finish_reason": finish or ("tool_calls" if calls else "stop"),
        }],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10},
    }


def call(name, args, identity="fixture-call", index=0):
    return {
        "index": index,
        "id": identity,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, separators=(",", ":"))},
    }


def handler_for(scenario):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size > 2 * 1024 * 1024:
                    self.send_error(413)
                    return
                request = json.loads(self.rfile.read(size))
                if self.path == "/tool-started":
                    scenario.tool_pids = request["pids"]
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    scenario.tool_started.set()
                    return
                with scenario.lock:
                    scenario.requests.append(request)
                    number = len(scenario.requests)
                local = scenario.mode.startswith("ollama-")
                expected_path = "/v1/responses" if scenario.mode.startswith("responses-") else "/v1/chat/completions"
                if self.path != ("/api/chat" if local else expected_path):
                    raise AssertionError("wrong endpoint path")
                if self.headers.get("Authorization") != (None if local else "Bearer fixture-key"):
                    raise AssertionError("wrong fixture authorization")
                if handle_model_fixture(self, scenario, request, number):
                    return
                if scenario.mode.startswith("git-flow"):
                    instruction = request["messages"][0]["content"]
                    if "Your agent ID is root," in instruction:
                        results = [m for m in request["messages"] if m["role"] == "tool"]
                        if not results:
                            self.sse([response(calls=[call("write_file", {"path": "result.txt", "content": "VERIFIED_CHANGE\n"}, "write")])])
                        elif "written_bytes" in results[-1]["content"]:
                            self.sse([response(calls=[call("milestone", {"summary": "Added the required result artifact."}, "checkpoint")])])
                        else:
                            assert "commit" in results[-1]["content"], results[-1]["content"]
                            self.sse([response("Implementation completed.")])
                    elif any("Review this frozen milestone" in str(m.get("content", "")) for m in request["messages"]):
                        self.sse([response(json.dumps({"commit": True, "message": "feat: add verified result artifact"}))])
                    else:
                        if scenario.mode == "git-flow-recover" and not scenario.state.get("held_final"):
                            scenario.state["held_final"] = True
                            self.send_response(200)
                            self.send_header("Content-Type", "text/event-stream")
                            self.send_header("Connection", "close")
                            self.end_headers()
                            self.wfile.write(b": deferred finisher held\n\n")
                            self.wfile.flush()
                            scenario.started.set()
                            self.connection.settimeout(15)
                            try:
                                if self.connection.recv(1) == b"":
                                    scenario.disconnected.set()
                            except (ConnectionResetError, ConnectionAbortedError):
                                scenario.disconnected.set()
                            self.close_connection = True
                        else:
                            self.sse([response("Added the result artifact and passed the required verification.")])
                    return
                if scenario.mode == "swarm":
                    results = [m for m in request["messages"] if m["role"] == "tool"]
                    if not results:
                        self.sse([response(calls=[call("agent_spawn", {"prompt": "Delegate down to the depth boundary."})])])
                    elif "delegation_depth" in results[-1]["content"]:
                        self.sse([response("DEPTH_OK")])
                    else:
                        value = json.loads(results[-1]["content"])
                        if "agent_id" in value:
                            self.sse([response(calls=[call("agent_wait", {"agents": [value["agent_id"]]}, "join")])])
                        else:
                            assert "results" in value
                            self.sse([response("SWARM_OK")])
                    return
                if scenario.mode == "auth":
                    self.fixed_error(401)
                    return
                if scenario.mode == "retry" and number == 1:
                    self.fixed_error(503)
                    return
                if scenario.mode in ("hold", "recover") and number == 1:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(b": fixture request held\n\n")
                    self.wfile.flush()
                    scenario.started.set()
                    self.connection.settimeout(15)
                    try:
                        if self.connection.recv(1) == b"":
                            scenario.disconnected.set()
                    except (ConnectionResetError, ConnectionAbortedError):
                        scenario.disconnected.set()
                    except socket.timeout:
                        scenario.errors.append("client did not close held transport")
                    self.close_connection = True
                    return
                if scenario.mode == "broken" and number == 1:
                    fragment = response(calls=[call("write_file", {"path": "must-not-exist.txt", "content": "bad"})])
                    fragment["choices"][0]["finish_reason"] = None
                    self.sse([fragment], done=False)
                    return
                if scenario.mode == "truncated" and number == 1:
                    self.sse([response(
                        calls=[call("write_file", {"path": "must-not-exist.txt", "content": "bad"})],
                        finish="length",
                    )])
                    return
                if scenario.mode in ("text", "retry", "recover", "broken", "truncated"):
                    self.sse([response("BASELINE_OK")])
                    return
                if scenario.mode == "unknown":
                    if number == 1:
                        self.sse([response(calls=[call("not_installed", {})])])
                    else:
                        if not any("Tool error:" in str(m.get("content", "")) for m in request["messages"]):
                            raise AssertionError("missing unknown-tool feedback")
                        self.sse([response("BASELINE_OK")])
                    return
                if scenario.mode == "extension":
                    results = [m for m in request["messages"] if m["role"] == "tool"]
                    self.sse([response("BASELINE_OK") if results else response(
                        calls=[call("sum_numbers", {"numbers": NUMBERS})]
                    )])
                    return
                if scenario.mode in ("skills", "mcp", "mcp-wait", "mcp-recover"):
                    results = [m for m in request["messages"] if m["role"] == "tool"]
                    if scenario.mode == "skills":
                        catalog = next(t for t in request["tools"] if t["function"]["name"] == "skill")
                        assert "Review fixture changes." in catalog["function"]["description"]
                        assert "SKILL_BODY_MARKER" not in catalog["function"]["description"]
                        if not results:
                            self.sse([response(calls=[call("skill", {"name": "review"}, "load-skill")])])
                        elif len(results) == 1:
                            assert "SKILL_BODY_MARKER" in results[0]["content"]
                            self.sse([response(calls=[call("skill_read", {
                                "name": "review", "path": "references/guide.md"}, "read-skill")])])
                        else:
                            assert "SKILL_RESOURCE_MARKER" in results[-1]["content"]
                            self.sse([response("SKILLS_OK")])
                    elif results:
                        assert "MCP_OK" in results[-1]["content"]
                        if scenario.mode == "mcp-recover":
                            self.send_response(200)
                            self.send_header("Content-Type", "text/event-stream")
                            self.send_header("Connection", "close")
                            self.end_headers()
                            self.wfile.write(b": MCP result saved; model request held\n\n")
                            self.wfile.flush()
                            scenario.started.set()
                            self.connection.settimeout(15)
                            try:
                                if self.connection.recv(1) == b"":
                                    scenario.disconnected.set()
                            except (ConnectionResetError, ConnectionAbortedError):
                                scenario.disconnected.set()
                            self.close_connection = True
                            return
                        self.sse([response("MCP_LOOP_OK")])
                    elif scenario.mode == "mcp-wait":
                        self.sse([response(calls=[call("mcp_fixture_wait", {}, "mcp-wait")])])
                    else:
                        self.sse([response(calls=[call("mcp_fixture_echo", {"message": "MCP_OK"}, "mcp-echo")])])
                    return
                if scenario.mode == "hold_tool":
                    self.sse([response(calls=[call("hold_tool", {})])])
                    return
                last_user = max(
                    (index for index, message in enumerate(request["messages"]) if message["role"] == "user"),
                    default=-1,
                )
                results = [m for m in request["messages"][last_user + 1:] if m["role"] == "tool"]
                if not results:
                    self.sse([response(
                        "Checking the inputs." if scenario.mode == "interim" else "",
                        calls=[call("read_file", {"path": "numbers.json"}, "read-1")],
                    )])
                elif len(results) == 1:
                    numbers = json.loads(results[0]["content"])
                    if numbers != NUMBERS:
                        raise AssertionError("read_file returned the wrong fixture data")
                    self.sse([response("Writing the result." if scenario.mode == "interim" else "", calls=[call(
                        "write_file",
                        {"path": "result.json", "content": json.dumps(EXPECTED, separators=(",", ":"))},
                        "write-1",
                    )])])
                else:
                    self.sse([response("BASELINE_OK")])
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                scenario.disconnected.set()
            except Exception as error:
                scenario.errors.append(type(error).__name__ + ": " + str(error))
                self.fixed_error(500)

        def fixed_error(self, status):
            body = b'{"error":{"message":"fixture error"}}'
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def sse(self, records, done=True):
            body = b"".join(
                b"data: " + json.dumps(record, separators=(",", ":")).encode() + b"\n\n"
                for record in records
            )
            if done:
                body += b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            self.close_connection = True

    return Handler


@contextlib.contextmanager
def provider(mode="tools"):
    scenario = Scenario(mode)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(scenario))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        prefix = "" if mode.startswith("ollama-") else "/v1"
        yield scenario, f"http://127.0.0.1:{server.server_port}{prefix}"
    finally:
        scenario.release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
