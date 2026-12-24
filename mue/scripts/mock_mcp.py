"""Deterministic, local-only MCP fixtures. No external servers or credentials."""

import argparse
import contextlib
import json
import os
from pathlib import Path
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


PROVIDER_KEYS = ("MUE_API_KEY", "CE_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY")


def tool(name):
    return {
        "name": name,
        "description": f"Local {name} fixture.",
        "inputSchema": {
            "type": "object",
            "properties": {"message": {"type": "string"}} if name == "echo" else {},
            "required": ["message"] if name == "echo" else [],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "idempotentHint": True},
    }


NAMES = ("echo", "fail", "wait", "oversized", "large", "inspect")


class Scenario:
    def __init__(self, mode="normal", authorization=None):
        self.mode = mode
        self.authorization = authorization
        self.requests = []
        self.headers = []
        self.lock = threading.Lock()
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.release = threading.Event()

    def reply(self, request):
        with self.lock:
            self.requests.append(request)
        method = request.get("method")
        if method == "notifications/cancelled":
            self.cancelled.set()
            self.release.set()
            return None
        if "id" not in request:
            return None
        if method == "initialize":
            result = {
                "protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                "serverInfo": {"name": "mue-fixture", "version": "1"},
            }
        elif method == "tools/list":
            if request.get("params", {}).get("cursor") == "second":
                result = {"tools": [tool(name) for name in NAMES[1:]]}
            else:
                result = {"tools": [tool("echo")], "nextCursor": "second"}
        elif method == "tools/call":
            name = request["params"]["name"]
            if name == "wait":
                self.started.set()
                self.release.wait(timeout=30)
            if name == "inspect":
                structured = {
                    "provider_keys_present": [key for key in PROVIDER_KEYS if key in os.environ],
                    "explicit_env_present": os.environ.get("MCP_EXPLICIT") == "fixture-value",
                    "pid": os.getpid(),
                }
                text = "INSPECT_OK"
            elif name in ("oversized", "large"):
                text = "x" * (128 * 1024 if name == "oversized" else 2 * 1024 * 1024)
                structured = {}
            else:
                text = request["params"].get("arguments", {}).get("message", "MCP_OK")
                structured = {"message": text}
            result = {
                "content": [{"type": "text", "text": text}],
                "structuredContent": structured,
                "isError": name == "fail",
            }
        elif method == "ping":
            result = {}
        else:
            return {"jsonrpc": "2.0", "id": request["id"],
                    "error": {"code": -32601, "message": "Method not found"}}
        return {"jsonrpc": "2.0", "id": request["id"], "result": result}


@contextlib.contextmanager
def mcp_server(mode="normal", authorization=None):
    scenario = Scenario(mode, authorization)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def fixed(self, status, body=None, session=False):
            payload = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            if payload:
                self.send_header("Content-Type", "application/json")
            if session:
                self.send_header("Mcp-Session-Id", "fixture-session")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(payload)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            self.close_connection = True

        def do_POST(self):
            if self.path != "/mcp":
                self.fixed(404)
                return
            if authorization and self.headers.get("Authorization") != authorization:
                self.fixed(401, {"error": authorization})
                return
            size = int(self.headers.get("Content-Length", "0"))
            if size > 1024 * 1024:
                self.fixed(413)
                return
            request = json.loads(self.rfile.read(size))
            with scenario.lock:
                scenario.headers.append(dict(self.headers))
            if scenario.mode == "expired" and request.get("method") == "tools/call":
                with scenario.lock:
                    scenario.requests.append(request)
                self.fixed(404)
                return
            response = scenario.reply(request)
            self.fixed(202 if response is None else 200, response,
                       session=scenario.mode == "expired" and request.get("method") == "initialize")

        def do_GET(self):
            self.fixed(405)

        def do_DELETE(self):
            self.fixed(204)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield scenario, f"http://127.0.0.1:{server.server_port}/mcp"
    finally:
        scenario.release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def stdio(pid_file=None):
    if pid_file:
        Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
    scenario = Scenario()
    for line in sys.stdin:
        response = scenario.reply(json.loads(line))
        if response is not None:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdio", action="store_true")
    parser.add_argument("--pid-file")
    args = parser.parse_args()
    if not args.stdio:
        parser.error("this executable fixture requires --stdio")
    stdio(args.pid_file)
