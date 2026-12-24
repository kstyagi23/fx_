"""Exercise the built executable and shared library without external models."""

import argparse
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import queue
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from fractions import Fraction
import psutil

from mock_provider import EXPECTED, NUMBERS, provider
from mock_mcp import mcp_server


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "target" / "release" / ("mue.exe" if os.name == "nt" else "mue")


def child_env():
    return {
        key: value for key, value in os.environ.items()
        if not key.startswith(("MUE_", "CE_", "LLM_", "OPENAI_", "AZURE_OPENAI_"))
    }


class Worker:
    def __init__(self, args, cwd):
        self.process = subprocess.Popen(
            args, cwd=cwd, env=child_env(), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
        )
        self.events = queue.Queue()
        self.stderr = []
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.error_reader = threading.Thread(target=self._errors, daemon=True)
        self.reader.start()
        self.error_reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                self.events.put(json.loads(line))
        except Exception as error:
            self.events.put({"type": "reader_error", "message": str(error)})
        finally:
            self.events.put({"type": "eof"})

    def _errors(self):
        for line in self.process.stderr:
            self.stderr.append(line)

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def until(self, kind, timeout=20):
        while True:
            event = self.events.get(timeout=timeout)
            if event.get("type") in ("error", "reader_error", "eof"):
                raise AssertionError(f"worker failed: {event}; {''.join(self.stderr)}")
            if event.get("type") == kind:
                return event

    def close(self):
        if self.process.poll() is None:
            self.send({"type": "shutdown"})
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
                raise
        self.reader.join(timeout=2)
        self.error_reader.join(timeout=2)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ce-test-")
        self.root = Path(self.directory.name)
        (self.root / "numbers.json").write_text(json.dumps(NUMBERS), encoding="utf-8")
        self.env_file = self.root / "settings.env"
        self.env_file.write_text("LLM_API_KEY=fixture-key\nLLM_MODEL_ID=fixture-model\nCE_CONTEXT_WINDOW=32768\nMUE_RETRY_DELAY_MS=10\nMUE_RETRY_INCREMENT_MS=5\n", encoding="utf-8")

    def tearDown(self):
        self.directory.cleanup()

    def args(self, command, base, *extra):
        return [
            str(BINARY), command, "--env-file", str(self.env_file),
            "--base-url", base, "--model", "fixture-model", "--workspace", str(self.root),
            "--instructions", "Complete the supplied task.", "--timeout-seconds", "20",
            *extra,
        ]

    def ask(self, base, *extra):
        return subprocess.run(
            self.args("ask", base, "--json", *extra, "Complete the fixture task."),
            cwd=self.root, env=child_env(), capture_output=True, text=True,
            encoding="utf-8", timeout=30,
        )

    def test_native_quoted_commands_execute_code_and_preserve_arguments(self):
        for command in ('python -c "print(42)"', 'python -c "import sys; print(42)"'):
            with self.subTest(command=command):
                completed = subprocess.run(
                    [str(BINARY), "tool", "--workspace", str(self.root), "run_command",
                     json.dumps({"command": command})], cwd=self.root, env=child_env(),
                    capture_output=True, text=True, encoding="utf-8", timeout=15,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                result = json.loads(completed.stdout)
                self.assertFalse(result["is_error"], result)
                output = json.loads(result["content"])
                self.assertEqual(output["stdout"].strip(), "42")
                self.assertEqual(output["exit_code"], 0)

    def test_custom_model_parameters_are_forwarded_and_protocol_keys_are_protected(self):
        with provider("text") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--tools", "none",
                              "--model-param", "top_p=0.75", "--model-param", "seed=42")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(scenario.requests[0]["top_p"], 0.75)
            self.assertEqual(scenario.requests[0]["seed"], 42)
        with provider("text") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--model-param", "stream=false")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(scenario.requests), 0)

    def test_native_calculator_and_file_target_search_need_no_external_runtime(self):
        data = self.root / "data.json"
        data.write_text('{"rows":[{"amount":"0.1"},{"amount":"0.2"}]}', encoding="utf-8")
        expression = {"path":"data.json", "expression":{"op":"sum","args":[{"ref":"/rows/*/amount"}]}}
        result = subprocess.run(
            [str(BINARY), "tool", "--workspace", str(self.root), "calculate", json.dumps(expression)],
            cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(json.loads(result.stdout)["content"])
        self.assertEqual(value["results"]["result"]["numerator"], "3")
        self.assertEqual(value["results"]["result"]["denominator"], "10")
        self.assertEqual(len(value["source"]["sha256"]), 64)
        searched = subprocess.run(
            [str(BINARY), "tool", "--workspace", str(self.root), "search_files",
             json.dumps({"path":"data.json","pattern":"amount","literal":True})],
            cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(searched.returncode, 0, searched.stderr)
        matches = json.loads(json.loads(searched.stdout)["content"])["results"]
        self.assertEqual(matches[0]["path"], "data.json")

    def test_supervised_nested_agents_use_four_levels_and_one_model_slot(self):
        checkpoint = self.root / "swarm.sqlite"
        with provider("swarm") as (scenario, base):
            result = subprocess.run(
                self.args("run", base, "--swarm", "--concurrency", "1", "--run-file", str(checkpoint),
                          "--tools", "none", "--json", "Run the recursive fixture."),
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["status"], "completed")
            self.assertEqual(report["agents"], 4)
            self.assertEqual(report["text"], "SWARM_OK")
            self.assertEqual(len(scenario.requests), 11)
            self.assertEqual(scenario.errors, [])
        status = subprocess.run(
            [str(BINARY), "status", "--run-file", str(checkpoint), "--json"],
            cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(max(a["level"] for a in json.loads(status.stdout)["run"]["agents"].values()), 4)

    def test_native_flow_triggers_finisher_without_a_model_watcher(self):
        flow = self.root / "finish.json"
        flow.write_text(json.dumps({
            "version": 1, "id": "finish", "report": True,
            "on": {"type": "event", "kind": "agent.completed", "source": "root"},
            "steps": [
                {"op": "tool", "name": "write_file", "arguments": {"path": "flow.txt", "content": "FLOW_OK"}, "save": "write"},
                {"op": "assert", "condition": {"op": "eq", "left": {"ref": "vars.write.ok"}, "right": True}},
                {"op": "invoke", "prompt": "Summarize the completed work.", "save": "final"},
                {"op": "return", "value": {"ref": "vars.final.text"}},
            ],
        }), encoding="utf-8")
        with provider("text") as (scenario, base):
            result = subprocess.run(
                self.args("run", base, "--swarm", "--flow", str(flow), "--tools", "write_file",
                          "--run-file", str(self.root / "flow.sqlite"), "--json", "Complete this fixture."),
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "completed")
            self.assertEqual((self.root / "flow.txt").read_text(), "FLOW_OK")
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])

    def local_git_project(self):
        repo = self.root / "project"
        repo.mkdir()
        remote = self.root / "remote.git"
        def git(cwd, *args):
            completed = subprocess.run(["git", *map(str, args)], cwd=cwd, capture_output=True,
                                       text=True, encoding="utf-8", timeout=20)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return completed.stdout.strip()
        git(repo, "init", "--initial-branch=main")
        git(repo, "config", "user.name", "Mue fixture")
        git(repo, "config", "user.email", "fixture@example.test")
        (repo / "README.md").write_text("Initial fixture\n", encoding="utf-8")
        git(repo, "add", "README.md")
        git(repo, "commit", "-m", "Initial fixture")
        initial = git(repo, "rev-parse", "HEAD")
        git(self.root, "init", "--bare", remote)
        git(repo, "remote", "add", "origin", remote)
        git(repo, "push", "origin", "main")
        policy = self.root / "git-policy.json"
        policy.write_text(json.dumps({
            "checks": [{"name": "artifact", "program": "git",
                        "args": ["cat-file", "-e", "HEAD:result.txt"], "replay_safe": True}],
            "remote": "origin", "branch": "main", "publish": True,
        }), encoding="utf-8")
        return git, repo, remote, initial, policy

    def test_failed_required_flow_blocks_publication_after_git_verification(self):
        git, repo, remote, initial, policy = self.local_git_project()
        checkpoint = self.root / "blocked.sqlite"
        check = self.root / "approval.json"
        check.write_bytes(json.dumps({
            "version": 1, "id": "approval", "required": True,
            "on": {"type": "event", "kind": "candidate.verified"},
            "steps": [{"op": "assert", "condition": {"op": "eq", "left": "rejected", "right": "approved"}}],
        }).encode())
        with provider("git-flow") as (scenario, base):
            result = subprocess.run(
                self.args("run", base, "--workspace", str(repo), "--swarm", "--run-file", str(checkpoint),
                          "--git-policy", str(policy), "--flow", str(ROOT / "examples/flows/checkpoints.json"),
                          "--flow", str(ROOT / "examples/flows/verify-and-publish.json"), "--flow", str(check),
                          "--json", "Implement and submit a meaningful milestone, then finish."),
                cwd=self.root, env=child_env(), capture_output=True, timeout=30)
            self.assertEqual(scenario.errors, [])
            self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["publication"]["published"])
        self.assertEqual(git(remote, "rev-parse", "refs/heads/main"), initial)
        with closing(sqlite3.connect(checkpoint.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            extension, = db.execute("SELECT extension FROM checkpoint WHERE id=1").fetchone()
            flows = json.loads(extension)["flows"]["instances"]
            self.assertEqual(flows["approval-1"]["status"], "failed")
            effects = [json.loads(row[0]) for row in db.execute("SELECT record FROM effects ORDER BY rowid")]
        verified, = [e["result"] for e in effects if e["request"].get("name") == "git_verify"]
        self.assertTrue(json.loads(verified["content"])["evidence"]["passed"])
        denied, = [e["result"] for e in effects if e["request"].get("name") == "git_publish"]
        self.assertTrue(denied["is_error"])
        self.assertIn("verify_busy", denied["content"])

    def test_git_milestone_verification_and_deferred_publication_recover_after_kill(self):
        git, repo, remote, initial, policy = self.local_git_project()
        checkpoint = self.root / "git-run.sqlite"
        with provider("git-flow-recover") as (scenario, base):
            command = self.args(
                "run", base, "--workspace", str(repo), "--swarm", "--run-file", str(checkpoint),
                "--git-policy", str(policy),
                "--flow", str(ROOT / "examples/flows/checkpoints.json"),
                "--flow", str(ROOT / "examples/flows/verify-and-publish.json"),
                "--json", "Implement and submit a meaningful milestone, then finish.",
            )
            process = subprocess.Popen(command, cwd=self.root, env=child_env(), stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8")
            try:
                self.assertTrue(scenario.started.wait(timeout=20), scenario.errors)
                self.assertEqual(git(remote, "rev-parse", "refs/heads/main"), initial)
                process.kill()
                process.communicate(timeout=10)
                resumed = subprocess.run(
                    self.args("resume", base, "--workspace", str(repo), "--run-file", str(checkpoint), "--json"),
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(resumed.returncode, 0, resumed.stderr + resumed.stdout)
                report = json.loads(resumed.stdout)
                self.assertEqual(report["status"], "completed")
                self.assertTrue(report["publication"]["published"])
                self.assertEqual(git(remote, "rev-list", "--count", "refs/heads/main"), "2")
                self.assertEqual(git(remote, "show", "main:result.txt"), "VERIFIED_CHANGE")
                self.assertFalse((repo / "result.txt").exists())
                self.assertEqual(git(repo, "rev-parse", "HEAD"), initial)
                self.assertEqual(scenario.errors, [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=10)

    def test_supervised_kill_restores_original_input(self):
        checkpoint = self.root / "recover.sqlite"
        with provider("recover") as (scenario, base):
            process = subprocess.Popen(
                self.args("run", base, "--run-file", str(checkpoint), "--tools", "none", "--json",
                          "Keep this supervised input."),
                cwd=self.root, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8",
            )
            try:
                self.assertTrue(scenario.started.wait(timeout=10))
                process.kill()
                process.communicate(timeout=10)
                resumed = subprocess.run(
                    self.args("resume", base, "--run-file", str(checkpoint), "--tools", "none", "--json"),
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
                self.assertEqual(json.loads(resumed.stdout)["status"], "completed")
                self.assertEqual(sum(m.get("content") == "Keep this supervised input."
                                     for m in scenario.requests[-1]["messages"]), 1)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=10)

    def test_detached_run_acknowledges_pause_and_resumes_from_checkpoint(self):
        checkpoint = self.root / "detached.sqlite"
        with provider("recover") as (scenario, base):
            launched = subprocess.run(
                self.args("run", base, "--detach", "--run-file", str(checkpoint), "--tools", "none",
                          "--json", "Finish the detached fixture."),
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(launched.returncode, 0, launched.stderr)
            info = json.loads(launched.stdout)
            pid = info["pid"]
            try:
                self.assertTrue(scenario.started.wait(timeout=10))
                paused = subprocess.run(
                    [str(BINARY), "pause", "--run-file", str(checkpoint), "--json"],
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
                )
                log = Path(info["log"]).read_text(encoding="utf-8")
                self.assertEqual(paused.returncode, 0, paused.stderr + log)
                self.assertEqual(json.loads(paused.stdout)["status"], "paused")
                try:
                    psutil.Process(pid).wait(timeout=10)
                except psutil.NoSuchProcess:
                    pass
                resumed = subprocess.run(
                    self.args("resume", base, "--run-file", str(checkpoint), "--tools", "none", "--json"),
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
                self.assertEqual(json.loads(resumed.stdout)["status"], "completed")
            finally:
                try:
                    child = psutil.Process(pid)
                    if child.is_running():
                        child.kill()
                        child.wait(timeout=10)
                except psutil.NoSuchProcess:
                    pass

    def test_interactive_swarm_toggle_keeps_conversation_context(self):
        with provider("text") as (scenario, base):
            result = subprocess.run(
                self.args("chat", base, "--ephemeral", "--tools", "none", "--json"),
                input="/swarm on\nFirst conversational goal.\nSecond conversational goal.\n/quit\n",
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(scenario.requests), 2)
            messages = scenario.requests[-1]["messages"]
            self.assertTrue(any(m.get("content") == "First conversational goal." for m in messages))
            self.assertTrue(any(m.get("content") == "Second conversational goal." for m in messages))

    def test_full_tool_loop_persists_and_reopens_history(self):
        checkpoint = self.root / "session.json"
        with provider("tools") as (scenario, base):
            result = self.ask(base, "--session-file", str(checkpoint), "--tools", "read_file,write_file")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["result"]["tool_calls"], 2)
            self.assertEqual(json.loads((self.root / "result.json").read_text()), EXPECTED)
            snapshot = json.loads(checkpoint.read_text())
            self.assertEqual(len([m for m in snapshot["messages"] if m["role"] == "tool"]), 2)
            self.assertNotIn("fixture-key", checkpoint.read_text())
            self.assertEqual(len(scenario.requests), 3)
            self.assertEqual(scenario.errors, [])
        with provider("text") as (_, base):
            result = self.ask(base, "--session-file", str(checkpoint), "--tools", "read_file,write_file")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertGreater(len(json.loads(checkpoint.read_text())["messages"]), len(snapshot["messages"]))

    def test_server_error_retries_but_auth_error_does_not(self):
        with provider("retry") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--tools", "none")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(scenario.requests), 2)
        with provider("auth") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--tools", "none")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(scenario.requests), 1)
            self.assertIn("HTTP 401", result.stderr)
            self.assertNotIn("fixture-key", result.stderr)

    def test_incomplete_or_truncated_calls_never_execute(self):
        for mode in ("broken", "truncated"):
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                result = self.ask(base, "--ephemeral", "--tools", "write_file")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((self.root / "must-not-exist.txt").exists())
                self.assertEqual(len(scenario.requests), 2)

    def test_unknown_tool_returns_feedback_without_dispatch(self):
        with provider("unknown") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--tools", "read_file")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])

    def test_external_python_toolkit_runs_through_the_same_loop(self):
        manifest = ROOT / "examples" / "toolkits" / "arithmetic" / "manifest.json"
        with provider("extension") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--toolkit", str(manifest), "--tools", "sum_numbers")
            self.assertEqual(result.returncode, 0, result.stderr)
            tools = [m for m in scenario.requests[-1]["messages"] if m["role"] == "tool"]
            self.assertEqual(json.loads(tools[0]["content"]), {"sum": 79})

    def extension_tool(self, name, arguments, *options, env=None):
        return subprocess.run(
            [str(BINARY), "tool", name, json.dumps(arguments),
             "--workspace", str(self.root), *map(str, options)],
            cwd=self.root, env=env or child_env(), capture_output=True,
            text=True, encoding="utf-8", timeout=20,
        )

    def mcp_config(self, transport, tools=None):
        config = self.root / "mcp.json"
        server = {"transport": transport}
        if tools is not None:
            server["tools"] = tools
        config.write_text(json.dumps({"version": 1, "servers": {"fixture": server}}), encoding="utf-8")
        return config

    def stdio_mcp(self, tools=None):
        pid_file = self.root / "mcp.pid"
        transport = {
            "type": "stdio", "command": sys.executable,
            "args": [str(ROOT / "scripts" / "mock_mcp.py"), "--stdio", "--pid-file", str(pid_file)],
        }
        return self.mcp_config(transport, tools), pid_file

    def assert_mcp_process_exited(self, pid_file):
        pid = int(pid_file.read_text(encoding="utf-8"))
        try:
            process = psutil.Process(pid)
        except psutil.NoSuchProcess:
            return
        try:
            process.wait(timeout=5)
        except psutil.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
            self.fail(f"owned MCP process survived shutdown: {pid}")

    def test_skills_are_opt_in_progressively_loaded_and_resources_stay_scoped(self):
        skill = self.root / ".agents" / "skills" / "review"
        (skill / "references").mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            "---\nname: review\ndescription: Review fixture changes.\n---\n"
            "SKILL_BODY_MARKER\nRead references/guide.md.\n", encoding="utf-8")
        (skill / "references" / "guide.md").write_text("SKILL_RESOURCE_MARKER", encoding="utf-8")
        env = child_env()
        env["HOME"] = env["USERPROFILE"] = str(self.root / "empty-home")
        plain = subprocess.run(
            [str(BINARY), "tools", "--workspace", str(self.root)],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("skill", [tool["name"] for tool in json.loads(plain.stdout)["tools"]])
        catalog = subprocess.run(
            [str(BINARY), "skills", "--workspace", str(self.root)],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(catalog.returncode, 0, catalog.stderr)
        self.assertEqual(json.loads(catalog.stdout)["skills"][0]["name"], "review")
        self.assertNotIn("SKILL_BODY_MARKER", catalog.stdout)
        with provider("skills") as (scenario, base):
            completed = subprocess.run(
                self.args("ask", base, "--ephemeral", "--skills", "--tools", "skill,skill_read",
                          "--json", "Review the fixture."),
                cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(json.loads(completed.stdout)["result"]["text"], "SKILLS_OK")
            self.assertEqual(len(scenario.requests), 3)
            self.assertEqual(scenario.errors, [])
        denied = self.extension_tool("skill_read", {"name": "review", "path": "../outside"},
                                     "--skills-dir", skill, env=env)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("path_denied", denied.stderr)

    def test_stdio_mcp_uses_the_agent_loop_and_preserves_completed_results_on_resume(self):
        config, pid_file = self.stdio_mcp(["echo"])
        checkpoint = self.root / "mcp-session.json"
        with provider("mcp-recover") as (scenario, base):
            process = subprocess.Popen(
                self.args("ask", base, "--mcp-config", str(config), "--tools", "mcp_fixture_echo",
                          "--session-file", str(checkpoint), "--json", "Complete the MCP fixture."),
                cwd=self.root, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8",
            )
            try:
                self.assertTrue(scenario.started.wait(timeout=10))
                self.assertEqual(len(scenario.requests), 2)
                self.assertEqual(sum(m["role"] == "tool" for m in scenario.requests[-1]["messages"]), 1)
                process.kill()
                process.communicate(timeout=10)
                self.assertEqual(scenario.errors, [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=10)
        self.assert_mcp_process_exited(pid_file)
        snapshot = json.loads(checkpoint.read_text(encoding="utf-8"))
        tool = snapshot["tools"][0]
        self.assertFalse(tool["idempotent"])
        self.assertTrue(tool["writes"])
        self.assertNotIn("fixture-key", checkpoint.read_text(encoding="utf-8"))
        with provider("mcp") as (scenario, base):
            result = subprocess.run(
                self.args("resume", base, "--mcp-config", str(config), "--tools", "mcp_fixture_echo",
                          "--session-file", str(checkpoint), "--json"),
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["result"]["text"], "MCP_LOOP_OK")
            self.assertEqual(len(scenario.requests), 1)
            self.assertEqual(sum(m["role"] == "tool" for m in scenario.requests[0]["messages"]), 1)
            self.assertEqual(scenario.errors, [])
        self.assert_mcp_process_exited(pid_file)

    def test_packaged_stdio_mcp_example_expands_its_native_script_path(self):
        result = self.extension_tool("mcp_echo_echo", {"message": "EXAMPLE_OK"},
                                     "--mcp-config", ROOT / "examples" / "mcp" / "echo" / "config.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        content = json.loads(json.loads(result.stdout)["content"])
        self.assertEqual(content["structuredContent"]["message"], "EXAMPLE_OK")

    def test_stdio_mcp_strips_provider_credentials_and_cleans_up_after_deadlines(self):
        config, pid_file = self.stdio_mcp(["inspect", "wait"])
        value = json.loads(config.read_text(encoding="utf-8"))
        value["servers"]["fixture"]["transport"]["env"] = {"MCP_EXPLICIT": "MCP_SOURCE"}
        config.write_text(json.dumps(value), encoding="utf-8")
        env = child_env()
        env["MUE_API_KEY"] = "provider-secret-not-for-mcp"
        env["MCP_SOURCE"] = "fixture-value"
        result = self.extension_tool("mcp_fixture_inspect", {}, "--mcp-config", config, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        content = json.loads(json.loads(result.stdout)["content"])["structuredContent"]
        self.assertEqual(content["provider_keys_present"], [])
        self.assertTrue(content["explicit_env_present"])
        self.assertNotIn("provider-secret-not-for-mcp", result.stdout + result.stderr)
        self.assert_mcp_process_exited(pid_file)
        result = self.extension_tool("mcp_fixture_wait", {}, "--mcp-config", config,
                                     "--tool-timeout-seconds", "1", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tool_timeout", result.stderr)
        self.assert_mcp_process_exited(pid_file)

    def test_mcp_tool_outputs_and_transport_frames_are_bounded(self):
        for name, error in (("oversized", "tool_output_limit"), ("large", "mcp_call")):
            with self.subTest(name=name):
                config, pid_file = self.stdio_mcp([name])
                result = self.extension_tool(f"mcp_fixture_{name}", {}, "--mcp-config", config,
                                             "--tool-timeout-seconds", "2")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
                self.assertLess(len(result.stdout) + len(result.stderr), 4096)
                self.assert_mcp_process_exited(pid_file)
        with mcp_server() as (scenario, url):
            for name, error in (("oversized", "tool_output_limit"), ("large", "mcp_call")):
                with self.subTest(transport="http", name=name):
                    config = self.mcp_config({"type": "http", "url": url}, [name])
                    result = self.extension_tool(f"mcp_fixture_{name}", {}, "--mcp-config", config)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(error, result.stderr)
                    self.assertLess(len(result.stdout) + len(result.stderr), 4096)
            self.assertEqual(sum(r.get("method") == "tools/call" for r in scenario.requests), 2)

    def test_invalid_mcp_selection_fails_before_model_dispatch_and_cleans_up(self):
        config, pid_file = self.stdio_mcp(["not-advertised"])
        with provider("mcp") as (scenario, base):
            result = self.ask(base, "--ephemeral", "--mcp-config", str(config))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("mcp_tool", result.stderr)
            self.assertEqual(scenario.requests, [])
        self.assert_mcp_process_exited(pid_file)

    def test_http_mcp_authentication_structured_results_and_tool_errors(self):
        authorization = "Bearer fixture-mcp-secret"
        with mcp_server(authorization=authorization) as (scenario, url):
            config = self.mcp_config({
                "type": "http", "url": url,
                "headers_env": {"Authorization": "MCP_TEST_AUTH"},
            }, ["echo", "fail"])
            env = child_env()
            env["MCP_TEST_AUTH"] = authorization
            result = self.extension_tool("mcp_fixture_echo", {"message": "MCP_OK"},
                                         "--mcp-config", config, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            content = json.loads(json.loads(result.stdout)["content"])
            self.assertEqual(content["structuredContent"]["message"], "MCP_OK")
            self.assertNotIn(authorization, result.stdout + result.stderr)
            calls = [r for r in scenario.requests if r.get("method") == "tools/call"]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["params"]["_meta"]["mue/call-id"], "direct")
            self.assertTrue(all({k.lower(): v for k, v in h.items()}["authorization"] == authorization
                                for h in scenario.headers))
            result = self.extension_tool("mcp_fixture_fail", {}, "--mcp-config", config, env=env)
            self.assertEqual(result.returncode, 1)
            self.assertTrue(json.loads(result.stdout)["is_error"])
            env["MCP_TEST_AUTH"] = "Bearer wrong-secret"
            result = self.extension_tool("mcp_fixture_echo", {"message": "MCP_OK"},
                                         "--mcp-config", config, env=env)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(authorization, result.stderr)
            self.assertNotIn("wrong-secret", result.stderr)

    def test_http_mcp_expired_sessions_do_not_replay_tool_posts(self):
        with mcp_server("expired") as (scenario, url):
            config = self.mcp_config({"type": "http", "url": url}, ["echo"])
            result = self.extension_tool("mcp_fixture_echo", {"message": "MCP_OK"}, "--mcp-config", config)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("mcp_call", result.stderr)
            self.assertEqual(sum(r.get("method") == "tools/call" for r in scenario.requests), 1)
            self.assertEqual(sum(r.get("method") == "initialize" for r in scenario.requests), 1)

    def test_worker_cancellation_reaches_http_mcp_without_repeating_the_call(self):
        with mcp_server() as (mcp, url), provider("mcp-wait") as (scenario, base):
            config = self.mcp_config({"type": "http", "url": url}, ["wait"])
            worker = Worker(self.args("worker", base, "--ephemeral", "--mcp-config", str(config),
                                     "--tools", "mcp_fixture_wait"), self.root)
            try:
                worker.until("ready")
                worker.send({"type": "prompt", "text": "Start the cancellable MCP tool."})
                self.assertTrue(mcp.started.wait(timeout=10))
                worker.send({"type": "cancel"})
                self.assertEqual(worker.until("turn_end")["result"]["stop_reason"], "cancelled")
                self.assertTrue(mcp.cancelled.wait(timeout=10))
                self.assertEqual(sum(r.get("method") == "tools/call" for r in mcp.requests), 1)
                self.assertEqual(scenario.errors, [])
            finally:
                worker.close()

    def test_changed_mcp_binding_rejects_resume_without_overwriting_the_session(self):
        config, pid_file = self.stdio_mcp(["echo"])
        checkpoint = self.root / "bound-session.json"
        with provider("mcp") as (_, base):
            result = self.ask(base, "--mcp-config", str(config), "--tools", "mcp_fixture_echo",
                              "--session-file", str(checkpoint))
            self.assertEqual(result.returncode, 0, result.stderr)
        original = checkpoint.read_text(encoding="utf-8")
        original_config = config.read_text(encoding="utf-8")
        value = json.loads(original_config)
        value["servers"]["fixture"]["transport"]["args"].extend(
            ["--pid-file", str(self.root / "changed-mcp.pid")])
        config.write_text(json.dumps(value), encoding="utf-8")
        with provider("mcp") as (scenario, base):
            result = subprocess.run(
                self.args("resume", base, "--mcp-config", str(config), "--tools", "mcp_fixture_echo",
                          "--session-file", str(checkpoint), "--json"),
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("session_tools", result.stderr)
            self.assertEqual(scenario.requests, [])
        self.assertEqual(checkpoint.read_text(encoding="utf-8"), original)
        self.assert_mcp_process_exited(pid_file)
        self.assert_mcp_process_exited(self.root / "changed-mcp.pid")
        config.write_text(original_config, encoding="utf-8")
        other = self.root / "different-workspace"
        other.mkdir()
        with provider("mcp") as (scenario, base):
            result = subprocess.run(
                self.args("resume", base, "--mcp-config", str(config), "--tools", "mcp_fixture_echo",
                          "--workspace", str(other), "--session-file", str(checkpoint), "--json"),
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("session_tools", result.stderr)
            self.assertEqual(scenario.requests, [])
        self.assertEqual(checkpoint.read_text(encoding="utf-8"), original)
        self.assert_mcp_process_exited(pid_file)

    def test_worker_cancels_an_active_model_transport(self):
        with provider("hold") as (scenario, base):
            worker = Worker(self.args("worker", base, "--ephemeral", "--tools", "none"), self.root)
            try:
                worker.until("ready")
                worker.send({"type": "prompt", "text": "Wait for cancellation."})
                self.assertTrue(scenario.started.wait(timeout=10))
                worker.send({"type": "cancel"})
                result = worker.until("turn_end")
                self.assertEqual(result["result"]["stop_reason"], "cancelled")
                self.assertTrue(scenario.disconnected.wait(timeout=10))
                self.assertEqual(scenario.errors, [])
            finally:
                worker.close()

    def test_killed_model_request_recovers_the_accepted_prompt_once(self):
        checkpoint = self.root / "recover.json"
        with provider("recover") as (scenario, base):
            process = subprocess.Popen(
                self.args("ask", base, "--session-file", str(checkpoint), "--tools", "none", "--json", "Preserve this exact accepted prompt."),
                cwd=self.root, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8",
            )
            try:
                self.assertTrue(scenario.started.wait(timeout=10))
                process.kill()
                process.communicate(timeout=10)
                result = subprocess.run(
                    self.args("resume", base, "--session-file", str(checkpoint), "--tools", "none", "--json"),
                    cwd=self.root, env=child_env(), capture_output=True, text=True,
                    encoding="utf-8", timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                messages = scenario.requests[-1]["messages"]
                self.assertEqual(sum(m.get("content") == "Preserve this exact accepted prompt." for m in messages), 1)
                self.assertEqual(sum(m.get("content") == "Resuming from unexpected session interruption." for m in messages), 1)
                self.assertEqual(scenario.errors, [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=10)

    def test_session_writer_lock_rejects_a_second_process(self):
        checkpoint = self.root / "locked.json"
        with provider("hold") as (scenario, base):
            worker = Worker(self.args("worker", base, "--session-file", str(checkpoint), "--tools", "none"), self.root)
            try:
                worker.until("ready")
                result = self.ask(base, "--session-file", str(checkpoint), "--tools", "none")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("session_busy", result.stderr)
                self.assertEqual(len(scenario.requests), 0)
            finally:
                worker.close()

    def holding_toolkit(self, base):
        helper = self.root / "holding_tool.py"
        helper.write_text(
            "import json, os, subprocess, sys, urllib.request\n"
            "request = json.loads(sys.stdin.readline())\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.buffer.read()'], stdin=subprocess.PIPE)\n"
            "body = json.dumps({'pids':[os.getpid(), child.pid]}).encode()\n"
            f"urllib.request.urlopen(urllib.request.Request({(base.removesuffix('/v1') + '/tool-started')!r}, data=body), timeout=10).close()\n"
            "child.wait()\n",
            encoding="utf-8",
        )
        manifest = self.root / "holding-toolkit.json"
        manifest.write_text(json.dumps({
            "version": 1, "name": "holding", "command": sys.executable,
            "args": [str(helper)],
            "tools": [{
                "name": "hold_tool", "description": "A cancellable fixture.",
                "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
                "idempotent": False, "writes": True,
            }],
        }), encoding="utf-8")
        return manifest

    def assert_processes_exit(self, pids):
        self.assertEqual(len(pids), 2)
        for pid in pids:
            try:
                process = psutil.Process(pid)
            except psutil.NoSuchProcess:
                continue
            try:
                process.wait(timeout=5)
            except psutil.TimeoutExpired:
                # Cleanup is limited to the fixture's explicitly reported PIDs.
                process.kill()
                process.wait(timeout=5)
                self.fail(f"owned tool process survived cancellation: {pid}")

    def test_tool_cancellation_terminates_the_owned_process_tree(self):
        with provider("hold_tool") as (scenario, base):
            manifest = self.holding_toolkit(base)
            worker = Worker(
                self.args("worker", base, "--ephemeral", "--toolkit", str(manifest), "--tools", "hold_tool"),
                self.root,
            )
            try:
                worker.until("ready")
                worker.send({"type": "prompt", "text": "Start the holding tool."})
                self.assertTrue(scenario.tool_started.wait(timeout=10))
                worker.send({"type": "cancel"})
                self.assertEqual(worker.until("turn_end")["result"]["stop_reason"], "cancelled")
                self.assert_processes_exit(scenario.tool_pids)
            finally:
                worker.close()

    def test_tool_deadline_terminates_the_owned_process_tree(self):
        with provider("text") as (scenario, base):
            manifest = self.holding_toolkit(base)
            result = subprocess.run(
                [str(BINARY), "tool", "hold_tool", "{}", "--toolkit", str(manifest),
                 "--workspace", str(self.root), "--tool-timeout-seconds", "1"],
                cwd=self.root, env=child_env(), capture_output=True, text=True,
                encoding="utf-8", timeout=15,
            )
            self.assertTrue(scenario.tool_started.is_set())
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("tool_timeout", result.stderr)
            self.assert_processes_exit(scenario.tool_pids)

    def test_oversized_toolkit_stdout_is_bounded_and_stopped(self):
        helper = self.root / "large_tool.py"
        helper.write_text("import sys\nsys.stdout.write('x' * 1048576)\nsys.stdout.flush()\n", encoding="utf-8")
        manifest = self.root / "large-toolkit.json"
        manifest.write_text(json.dumps({
            "version": 1, "name": "large", "command": sys.executable, "args": [str(helper)],
            "tools": [{"name": "large_tool", "description": "Output bound fixture.",
                       "input_schema": {"type": "object"}, "idempotent": True, "writes": False}],
        }), encoding="utf-8")
        result = subprocess.run(
            [str(BINARY), "tool", "large_tool", "{}", "--toolkit", str(manifest), "--workspace", str(self.root)],
            cwd=self.root, env=child_env(), capture_output=True, text=True,
            encoding="utf-8", timeout=15,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tool_output_limit", result.stderr)
        self.assertLess(len(result.stdout) + len(result.stderr), 4096)

    def test_toolkit_accepts_an_explicit_null_success_result(self):
        helper = self.root / "null_tool.py"
        helper.write_text(
            "import json, sys\n"
            "request = json.loads(sys.stdin.readline())\n"
            "print(json.dumps({'version':1,'id':request['id'],'result':None}))\n",
            encoding="utf-8",
        )
        manifest = self.root / "null-toolkit.json"
        manifest.write_text(json.dumps({
            "version": 1, "name": "null-result", "command": sys.executable, "args": [str(helper)],
            "tools": [{"name": "null_result", "description": "Null result fixture.",
                       "input_schema": {"type": "object"}, "idempotent": True, "writes": False}],
        }), encoding="utf-8")
        result = subprocess.run(
            [str(BINARY), "tool", "null_result", "{}", "--toolkit", str(manifest), "--workspace", str(self.root)],
            cwd=self.root, env=child_env(), capture_output=True, text=True,
            encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"content": "null", "is_error": False})

    def test_c_guide_is_present_in_the_model_request_and_omitted_from_benchmark_diagnostics(self):
        from benchmark_slm_tasks import c_api_guided, evidence, flags

        case = c_api_guided()[0]
        guide = case["files"]["AGENTS.md"]
        work = self.root / "work"
        work.mkdir()
        (work / "AGENTS.md").write_bytes(guide.encode())
        arguments = flags(case, 16384, 42)
        arguments[arguments.index("--ollama") + 1] = "fixture:local"
        with provider("ollama-text") as (scenario, base):
            run = subprocess.run([BINARY, *arguments, "--base-url", base, "-"], input=case["prompt"].encode(),
                                 cwd=self.root, env=child_env(), capture_output=True, timeout=20)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(scenario.errors, [])
            request, = scenario.requests
            self.assertEqual(sum(m["content"].count(guide) for m in request["messages"] if m["role"] == "system"), 1)
        path = self.root / "run.sqlite"
        record = evidence(path, guide=guide)
        generation, = record["generations"]
        self.assertEqual(generation["guide_sha256"], sha256(guide.encode()).hexdigest())
        self.assertNotIn("guide_sha256", evidence(path, guide=guide + "other")["generations"][0])
        self.assertNotIn("C API conventions", json.dumps(record))
        self.assertNotIn(self.root.name, json.dumps(record))

    def test_native_c_abi_drives_the_shared_core(self):
        library = BINARY.parent / (
            "mue_ffi.dll" if os.name == "nt" else
            "libmue_ffi.dylib" if sys.platform == "darwin" else "libmue_ffi.so"
        )
        lib = ctypes.CDLL(str(library))

        class Bytes(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("len", ctypes.c_size_t)]

        lib.ce_create.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.ce_create.restype = ctypes.c_void_p
        lib.ce_apply.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        lib.ce_apply.restype = ctypes.c_int32
        lib.ce_output.argtypes = [ctypes.c_void_p]
        lib.ce_output.restype = Bytes
        lib.ce_free.argtypes = [ctypes.c_void_p]
        lib.ce_free.restype = None
        self.assertEqual(lib.ce_abi_version(), 1)
        self.assertEqual(lib.mue_abi_version(), 1)
        config = json.dumps({"config": {"model": "fixture-model"}, "tools": []}).encode()
        handle = lib.ce_create(config, len(config))
        self.assertTrue(handle)

        def apply(value):
            request = json.dumps(value).encode()
            status = lib.ce_apply(handle, request, len(request))
            buffer = lib.ce_output(handle)
            response = json.loads(ctypes.string_at(buffer.data, buffer.len))
            self.assertEqual(status, 0, response)
            return response["value"]

        try:
            apply({"op": "prompt", "text": "C host prompt"})
            self.assertEqual(apply({"op": "next"})["type"], "model")
            apply({"op": "model_result", "completion": {"text": "native-ok", "finish_reason": "stop"}})
            result = apply({"op": "next"})
            self.assertEqual(result["type"], "done")
            self.assertEqual(result["result"]["text"], "native-ok")
        finally:
            lib.ce_free(handle)

        # The pure host controls the numerical budgets and transports the
        # native response. Its snapshot must keep the selected protocol/mode.
        settings = {"api": "ollama", "context_window": 4096, "slm": True}
        config = json.dumps({"config": {"model": "local", "model_options": settings,
                                         "limits": {"max_output_tokens": 1024}}, "tools": []}).encode()
        handle = lib.ce_create(config, len(config))
        self.assertTrue(handle)
        try:
            apply({"op": "prompt", "text": "Local host prompt"})
            request = apply({"op": "next"})["request"]
            self.assertEqual(request["model_options"], settings)
            self.assertEqual(request["max_output_tokens"], 1024)
            apply({"op": "model_result", "completion": {"text": "visible", "reasoning": "fixture",
                                                       "finish_reason": "stop"}})
            self.assertEqual(apply({"op": "next"})["result"]["text"], "visible")
            snapshot = apply({"op": "snapshot"})
            self.assertEqual(snapshot["version"], 3)
            self.assertEqual(snapshot["messages"][-1]["reasoning"], "fixture")
            apply({"op": "restore", "snapshot": snapshot})
            self.assertEqual(apply({"op": "snapshot"})["config"]["model_options"], settings)
        finally:
            lib.ce_free(handle)

    def test_native_control_abi_enforces_depth_and_restores_flow_state(self):
        library = BINARY.parent / ("mue_ffi.dll" if os.name == "nt" else
                                  "libmue_ffi.dylib" if sys.platform == "darwin" else "libmue_ffi.so")
        lib = ctypes.CDLL(str(library))
        class Bytes(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("len", ctypes.c_size_t)]
        lib.mue_control_create.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.mue_control_create.restype = ctypes.c_void_p
        lib.mue_control_apply.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        lib.mue_control_apply.restype = ctypes.c_int32
        lib.mue_control_output.argtypes = [ctypes.c_void_p]
        lib.mue_control_output.restype = Bytes
        lib.mue_control_free.argtypes = [ctypes.c_void_p]
        self.assertEqual(lib.mue_control_abi_version(), 1)
        source = json.dumps({"id": "c-host", "prompt": "Do the task.", "swarm": True}).encode()
        handle = lib.mue_control_create(source, len(source))
        self.assertTrue(handle)
        def apply(value, expected=0):
            data = json.dumps(value).encode()
            code = lib.mue_control_apply(handle, data, len(data))
            span = lib.mue_control_output(handle)
            reply = json.loads(ctypes.string_at(span.data, span.len))
            self.assertEqual(code, expected, reply)
            return reply
        try:
            caller = "root"
            for level in (2, 3, 4):
                result = apply({"op": "spawn", "caller": caller, "key": str(level),
                                "prompt": "Subtask", "read_only": True})["value"]
                self.assertEqual(result["level"], level)
                caller = result["agent_id"]
            rejected = apply({"op": "spawn", "caller": caller, "key": "5",
                              "prompt": "Too deep", "read_only": True}, expected=1)
            self.assertEqual(rejected["error"]["code"], "delegation_depth")
            apply({"op": "flow_install", "caller": "root", "now_ms": 100, "program": {
                "version": 1, "id": "timer", "on": {"type": "after", "milliseconds": 10},
                "steps": [{"op": "return", "value": "native-flow"}],
            }})
            snapshot = apply({"op": "snapshot"})["value"]
            apply({"op": "restore", "snapshot": snapshot})
            self.assertEqual(apply({"op": "advance", "now_ms": 110})["value"], [])
            snapshot = apply({"op": "snapshot"})["value"]
            self.assertEqual(snapshot["flows"]["instances"]["timer-1"]["result"], "native-flow")
        finally:
            lib.mue_control_free(handle)

    def local_ask(self, base, *args):
        env = child_env()
        env.update(OPENAI_API_KEY="unrelated-key", MUE_MODEL="unrelated-model", MUE_API="responses",
                   MUE_MODEL_PARAMETERS="invalid", MUE_API_KEY="unrelated-key",
                   MUE_THINKING="enabled", HTTPS_PROXY="http://127.0.0.1:1", HTTP_PROXY="http://127.0.0.1:1")
        (self.root / ".env").write_text("invalid provider dotenv!", encoding="utf-8")
        return subprocess.run(
            [str(BINARY), "ask", "--ollama", "fixture:local", "--slm", "--base-url", base,
             "--json", "--timeout-seconds", "15", "--retry-delay-ms", "1", *args, "Complete the fixture task."],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=20,
        )

    def test_local_ollama_xml_errors_identify_the_parser_without_echoing_model_data(self):
        for mode, code in [("ollama-xml-http", "model_http"), ("ollama-xml-stream", "model_stream_error")]:
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                run = self.local_ask(base, "--ephemeral", "--retries", "0", "--tools", "write_file")
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(scenario.errors, [])
                self.assertEqual(len(scenario.requests), 1)
                self.assertIn(code, run.stderr)
                self.assertIn("malformed XML", run.stderr)
                self.assertNotIn("private-fragment", run.stderr + run.stdout)
                self.assertFalse((self.root / "must-not-exist.txt").exists())

    def test_local_ollama_has_no_provider_environment_and_replays_native_calls_on_reopen(self):
        checkpoint = self.root / "local.json"
        args = ("--session-file", str(checkpoint), "--thinking", "enabled", "--model-param", "seed=7")
        with provider("ollama-replay") as (scenario, base):
            first = self.local_ask(base, *args)
            self.assertEqual(first.returncode, 0, (first.stderr, scenario.errors))
            result = json.loads(first.stdout)["result"]
            self.assertEqual(result["text"], "LOCAL_OK")
            self.assertEqual(result["tool_calls"], 1)
            self.assertEqual(result["usage"], dict(input_tokens=100, output_tokens=16,
                                                  cache_read_tokens=24, reasoning_tokens=None))
            self.assertNotIn("unrelated-key", checkpoint.read_text(encoding="utf-8") + first.stderr)
            second = self.local_ask(base, *args)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(len(scenario.requests), 3)
            self.assertEqual(scenario.errors, [])
            body = scenario.requests[0]
            self.assertEqual(body["model"], "fixture:local")
            self.assertEqual(body["options"], dict(num_ctx=16384, num_predict=2048, seed=7))
            self.assertTrue(body["think"])
            self.assertEqual({t["function"]["name"] for t in body["tools"]},
                             {"read_file", "list_directory", "glob_files", "search_files", "calculate"})

    def test_small_context_defaults_and_explicit_limits_are_respected(self):
        with provider("ollama-text") as (scenario, base):
            for window, predicted, extra in [(4096, 1024, []), (2048, 350, ["--max-output-tokens", "350"])]:
                run = self.local_ask(base, "--ephemeral", "--tools", "none", "--context-window", str(window), *extra)
                self.assertEqual(run.returncode, 0, run.stderr)
                body = scenario.requests[-1]
                self.assertEqual(body["options"], dict(num_ctx=window, num_predict=predicted))
                self.assertFalse(body["think"])
                self.assertNotIn("tools", body)
            self.assertEqual(scenario.errors, [])
        with provider("text") as (scenario, base):
            run = self.ask(base, "--ephemeral", "--tools", "none", "--context-window", "1024")
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(scenario.requests[0]["max_completion_tokens"], 256)

    def test_retrieval_sends_only_matching_rows_and_tracks_the_source_in_ask_and_run(self):
        source = ("state=open\n" * 5000 + "label=aurora ref=TK2394\n" +
                  "state=closed\n" * 5000 + "ref=TK2394 date=2026-11-03\n").encode()
        source_path = self.root / "tracking.txt"
        source_path.write_bytes(source)
        prompt = "When was the aurora entry recorded?"
        with provider("ollama-text") as (scenario, base):
            flags = ["--ollama", "fixture:local", "--base-url", base, "--slm", "--context-window", "4096",
                     "--tools", "none", "--retrieve", "tracking.txt"]
            for command, output in [("ask", "--json"), ("run", "--json"), ("ask", "--events")]:
                run = subprocess.run(
                    [BINARY, command, *flags, "--ephemeral", output, "-"], cwd=self.root, env=child_env(),
                    input=prompt.encode(), capture_output=True, timeout=20,
                )
                self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
                request = scenario.requests[-1]
                self.assertNotIn("tools", request)
                accepted = request["messages"][1]["content"]
                self.assertTrue(accepted.endswith("\n\nQuestion: " + prompt))
                self.assertNotIn("state=", accepted)
                record = json.loads(accepted.split("\n")[1])
                self.assertEqual([r["text"] for r in record["results"]],
                                 ["label=aurora ref=TK2394", "ref=TK2394 date=2026-11-03"])
                if output == "--events":
                    events = [json.loads(line) for line in run.stdout.splitlines()]
                    self.assertEqual(events[0]["type"], "retrieval")
                    info = events[0]["source"]
                else:
                    info = json.loads(run.stdout)["retrieval"]
                self.assertEqual(info, dict(path="tracking.txt", sha256=sha256(source).hexdigest(), lines=[5001, 10002]))
            self.assertEqual(source_path.read_bytes(), source)
            blocked = [
                (["--retrieve", "tracking.txt"], "no matching terms", "retrieve_no_match"),
                (["--retrieve", "../tracking.txt", "--system-paths"], prompt, "retrieve_path"),
                (["--retrieve", "tracking.txt", "--retrieve", "other"], prompt, "usage"),
                (["--retrieve", "tracking.txt"], "a" * 4097, "retrieve_query"),
            ]
            for extra, question, code in blocked:
                run = subprocess.run(
                    [BINARY, "ask", *flags[:-2], "--ephemeral", *extra, question],
                    cwd=self.root, env=child_env(), capture_output=True, timeout=20,
                )
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(code.encode(), run.stderr)
            self.assertEqual(len(scenario.requests), 3)

    def test_retrieval_at_byte_and_line_limits_preserves_utf8_and_closes_oversized_requests(self):
        head = b"ref=NK4326 state=ready\n" + b"event=normal source=unit status=active\n" * 99997
        tail = ("\n" + "界" * 512 + " ÉTOILE ref=NK4326\n").encode()
        size = 4 * 1024 * 1024
        fill = b"x" * (size - len(head) - len(tail))
        source = head + fill + tail
        self.assertEqual((len(source), source.count(b"\n")), (size, 100000))
        with provider("ollama-text") as (scenario, base):
            flags = [BINARY, "ask", "--ollama", "fixture:local", "--base-url", base, "--ephemeral",
                     "--slm", "--context-window", "4096", "--tools", "none", "--json", "--retrieve", "rows", "-"]
            for data, error in [(source, None), (head + fill[1:] + b"\n" + tail, b"retrieve_limit"),
                                (source + b"x", b"file_limit")]:
                (self.root / "rows").write_bytes(data)
                run = subprocess.run(flags, cwd=self.root, env=child_env(), input="Where is étoile?".encode(),
                                     capture_output=True, timeout=20)
                if error:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(error, run.stderr)
                    continue
                self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
                info = json.loads(run.stdout)["retrieval"]
                self.assertEqual(info, dict(path="rows", sha256=sha256(source).hexdigest(), lines=[1, 100000]))
                message = scenario.requests[0]["messages"][1]["content"]
                first, last = json.loads(message.split("\n")[1])["results"]
                self.assertEqual(first["text"], "ref=NK4326 state=ready")
                self.assertTrue(last["clipped"])
                self.assertLessEqual(len(last["text"].encode()), 512)
                self.assertTrue(tail.endswith(last["text"].encode() + b"\n"))
                self.assertTrue(last["text"].endswith(" ÉTOILE ref=NK4326"))
            self.assertEqual(len(scenario.requests), 1)
            self.assertEqual(scenario.errors, [])

    def test_retrieval_is_explicit_per_question_and_saved_excerpts_remain_unchanged(self):
        source = self.root / "reference.txt"
        source.write_text("product: mercury available", encoding="utf-8")
        with provider("ollama-text") as (scenario, base):
            for i, extra in enumerate([["--retrieve", "reference.txt"], [], ["--retrieve", "reference.txt"]]):
                if i == 1:
                    source.write_text("product: mercury discontinued", encoding="utf-8")
                run = subprocess.run(
                    [BINARY, "ask", "--ollama", "fixture:local", "--base-url", base, "--slm", "--json",
                     "--tools", "none", "--session-file", "reopen.json", *extra, "Is mercury available?"],
                    cwd=self.root, env=child_env(), capture_output=True, timeout=20,
                )
                self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
                self.assertEqual("retrieval" in json.loads(run.stdout), bool(extra))
            messages = [m["content"] for m in scenario.requests[-1]["messages"] if m["role"] == "user"]
            self.assertIn("mercury available", messages[0])
            self.assertEqual(messages[1], "Is mercury available?")
            self.assertIn("mercury discontinued", messages[2])

    def test_retrieval_for_background_runs_keeps_the_readiness_pipe_separate(self):
        text = b"sensor=branch37 measurement=20\n"
        (self.root / "sensors.txt").write_bytes(text)
        with provider("ollama-text") as (scenario, base):
            # Exercise the child side of the launcher. It has exactly one
            # line on stdout; the parent drops that pipe after run_ready.
            run = subprocess.run(
                [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm", "--events",
                 "--tools", "none", "--run-file", "run.sqlite", "--background-log", "run.log",
                 "--retrieve", "sensors.txt", "What is the reading at branch37?"],
                cwd=self.root, env=child_env(), capture_output=True, timeout=20,
            )
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(json.loads(run.stdout)["type"], "run_ready")
            log = (self.root / "run.log").read_bytes().splitlines()
            self.assertEqual(json.loads(log[0]), dict(type="retrieval", source=dict(
                path="sensors.txt", lines=[1], sha256=sha256(text).hexdigest())))
            self.assertEqual(len(scenario.requests), 1)

    def test_large_ollama_inputs_survive_stdin_supervision_worker_and_reopen(self):
        text = "start\n" + "数1234\n" * 39000 + "end"
        with provider("ollama-text") as (scenario, base):
            args = ["--ollama", "fixture:local", "--slm", "--tools", "none",
                    "--base-url", base, "--context-window", "131072", "--retries", "0"]
            for command, extra in [("run", ["--run-file", "long.db"]), ("ask", ["--session-file", "long.json"])]:
                process = subprocess.run(
                    [BINARY, command, *args, *extra, "--json", "-"], cwd=self.root, env=child_env(),
                    input=text.encode(), capture_output=True, timeout=20,
                )
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(scenario.requests[-1]["messages"][1]["content"], text)
            saved = json.loads((self.root / "long.json").read_bytes())
            self.assertEqual(saved["config"]["limits"]["max_prompt_bytes"], 393216)
            self.assertEqual(saved["messages"][0]["content"], text)
            follow = subprocess.run(
                [BINARY, "ask", *args, "--session-file", "long.json", "--json", "Follow-up."],
                cwd=self.root, env=child_env(), capture_output=True, timeout=20,
            )
            self.assertEqual(follow.returncode, 0, follow.stderr)
            self.assertEqual(scenario.requests[-1]["messages"][1]["content"], text)
            worker = Worker([BINARY, "worker", *args, "--ephemeral"], self.root)
            try:
                worker.until("ready")
                worker.send(dict(type="prompt", text=text))
                worker.until("turn_end")
                self.assertEqual(scenario.requests[-1]["messages"][1]["content"], text)
            finally:
                worker.close()
            self.assertEqual(len(scenario.requests), 4)
            self.assertEqual(scenario.errors, [])

    def test_long_prompt_bounds_apply_before_dispatch_and_do_not_split_utf8(self):
        with provider("ollama-text") as (scenario, base):
            for extra, text, code in [
                ([], b"x" * 65536 + "数".encode(), b"prompt_limit"),
                (["--context-window", "131072"], b"x" * 393217, b"prompt_limit"),
                (["--context-window", "131072", "--context-bytes", "98000"], b"x" * 98001, b"prompt_limit"),
                (["--context-window", "32768"], b"x" * 98000, b"context_limit"),
                (["--context-window", "65536"], b"\xff", b"stdin"),
            ]:
                process = subprocess.run(
                    [BINARY, "ask", "--ollama", "fixture:local", "--slm", "--base-url", base,
                     "--ephemeral", "--tools", "none", *extra, "-"],
                    cwd=self.root, env=child_env(), input=text, capture_output=True, timeout=20,
                )
                self.assertNotEqual(process.returncode, 0)
                self.assertIn(code + b":", process.stderr)
            self.assertEqual(scenario.requests, [])

    def test_local_shortcut_rejects_remote_and_conflicting_settings_before_dispatch(self):
        with provider("ollama-text") as (scenario, base):
            for flags in [
                ("--api-key", "bogus"), ("--api", "responses"), ("--base-url", base + "/v1"),
                ("--base-url", "https://example.invalid/api/chat"),
                ("--model-param", "num_ctx=65536"), ("--model-param", "num_predict=-1"),
                ("--model-param", "options={}"), ("--model-param", "shift=true"),
                ("--thinking", "disabled", "--reasoning", "low"),
                ("--context-window", "4096", "--max-output-tokens", "4096"),
            ]:
                run = self.local_ask(base, "--ephemeral", *flags)
                self.assertNotEqual(run.returncode, 0, flags)
                self.assertNotIn("unrelated-key", run.stderr)
                self.assertNotIn("model_transport", run.stderr)
            self.assertEqual(scenario.requests, [])

    def test_ollama_partial_truncated_and_malformed_calls_cannot_write_or_replay(self):
        for mode in ("ollama-disconnect", "ollama-length", "ollama-malformed", "ollama-duplicate"):
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                run = self.local_ask(base, "--ephemeral", "--tools", "write_file")
                self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
                self.assertEqual(len(scenario.requests), 2)
                self.assertEqual(json.loads(run.stdout)["result"]["tool_calls"], 0)
                self.assertFalse((self.root / "must-not-exist.txt").exists())
                self.assertEqual(scenario.errors, [])

    def test_slm_default_rejects_unrequested_writes_before_dispatch(self):
        with provider("ollama-undeclared") as (scenario, base):
            run = self.local_ask(base, "--ephemeral")
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])
            self.assertFalse((self.root / "must-not-exist.txt").exists())
        with provider("ollama-text") as (scenario, base):
            run = self.local_ask(base, "--ephemeral", "--tools", "read_file,edit_file,write_file")
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual({t["function"]["name"] for t in scenario.requests[0]["tools"]},
                             {"read_file", "edit_file", "write_file"})

    def test_slm_supervised_solo_has_the_same_read_only_defaults(self):
        with provider("ollama-undeclared") as (scenario, base):
            run = subprocess.run(
                [str(BINARY), "run", "--ollama", "fixture:local", "--slm", "--base-url", base,
                 "--context-window", "4096", "--ephemeral", "--timeout-seconds", "15",
                 "--json", "Read the fixture."],
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
            )
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(json.loads(run.stdout)["status"], "completed")
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])
            for body in scenario.requests:
                self.assertEqual({t["function"]["name"] for t in body["tools"]},
                                 {"read_file", "list_directory", "glob_files", "search_files", "calculate"})
            self.assertFalse((self.root / "must-not-exist.txt").exists())

    def test_reply_contract_accepts_only_an_actual_matching_answer(self):
        contract = self.root / "answer.json"
        for mode, pattern, repaired in [("ollama-reply", "[A-Z_]+", True), ("ollama-text", "[0-9]+", False)]:
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                contract.write_bytes(json.dumps(dict(version=1, reply_pattern=pattern, max_repairs=1)).encode())
                run = subprocess.run(
                    [str(BINARY), "run", "--ollama", "fixture:local", "--slm", "--base-url", base,
                     "--tools", "read_file,task_check", "--ephemeral", "--timeout-seconds", "15",
                     "--retry-delay-ms", "1", "--contract", str(contract), "--json", "Give only the code."],
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
                )
                self.assertEqual(run.returncode, 0 if repaired else 3, (run.stderr, run.stdout, scenario.errors))
                report = json.loads(run.stdout)
                receipt = report["verification"]
                self.assertEqual(receipt["status"], "verified" if repaired else "failed")
                self.assertEqual(receipt["reply"]["status"], receipt["status"])
                self.assertEqual(receipt["reply"]["sha256"], sha256(b"LOCAL_OK").hexdigest())
                self.assertEqual(report["status"], "completed" if repaired else "failed")
                if repaired:
                    self.assertEqual(report["text"], "LOCAL_OK")
                self.assertEqual(len(scenario.requests), 3 if repaired else 2)
                self.assertNotIn("tools", scenario.requests[-1])
                self.assertEqual(scenario.errors, [])

    def test_invalid_reply_and_publication_contracts_fail_before_opening_a_run(self):
        policy = self.root / "policy.json"
        policy.write_bytes(json.dumps(dict(publish=True, remote="origin", branch="main",
                                          checks=[dict(name="version", program="git", args=["--version"])])).encode())
        target = self.root / "run.sqlite"
        contract = self.root / "answer.json"
        with provider("ollama-text") as (scenario, base):
            for raw, extra, message in [
                ('{"version":1,"reply_pattern":"["}', [], "reply_pattern"),
                ('{"version":1,"reply_pattern":"[A-Z]+"}', ["--git-policy", str(policy)], "reply_pattern"),
                ('{"version":1,"reply_pattern":"X","assertions":[{"op":"eq","left":1,"right":1.00000000000000001}]}',
                 [], "loses precision"),
                ('{"version":1,"reply_pattern":"X","calculations":[{"id":"a","expression":{"ref":"x","ref":"y"},'
                 '"equals":5}]}', [], "duplicate JSON field"),
            ]:
                contract.write_bytes(raw.encode())
                run = subprocess.run(
                    [str(BINARY), "run", "--ollama", "fixture:local", "--slm", "--base-url", base,
                     "--run-file", str(target), "--contract", str(contract), *extra, "Give only the code."],
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
                )
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("task_contract", run.stderr)
                self.assertIn(message, run.stderr)
                self.assertFalse(target.exists())
            self.assertEqual(scenario.requests, [])

    def test_reporting_flow_cannot_replace_checked_answer_with_invalid_text(self):
        contract = self.root / "answer.json"
        contract.write_bytes(json.dumps(dict(version=1, reply_pattern="[A-Z_]+")).encode())
        flow = self.root / "report.json"
        flow.write_bytes(json.dumps({
            "version": 1, "id": "report", "report": True,
            "on": {"type": "event", "kind": "agent.completed", "source": "root"},
            "steps": [{"op": "return", "value": "changed answer"}],
        }).encode())
        with provider("ollama-text") as (scenario, base):
            run = subprocess.run(
                [str(BINARY), "run", "--ollama", "fixture:local", "--slm", "--base-url", base,
                 "--ephemeral", "--timeout-seconds", "15", "--contract", str(contract), "--tools", "none",
                 "--flow", str(flow), "--json", "Give only the code."],
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
            )
            self.assertEqual(run.returncode, 3, (run.stderr, run.stdout, scenario.errors))
            report = json.loads(run.stdout)
            self.assertEqual(report["text"], "changed answer")
            self.assertEqual(report["verification"]["status"], "failed")
            self.assertEqual(report["verification"]["reply"]["sha256"], sha256(b"changed answer").hexdigest())
            self.assertEqual(len(scenario.requests), 1)

    def test_slm_invoice_contract_checks_the_actual_source_and_rounded_number(self):
        example = ROOT / "examples" / "slm"
        source = (example / "charges.json").read_bytes()
        # The fixture always claims success. Only the host can validate the files.
        with provider("ollama-text") as (scenario, base):
            for data, invoice, valid in [
                (source, {"due": 50.97}, True),
                (source, {"due": 50.96}, False),
                (source, '{"due":50.9700}', True),
                (source, '{"due":51.00,"due":50.97}', False),
                (source, '{"due":50.970000000000001}', False),
                (source, {"due": "50.97"}, False),
                (source, {"due": 50.97, "subtotal": 0}, False),
                (source + b" ", {"due": 50.97}, False),
            ]:
                with self.subTest(invoice=invoice, changed=data != source):
                    (self.root / "charges.json").write_bytes(data)
                    raw = invoice if isinstance(invoice, str) else json.dumps(invoice)
                    (self.root / "invoice.json").write_text(raw, encoding="utf-8")
                    run = subprocess.run(
                        [str(BINARY), "run", "--ollama", "fixture:local", "--slm", "--base-url", base,
                         "--context-window", "4096", "--ephemeral", "--timeout-seconds", "15",
                         "--retry-delay-ms", "1", "--contract", str(example / "check-invoice.json"),
                         "--json", "Verify the invoice."],
                        cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
                    )
                    self.assertEqual(run.returncode, 0 if valid else 3, (run.stderr, run.stdout, scenario.errors))
                    receipt = json.loads(run.stdout)["verification"]
                    self.assertEqual(receipt["status"], "verified" if valid else "failed")
                    self.assertEqual(receipt["contract_sha256"],
                                     "d3c0eea08ecbc92ed66ed84e6aa799247e60d0a5d6d17dffb137f377e52e22df")
                    self.assertEqual(bool(receipt["errors"]), not valid)
                    self.assertEqual({t["function"]["name"] for t in scenario.requests[-1]["tools"]},
                                     {"read_file", "list_directory", "glob_files", "search_files",
                                      "calculate", "task_check"})
            self.assertEqual(scenario.errors, [])

    def test_slm_contract_checks_filtered_input_without_trusting_the_model(self):
        example = ROOT / "examples" / "slm"
        source = (example / "stock.csv").read_bytes()
        spec = json.loads((example / "check-stock.json").read_bytes())
        self.assertEqual(spec["artifacts"][0]["sha256"], sha256(source).hexdigest())
        with provider("ollama-text") as (scenario, base):
            cmd = [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm",
                   "--tools", "none", "--timeout-seconds", "15", "--retry-delay-ms", "1", "--json"]
            for raw, report, valid in [
                    (source, '{"kg":4.46}', True),
                    (source, '{"kg":7.60}', False),  # unadjusted duplicate
                    (source, '{"kg":"4.46"}', False),
                    (source, '{"kg":4.46,"rows":3}', False),
                    (source, '{"kg":[4.46,...]}', False),
                    (source.replace(b"Tallinn", b"London"), '{"kg":4.46}', False)]:
                with self.subTest(report=report, changed=raw != source):
                    (self.root / "stock.csv").write_bytes(raw)
                    (self.root / "report.json").write_bytes(report.encode())
                    process = subprocess.run([*cmd, "--ephemeral", "--contract", example / "check-stock.json",
                                              "Verify the report."], cwd=self.root, env=child_env(),
                                             capture_output=True, timeout=20)
                    self.assertEqual(process.returncode, 0 if valid else 3, (process.stderr, process.stdout))
                    receipt = json.loads(process.stdout)["verification"]
                    self.assertEqual(receipt["status"], "verified" if valid else "failed")
                    if raw == source:
                        self.assertEqual(receipt["artifact_hashes"]["stock"]["selection"],
                                         dict(total=4, matched=3, used=2))
                    if valid:
                        self.assertEqual(receipt["facts"]["weight"][0]["value"], "223/50")
            del spec["artifacts"][0]["sha256"]
            (self.root / "bad.json").write_bytes(json.dumps(spec).encode())
            before = len(scenario.requests)
            process = subprocess.run([*cmd, "--run-file", "bad.sqlite", "--contract", "bad.json", "Verify."],
                                     cwd=self.root, env=child_env(), capture_output=True, timeout=20)
            self.assertNotEqual(process.returncode, 0)
            self.assertIn(b"task_contract:", process.stderr)
            self.assertFalse((self.root / "bad.sqlite").exists())
            self.assertEqual(len(scenario.requests), before)
            self.assertEqual(scenario.errors, [])

    def test_net_contract_rejects_a_missing_refund_even_when_the_amount_is_right(self):
        from slm_tasks import checked, net

        weak = next(c for c in checked() if c["name"] == "reconcile")
        case, = net()
        source = case["files"]["ledger.csv"].encode()
        (self.root / "ledger.csv").write_bytes(source)
        report = json.loads((ROOT / "reports/slm-wide/final-checked-16k.json").read_bytes())
        missing = next(t for t in report["trials"] if t["name"] == "reconcile")["artifacts"]["net.json"]
        correct = case["outputs"]["net.json"]
        self.assertEqual(json.loads(missing), dict(correct, ids=["A", "B", "F"]))
        contract = self.root / "checks.json"
        with provider("ollama-text") as (scenario, base):
            for checks, text, valid in [
                (weak, missing, True), (case, missing, False), (case, json.dumps(correct), True),
                (case, json.dumps(dict(correct, ids=["A", "B", "F", "D"])), False),
                (case, json.dumps(dict(correct, ids=["A", "B", "D", "F", "A"])), False),
                (case, json.dumps(dict(correct, ids=["A", "B", "C", "F"])), False),
                (case, json.dumps(dict(correct, net_cents=15680)), False),
                (case, json.dumps(dict(correct, extra=True)), False),
            ]:
                with self.subTest(weak=checks is weak, output=text):
                    contract.write_bytes(json.dumps(checks["contract"]).encode())
                    (self.root / "net.json").write_bytes(text.encode())
                    run = subprocess.run(
                        [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--ephemeral",
                         "--slm", "--tools", "none", "--contract", contract, "--timeout-seconds", "15",
                         "--retry-delay-ms", "1", "--json", "Verify the ledger."],
                        cwd=self.root, env=child_env(), capture_output=True, timeout=20)
                    self.assertEqual(run.returncode, 0 if valid else 3, (run.stderr, run.stdout, scenario.errors))
                    result = json.loads(run.stdout)
                    self.assertEqual(result["status"], "completed" if valid else "failed")
                    receipt = result["verification"]
                    self.assertEqual(receipt["status"], "verified" if valid else "failed")
                    self.assertEqual(receipt["artifact_hashes"]["output"]["sha256"], sha256(text.encode()).hexdigest())
                    if checks is case:
                        self.assertEqual(receipt["artifact_hashes"]["paid"]["selection"],
                                         dict(total=7, matched=5, used=4))
                    if text == missing and checks is case:
                        self.assertEqual(receipt["errors"], ["assertion 3 is false"])
                        self.assertEqual(receipt["facts"]["net_cents"][0]["value"], 9180)
            self.assertEqual(scenario.errors, [])

    def test_net_contract_binds_all_three_views_to_the_reviewed_ledger(self):
        from slm_tasks import net

        case, = net()
        source = case["files"]["ledger.csv"].encode()
        correct = case["outputs"]["net.json"]
        renamed = source.replace(b"F,sale", b"G,sale")
        # Every mutation preserves the two subtotals. Only one is an
        # acceptable delivery, after pinning the new file AND using its IDs.
        with provider("ollama-text") as (scenario, base):
            for raw, repin, ids, error in [
                (source.replace(b"void", b"hold"), False, correct["ids"], "artifact_changed"),
                (source.replace(b"D,refund", b"B,refund"), True, correct["ids"], "calculate_conflict"),
                (source + b"G,sale,0,paid\n", True, correct["ids"], "assertion 2 is false"),
                (renamed, True, correct["ids"], "assertion 3 is false"),
                (renamed, True, ["A", "B", "D", "G"], None),
            ]:
                with self.subTest(ids=ids, error=error):
                    checks = json.loads(json.dumps(case["contract"]))
                    digest = sha256(raw).hexdigest()
                    if repin:
                        for view in checks["artifacts"]:
                            if "rows" in view:
                                view["sha256"] = digest
                    (self.root / "checks.json").write_bytes(json.dumps(checks).encode())
                    (self.root / "ledger.csv").write_bytes(raw)
                    (self.root / "net.json").write_bytes(json.dumps(dict(correct, ids=ids)).encode())
                    run = subprocess.run(
                        [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--ephemeral",
                         "--slm", "--tools", "none", "--contract", "checks.json", "--timeout-seconds", "15",
                         "--retry-delay-ms", "1", "--json", "Verify the ledger."],
                        cwd=self.root, env=child_env(), capture_output=True, timeout=20)
                    self.assertEqual(run.returncode, 3 if error else 0, (run.stderr, run.stdout, scenario.errors))
                    result = json.loads(run.stdout)
                    receipt = result["verification"]
                    self.assertEqual(result["status"], "failed" if error else "completed")
                    self.assertEqual(receipt["status"], "failed" if error else "verified")
                    if error:
                        self.assertIn(error, "\n".join(receipt["errors"]))
                    if repin:
                        for key in ("sale", "refund", "paid"):
                            self.assertEqual(receipt["artifact_hashes"][key]["sha256"], digest)
                        self.assertEqual(receipt["facts"]["net_cents"][0]["value"], correct["net_cents"])
                    else:
                        self.assertEqual(sum("artifact_changed" in e for e in receipt["errors"]), 3)
                        self.assertEqual(set(receipt["artifact_hashes"]), {"output"})
            self.assertEqual(scenario.errors, [])

    def test_ledger_flow_checks_the_proposal_after_artifact_validation(self):
        examples = ROOT / "examples"
        source = (examples / "slm" / "ledger.csv").read_bytes()
        contract = json.loads((examples / "slm" / "check-ledger.json").read_bytes())
        program = examples / "flows" / "ledger.json"
        digest = sha256(source).hexdigest()
        self.assertEqual(contract["artifacts"][0]["sha256"], digest)
        work = self.root / "work"
        work.mkdir()
        # The provider only says LOCAL_OK. The prepared files and the required
        # program decide whether the report may be used.
        with provider("ollama-text") as (scenario, base):
            for candidate, raw, repin, expected_status, expected_check in [
                    ("A", source, False, "completed", "verified"),
                    ("B", source, False, "failed", "verified"),  # paid once
                    ("Z", source, False, "failed", "verified"),  # unknown
                    (None, source, False, "failed", "verified"),
                    ("A", source.replace(b"F,sale", b"F,other"), True, "failed", "verified"),
                    ("A", source.replace(b"void", b"other"), False, "paused", "failed"),
                    ("A", source.replace(b"A,sale,6500", b"A,sale,4300", 1), True, "paused", "failed")]:
                with self.subTest(candidate=candidate, raw=raw):
                    (work / "ledger.csv").write_bytes(raw)
                    (work / "review.json").write_bytes(json.dumps(dict(duplicate_id=candidate)).encode())
                    contract["artifacts"][0]["sha256"] = sha256(raw).hexdigest() if repin else digest
                    (self.root / "check.json").write_bytes(json.dumps(contract).encode())
                    run = subprocess.run(
                        [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm",
                         "--workspace", "work", "--tools", "read_file,write_file,calculate,task_check",
                         "--contract", "check.json", "--flow", program, "--ephemeral", "--json",
                         "--timeout-seconds", "15", "--retry-delay-ms", "1", "Review."],
                        cwd=self.root, env=child_env(), capture_output=True, timeout=20)
                    self.assertEqual(run.returncode, {"completed": 0, "failed": 3, "paused": 130}[expected_status],
                                     (run.stdout, run.stderr, scenario.errors))
                    report = json.loads(run.stdout)
                    self.assertEqual(report["status"], expected_status)
                    self.assertEqual(report["verification"]["status"], expected_check)
                    if expected_status == "completed":
                        self.assertEqual(json.loads(report["text"]), dict(
                            duplicate_id="A", net_cents=9180, paid_rows=5, refund_cents=835,
                            sales_cents=10015, source_sha256=digest, unique_ids=4))
                        self.assertEqual(report["model_requests"], 1)
                    else:
                        self.assertNotIn("net_cents", report["text"])
            self.assertEqual(scenario.errors, [])

    def test_scoped_ledger_flow_requires_an_exact_duplicate_among_paid_rows(self):
        from slm_tasks import ledger, ledger_scale, ledger_transfer

        program = ROOT / "examples" / "flows" / "ledger.json"
        work = self.root / "work"
        work.mkdir()
        missed = json.loads((ROOT / "reports/slm-wide/scoped-ledger-16k.json").read_bytes())["trials"][1]
        blank = missed["artifacts"]["review.json"]
        self.assertEqual(json.loads(blank), {"duplicate_id": ""})
        # The provider only returns a completion. Replay a real empty proposal
        # and exercise alternate IDs without giving the provider reference data.
        cases = ledger()[1:] + ledger_transfer()
        probes = list(zip(cases, [["", "Z9"], ["Q-5", "M-17"], ["92", "X3", "42", 42]], strict=True))
        # Both members of a pair have the same net. The other member's
        # duplicated ID occurs only once in this input.
        larger = ledger_scale()
        for sale, refund in zip(larger[::2], larger[1::2], strict=True):
            probes.append((sale, [refund["summary"]["duplicate_id"]]))
            probes.append((refund, [sale["summary"]["duplicate_id"]]))
        with provider("ollama-text") as (scenario, base):
            for case, wrong in probes:
                source = case["files"]["ledger.csv"].encode()
                (work / "ledger.csv").write_bytes(source)
                (self.root / "check.json").write_bytes(json.dumps(case["contract"]).encode())
                expected = case["summary"]
                for candidate in [expected["duplicate_id"], *wrong]:
                    with self.subTest(case=case["name"], candidate=candidate):
                        proposal = blank if candidate == "" else json.dumps(dict(duplicate_id=candidate))
                        (work / "review.json").write_bytes(proposal.encode())
                        run = subprocess.run(
                            [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm",
                             "--workspace", "work", "--tools", case["tools"], "--write-path", "review.json",
                             "--contract", "check.json", "--flow", program, "--ephemeral", "--json",
                             "--timeout-seconds", "15", "--retry-delay-ms", "1", "Review."],
                            cwd=self.root, env=child_env(), capture_output=True, timeout=20)
                        valid = candidate == expected["duplicate_id"]
                        self.assertEqual(run.returncode, 0 if valid else 3, (run.stderr, run.stdout))
                        result = json.loads(run.stdout)
                        self.assertEqual(result["status"], "completed" if valid else "failed")
                        self.assertEqual(result["verification"]["status"], "verified")
                        if valid:
                            self.assertEqual(json.loads(result["text"]), expected)
                        else:
                            self.assertNotIn("net_cents", result["text"])
                        self.assertEqual((work / "ledger.csv").read_bytes(), source)
                        self.assertEqual((work / "review.json").read_bytes(), proposal.encode())
            self.assertEqual(scenario.errors, [])

    def test_ledger_contract_can_reject_empty_values_before_the_required_flow(self):
        from slm_tasks import ledger_checked

        case = ledger_checked()[1]
        work = self.root / "work"
        work.mkdir()
        (work / "ledger.csv").write_bytes(case["files"]["ledger.csv"].encode())
        (self.root / "check.json").write_bytes(json.dumps(case["contract"]).encode())
        # This provider makes no correction. A failed contract spends its
        # allowed repair before pausing; a wrong paid ID reaches the Flow.
        with provider("ollama-text") as (scenario, base):
            for candidate in ["", None, " ", "J3", "Z9", "V7"]:
                with self.subTest(candidate=candidate):
                    raw = json.dumps(dict(duplicate_id=candidate)).encode()
                    (work / "review.json").write_bytes(raw)
                    run = subprocess.run(
                        [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm",
                         "--workspace", "work", "--tools", case["tools"], "--write-path", "review.json",
                         "--contract", "check.json", "--flow", ROOT / "examples/flows/ledger.json",
                         "--ephemeral", "--json", "--timeout-seconds", "15", "--retry-delay-ms", "1", "Review."],
                        cwd=self.root, env=child_env(), capture_output=True, timeout=20)
                    result = json.loads(run.stdout)
                    receipt = result["verification"]
                    self.assertEqual(receipt["artifact_hashes"]["review"]["sha256"], sha256(raw).hexdigest())
                    outcome = (run.returncode, result["status"], receipt["status"], result["model_requests"])
                    if candidate in ("", None):
                        self.assertEqual(outcome, (130, "paused", "failed", 2))
                        self.assertEqual(receipt["errors"], ["assertion 1 is false"])
                    elif candidate == "V7":
                        self.assertEqual(outcome, (0, "completed", "verified", 1))
                        self.assertEqual(json.loads(result["text"]), case["summary"])
                    else:
                        self.assertEqual(outcome, (3, "failed", "verified", 1))
                    self.assertEqual((work / "review.json").read_bytes(), raw)
            self.assertEqual(scenario.errors, [])

    def test_ledger_repair_keeps_the_grant_and_runs_the_required_flow_once_on_the_new_bytes(self):
        from benchmark_slm_tasks import evidence, flags, ledger_checked, ok

        case = ledger_checked()[-1]
        work = self.root / "work"
        work.mkdir()
        source = case["files"]["ledger.csv"].encode()
        (work / "ledger.csv").write_bytes(source)
        (self.root / "contract.json").write_bytes(json.dumps(case["contract"]).encode())
        (self.root / "ledger-flow.json").write_bytes(json.dumps(case["flow"]).encode())
        arguments = flags(case, 16384, 42, restrict_writes=True)
        arguments[arguments.index("--ollama") + 1] = "fixture:local"
        with provider("ollama-ledger-repair") as (scenario, base):
            run = subprocess.run([BINARY, *arguments, "--base-url", base, "--retry-delay-ms", "1", "-"],
                                 input=case["prompt"].encode(), cwd=self.root, env=child_env(),
                                 capture_output=True, timeout=20)
            self.assertEqual(scenario.errors, [])
            self.assertEqual(run.returncode, 0, (run.stderr, run.stdout))
            self.assertEqual(len(scenario.requests), 6)
        report = json.loads(run.stdout)
        self.assertEqual((report["status"], report["verification"]["status"]), ("completed", "verified"))
        self.assertEqual(json.loads(report["text"]), case["summary"])
        self.assertEqual((work / "ledger.csv").read_bytes(), source)
        final = (work / "review.json").read_bytes()
        self.assertEqual(json.loads(final), case["outputs"]["review.json"])
        digest = sha256(final).hexdigest()
        self.assertEqual(report["verification"]["artifact_hashes"]["review"]["sha256"], digest)
        record = evidence(self.root / "run.sqlite")
        self.assertEqual(record["repairs"], 1)
        self.assertEqual([g["write_paths"] for g in record["generations"]], [{"write_file": ["review.json"]}] * 6)
        self.assertEqual([c["name"] for c in record["calls"]], ["read_file", "write_file", "write_file", "task_check"])
        self.assertEqual(record["calls"][1]["sha256"], sha256(b'{"duplicate_id": ""}').hexdigest())
        self.assertEqual(record["calls"][2]["sha256"], digest)
        self.assertEqual(record["flow"]["instances"], {"ledger-1": "completed"})
        steps = record["flow"]["calls"]
        self.assertEqual([c["save"] for c in steps], ["check", "review", "copies", "sales", "refunds", "totals"])
        self.assertTrue(all(ok(c) for c in record["calls"] + steps))
        self.assertEqual(steps[1]["sha256"], digest)
        self.assertEqual(steps[2]["selection"]["matched"], 3)

    def test_agent_cannot_cancel_or_replace_a_required_ledger_report(self):
        examples = ROOT / "examples"
        (self.root / "ledger.csv").write_bytes((examples / "slm" / "ledger.csv").read_bytes())
        (self.root / "reminder.json").write_bytes(json.dumps({
            "version": 1, "id": "reminder", "required": False,
            "on": {"type": "after", "milliseconds": 60000},
            "steps": [{"op": "return", "value": None}],
        }).encode())
        for candidate in ("A", "B"):
            with self.subTest(candidate=candidate), provider("ollama-flow-controls") as (scenario, base):
                (self.root / "review.json").write_bytes(json.dumps(dict(duplicate_id=candidate)).encode())
                result = subprocess.run(
                    [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm",
                     "--tools", "read_file,calculate,task_check", "--contract", examples / "slm" / "check-ledger.json",
                     "--flow", examples / "flows" / "ledger.json", "--flow", "reminder.json",
                     "--ephemeral", "--json", "--timeout-seconds", "15", "Report."],
                    cwd=self.root, env=child_env(), capture_output=True, timeout=20)
                self.assertEqual(scenario.errors, [])
                self.assertEqual(len(scenario.requests), 2)
                replies = [m["content"] for m in scenario.requests[1]["messages"] if m["role"] == "tool"]
                self.assertEqual(len(replies), 3)
                self.assertIn("flow_required", replies[0])
                self.assertIn("flow_report", replies[1])
                self.assertEqual(json.loads(replies[2]), {"cancelled": "reminder"})
                self.assertEqual(result.returncode, 0 if candidate == "A" else 3, (result.stderr, result.stdout))
                run = json.loads(result.stdout)
                self.assertEqual(run["verification"]["status"], "verified")
                self.assertEqual(run["status"], "completed" if candidate == "A" else "failed")
                if candidate == "A":
                    self.assertEqual(json.loads(run["text"])["net_cents"], 9180)

    def test_pinned_checks_do_not_instruct_the_model_to_use_a_withheld_tool(self):
        example = ROOT / "examples" / "slm"
        (self.root / "charges.json").write_bytes((example / "charges.json").read_bytes())
        for preset in ([], ["--slm"]):
            with self.subTest(preset=preset), provider("ollama-text") as (scenario, base):
                run = subprocess.run(
                    [str(BINARY), "run", "--ollama", "fixture:local", *preset, "--base-url", base,
                     "--tools", "none", "--ephemeral", "--timeout-seconds", "15", "--retry-delay-ms", "1",
                     "--contract", str(example / "check-invoice.json"), "--json", "Verify the invoice."],
                    cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
                )
                self.assertEqual(run.returncode, 3, (run.stdout, run.stderr, scenario.errors))
                self.assertEqual(json.loads(run.stdout)["verification"]["status"], "failed")
                self.assertEqual(len(scenario.requests), 2)
                self.assertEqual(scenario.errors, [])
                for body in scenario.requests:
                    self.assertNotIn("task_check", {t["function"]["name"] for t in body.get("tools", [])})
                    context = "\n".join(m["content"] for m in body["messages"])
                    self.assertNotIn("task_check", context)
                    self.assertIn("with_fee", context)
                    if preset:
                        self.assertNotIn('"max_words":null', context)

    def test_slm_writable_session_requires_an_explicit_grant_on_reopen(self):
        checkpoint = self.root / "writable.json"
        args = ("--session-file", str(checkpoint))
        with provider("ollama-text") as (scenario, base):
            run = self.local_ask(base, *args, "--tools", "read_file,write_file")
            self.assertEqual(run.returncode, 0, run.stderr)
            original = checkpoint.read_bytes()
            reopen = self.local_ask(base, *args)
            self.assertNotEqual(reopen.returncode, 0)
            self.assertIn("session_tools", reopen.stderr)
            self.assertEqual(checkpoint.read_bytes(), original)
            self.assertEqual(len(scenario.requests), 1)

    def test_write_paths_enforce_each_call_in_a_group_and_pin_the_session(self):
        checkpoint = self.root / "scoped.json"
        source = self.root / "numbers.json"
        original = source.read_bytes()
        base_args = ["--session-file", str(checkpoint), "--tools", "read_file,write_file"]
        paths = ["--write-path", "out/report.txt", "--write-path", "other.txt"]
        with provider("ollama-write-scope") as (scenario, base):
            first = self.local_ask(base, *base_args, *paths)
            self.assertEqual(first.returncode, 0, (first.stderr, scenario.errors))
            request, follow = scenario.requests
            schemas = {t["function"]["name"]: t["function"]["parameters"] for t in request["tools"]}
            self.assertEqual(schemas["write_file"]["properties"]["path"]["enum"], ["other.txt", "out/report.txt"])
            self.assertNotIn("enum", schemas["read_file"]["properties"]["path"])
            self.assertNotIn(self.root.name, json.dumps(schemas))
            denied, allowed = [m for m in follow["messages"] if m["role"] == "tool"]
            self.assertIn("write_denied", denied["content"])
            self.assertIn("out/report.txt", denied["content"])
            self.assertEqual(json.loads(allowed["content"])["written_bytes"], len("replacement"))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual((self.root / "out/report.txt").read_bytes(), b"replacement")
            saved = checkpoint.read_bytes()
            for changes in [[], paths[:2], [*paths, "--write-path", "numbers.json"],
                            [*paths, "--workspace", str(self.root / "out")]]:
                refused = self.local_ask(base, *base_args, *changes)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("session_tools", refused.stderr)
                self.assertEqual(checkpoint.read_bytes(), saved)
            self.assertEqual(len(scenario.requests), 2)
            restored = self.local_ask(base, *base_args, *paths[2:], *paths[:2])
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(len(scenario.requests), 3)
            self.assertEqual(scenario.errors, [])

    def test_scoped_worker_rechecks_a_parent_link_created_after_startup(self):
        target = self.root / "inputs"
        target.mkdir()
        link = self.root / "out"
        with provider("ollama-write-scope") as (scenario, base):
            worker = Worker([BINARY, "worker", "--ollama", "fixture:local", "--base-url", base, "--slm",
                             "--tools", "write_file", "--write-path", "out/report.txt", "--ephemeral"], self.root)
            try:
                worker.until("ready")
                if os.name == "nt":
                    import _winapi
                    _winapi.CreateJunction(str(target), str(link))
                else:
                    link.symlink_to(target, target_is_directory=True)
                worker.send(dict(type="prompt", text="Complete the fixture task."))
                worker.until("turn_end")
                _, follow = scenario.requests
                results = [m for m in follow["messages"] if m["role"] == "tool"]
                self.assertEqual(len(results), 2)
                self.assertTrue(all("write_denied" in m["content"] for m in results))
                self.assertEqual(list(target.iterdir()), [])
            finally:
                worker.close()
            self.assertEqual(scenario.errors, [])

    def test_scoped_supervisor_rejects_writable_children_and_enforces_flow_destinations(self):
        checkpoint = self.root / "scoped.sqlite"
        source = self.root / "numbers.json"
        original = source.read_bytes()
        flow = self.root / "write.json"
        steps = []
        for name, path in [("allowed", "out.txt"), ("denied", "numbers.json")]:
            steps.extend([
                {"op": "tool", "name": "write_file", "arguments": {"path": path, "content": "result"}, "save": name},
                {"op": "assert", "condition": {"op": "eq", "left": {"ref": f"vars.{name}.ok"}, "right": True}},
            ])
        flow.write_bytes(json.dumps({
            "version": 1, "id": "write", "required": True,
            "on": {"type": "event", "kind": "agent.completed", "source": "root"}, "steps": steps,
        }).encode())
        with provider("ollama-writable-child") as (scenario, base):
            run = subprocess.run(
                [BINARY, "run", "--ollama", "fixture:local", "--base-url", base, "--slm", "--swarm",
                 "--run-file", checkpoint, "--flow", flow, "--tools", "write_file", "--write-path", "out.txt",
                 "--json", "Prepare the report."], cwd=self.root, env=child_env(), capture_output=True, timeout=20)
            self.assertEqual(scenario.errors, [])
            self.assertEqual(run.returncode, 3, (run.stderr, run.stdout))
            self.assertEqual(json.loads(run.stdout)["agents"], 1)
            self.assertIn("write_denied", scenario.requests[-1]["messages"][-1]["content"])
        with closing(sqlite3.connect(checkpoint.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            effects = [json.loads(row[0]) for row in db.execute("SELECT record FROM effects ORDER BY rowid")]
        allowed, denied = [e["result"] for e in effects if e["request"]["type"] == "flow_tool"]
        self.assertFalse(allowed["is_error"])
        self.assertTrue(denied["is_error"])
        self.assertIn("write_denied", denied["content"])
        self.assertEqual((self.root / "out.txt").read_bytes(), b"result")
        self.assertEqual(source.read_bytes(), original)

    def test_scoped_run_keeps_permissions_across_a_reply_only_correction_and_resume(self):
        from benchmark_slm_tasks import evidence

        contract = self.root / "answer.json"
        contract.write_bytes(json.dumps(dict(version=1, reply_pattern="[A-Z_]+", max_repairs=1)).encode())
        checkpoint = self.root / "answer.sqlite"
        with provider("ollama-reply") as (scenario, base):
            common = ["--ollama", "fixture:local", "--base-url", base, "--slm", "--tools", "task_check,write_file",
                      "--run-file", checkpoint, "--json"]
            paths = ["--write-path", "result.txt"]
            run = subprocess.run([BINARY, "run", *common, *paths, "--contract", contract, "Give only the code."],
                                 cwd=self.root, env=child_env(), capture_output=True, timeout=20)
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(json.loads(run.stdout)["verification"]["status"], "verified")
            grants = [g["write_paths"] for g in evidence(checkpoint)["generations"]]
            self.assertEqual(grants, [{"write_file": ["result.txt"]}] * 2 + [{}])
            for changes in [[], ["--write-path", "new.txt"], [*paths, "--write-path", "more.txt"]]:
                refused = subprocess.run([BINARY, "resume", *common, *changes], cwd=self.root, env=child_env(),
                                         capture_output=True, timeout=20)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(b"run_tools", refused.stderr)
            restored = subprocess.run([BINARY, "resume", *common, *paths], cwd=self.root, env=child_env(),
                                      capture_output=True, timeout=20)
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(json.loads(restored.stdout)["text"], "LOCAL_OK")
            self.assertEqual(len(scenario.requests), 3)
            self.assertEqual(scenario.errors, [])

    def test_reopening_with_more_installed_tools_keeps_the_saved_read_only_scope(self):
        args = ("--session-file", str(self.root / "narrow.json"))
        with provider("ollama-text") as (_, base):
            run = self.local_ask(base, *args, "--tools", "read_file")
            self.assertEqual(run.returncode, 0, run.stderr)
        with provider("ollama-undeclared") as (scenario, base):
            run = self.local_ask(base, *args, "--tools", "read_file,write_file")
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])
            self.assertEqual([t["function"]["name"] for t in scenario.requests[0]["tools"]], ["read_file"])
            self.assertFalse((self.root / "must-not-exist.txt").exists())

    def test_slm_rows_only_expands_the_calculator_schema_and_keeps_permissions(self):
        def listing(*flags):
            run = subprocess.run([BINARY, "tools", *flags], env=child_env(), cwd=self.root,
                                 capture_output=True, check=True, timeout=10)
            return {t["name"]: t for t in json.loads(run.stdout)["tools"]}

        normal = listing("--slm")
        extended = listing("--slm-rows", "--slm")
        for catalog, keys in [(normal, {"path", "expression"}),
                              (extended, {"path", "expression", "filter", "unique_by"})]:
            self.assertEqual(set(catalog), {"read_file", "list_directory", "glob_files", "search_files", "calculate"})
            self.assertFalse(any(t["writes"] for t in catalog.values()))
            self.assertEqual(set(catalog["calculate"]["input_schema"]["properties"]), keys)
        self.assertEqual(listing("--slm", "--slm-rows", "--tools", "read_file"), {"read_file": normal["read_file"]})
        invalid = subprocess.run([BINARY, "tools", "--slm-rows"], env=child_env(), cwd=self.root, capture_output=True, timeout=10)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn(b"--slm-rows requires --slm", invalid.stderr)
        with provider("ollama-text") as (scenario, base):
            options = ["--tools", "calculate", "--session-file", "rows.json"]
            created = self.local_ask(base, *options, "--slm-rows")
            self.assertEqual(created.returncode, 0, created.stderr)
            narrowed = self.local_ask(base, *options)
            self.assertIn("session_tools", narrowed.stderr)
            restored = self.local_ask(base, *options, "--slm-rows")
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.requests[1]["tools"], scenario.requests[0]["tools"])
            self.assertIn("filter", scenario.requests[0]["tools"][0]["function"]["parameters"]["properties"])

    def test_slm_calculator_accepts_only_deliberate_bounded_formulas(self):
        (self.root / "values.csv").write_bytes(b'city,fees\r\n"A, B",8.51\r\nCD,1.50\r\n')
        for expression, expected in [("round(mean(fees), 2)", "5.010000000000"),
                                     ("sum('fees')", "10.010000000000"), ('sum("fees")', "10.010000000000"),
                                     ("sum('*')", None), ("sum('fees') + 'city'", None),
                                     ("fees * 2", None), ("sum(fees); 1", None)]:
            run = subprocess.run(
                [str(BINARY), "tool", "calculate", "--slm", "-"], cwd=self.root, env=child_env(),
                input=json.dumps(dict(expression=expression, path="values.csv")), capture_output=True,
                text=True, encoding="utf-8", timeout=10,
            )
            if expected is None:
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("calculate_", run.stderr)
            else:
                self.assertEqual(run.returncode, 0, run.stderr)
                data = json.loads(json.loads(run.stdout)["content"])
                self.assertEqual(data["results"]["result"]["decimal_approx"], expected)
                self.assertEqual(data["source"]["path"], "values.csv")

    def test_calculator_hints_yield_the_reference_totals_without_a_model(self):
        from slm_tasks import FORMULA_HINTS, formulas

        for case in formulas():
            for path, text in case["files"].items():
                (self.root / path).write_bytes(text.encode())
            previous = []
            hints = FORMULA_HINTS[case["name"]]
            for (path, expected), formula in zip(case["calculations"], hints, strict=True):
                self.assertIn(formula, case["prompt"])
                if path:
                    args = dict(expression=formula, path=path)
                    source = dict(path=path, sha256=sha256(case["files"][path].encode()).hexdigest())
                else:
                    x, y = previous
                    args = dict(expression=formula.replace("X", x).replace("Y", y))
                    source = None
                raw = subprocess.check_output([BINARY, "tool", "calculate", "--slm", "-"],
                                              input=json.dumps(args).encode(), cwd=self.root, env=child_env(), timeout=10)
                receipt = json.loads(json.loads(raw)["content"])
                self.assertEqual(receipt["source"], source)
                result = receipt["results"]["result"]
                self.assertEqual(Fraction(int(result["numerator"]), int(result["denominator"])), Fraction(expected))
                previous.append(result["decimal_approx"])

    def test_filtered_csv_and_json_round_once_like_decimal_across_signed_adjustments(self):
        import csv
        from decimal import Decimal, ROUND_HALF_UP
        from io import StringIO

        # Compare all subsets to the known unique adjustments. The two extra
        # rows must be excluded for different reasons: status and duplication.
        adjustments = ["-0.010", "2.670", "-10.002", "0.005", "0.000000000000001"]
        for mask in range(1 << len(adjustments)):
            values = ["0.005"] + [n for i, n in enumerate(adjustments) if mask & (1 << i)]
            expected = sum(map(Decimal, values)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            for ext in ("csv", "json"):
                with self.subTest(mask=mask, ext=ext):
                    keep, skip = ("yes", "no") if ext == "csv" else (True, False)
                    rows = [{"id": f"β,{i}", "posted": keep, "net USD": v} for i, v in enumerate(values)]
                    rows.insert(0, {"id": "β,0", "posted": skip, "net USD": "9999.99"})
                    rows.append(rows[1])
                    if ext == "csv":
                        buf = StringIO(newline="")
                        writer = csv.DictWriter(buf, fieldnames=rows[0].keys())
                        writer.writeheader()
                        writer.writerows(rows)
                        source = buf.getvalue().encode()
                    else:
                        source = json.dumps(rows[::-1], ensure_ascii=False).encode()
                    path = "adjustments." + ext
                    (self.root / path).write_bytes(source)
                    args = dict(path=path, expression="round(sum('net USD'), 2)", filter={"posted": keep},
                                unique_by="id")
                    raw = subprocess.check_output([BINARY, "tool", "calculate", "--slm", "--slm-rows", "-"],
                                                  input=json.dumps(args).encode(), cwd=self.root,
                                                  env=child_env(), timeout=10)
                    receipt = json.loads(json.loads(raw)["content"])
                    self.assertEqual(receipt["source"], dict(path=path, sha256=sha256(source).hexdigest()))
                    self.assertEqual(receipt["selection"], dict(total=len(rows), matched=len(rows) - 1, used=len(values)))
                    result = receipt["results"]["result"]
                    actual = Fraction(int(result["numerator"]), int(result["denominator"]))
                    self.assertEqual(actual, Fraction(expected))

    def test_calculator_validates_original_argument_bytes_before_decoding(self):
        for flags in ([], ["--slm"], ["--slm", "--slm-rows"]):
            for arguments in [b'{"expression":50.970000000000001}', b'{"expression":55,"expression":4}',
                              br'{"expression":"sum(x)","data":[{"x":1,"\u0078":3}]}',
                              b'{"expression":"sum(x)","data":[{"x":1}],"filter":{"x":1,"x":2}}']:
                run = subprocess.run([BINARY, "tool", "calculate", *flags, "-"], input=arguments,
                                     cwd=self.root, env=child_env(), capture_output=True, timeout=10)
                self.assertNotEqual(run.returncode, 0, arguments)
                self.assertIn(b"tool_arguments:", run.stderr)
            precise = subprocess.run([BINARY, "tool", "calculate", *flags, "-"],
                                     input=b'{"expression":"50.970000000000001"}', check=True,
                                     cwd=self.root, env=child_env(), capture_output=True, timeout=10)
            result = json.loads(json.loads(precise.stdout)["content"])["results"]["result"]
            self.assertEqual(result["value"], "50970000000000001/1000000000000000")

    def test_calculator_filtering_requires_consistent_rows_and_reports_source_counts(self):
        data = b"sku,group,price\nP,ABC,4.50\nP,ABC,4.50\nP,XYZ,7.20\nQ,ABC,1.25\n"
        (self.root / "catalog.csv").write_bytes(data)
        for filter_, error in [({"group": "ABC"}, None), ({}, "calculate_conflict"),
                               ({"group": "ZZZ"}, "calculate_filter"), ({"group": ["ABC"]}, "calculate_filter")]:
            args = dict(path="catalog.csv", expression="sum(price)", filter=filter_, unique_by="sku")
            run = subprocess.run(
                [str(BINARY), "tool", "calculate", "--slm", "-"], cwd=self.root, env=child_env(),
                input=json.dumps(args), capture_output=True, text=True, encoding="utf-8", timeout=10,
            )
            if error:
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(error, run.stderr)
            else:
                self.assertEqual(run.returncode, 0, run.stderr)
                receipt = json.loads(json.loads(run.stdout)["content"])
                self.assertEqual(receipt["results"]["result"]["value"], "23/4")
                self.assertEqual(receipt["selection"], dict(total=4, matched=3, used=2))
            self.assertEqual((self.root / "catalog.csv").read_bytes(), data)

    def test_ollama_only_explicit_overflow_triggers_a_bounded_compaction(self):
        (self.root / "large.txt").write_text("evidence " * 400, encoding="utf-8")
        with provider("ollama-overflow") as (scenario, base):
            run = self.local_ask(base, "--ephemeral", "--tools", "read_file", "--model-param", 'stop=["END"]')
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(len(scenario.requests), 4)
            result = json.loads(run.stdout)["result"]
            self.assertEqual((result["tool_calls"], result["compactions"]), (1, 1))
            self.assertEqual(scenario.errors, [])
        with provider("ollama-error") as (scenario, base):
            run = self.local_ask(base, "--ephemeral")
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(len(scenario.requests), 1)
            self.assertIn("HTTP 400", run.stderr)

    def test_small_visible_exchange_compacts_without_another_generation(self):
        with provider("ollama-verbose") as (scenario, base):
            run = subprocess.run(
                [str(BINARY), "ask", "--ollama", "fixture:local", "--slm", "--base-url", base,
                 "--thinking", "enabled", "--context-window", "4096", "--events", "--retries", "0",
                 "--session-file", "checkpoint.json", "Complete the fixture task."],
                cwd=self.root, env=child_env(), capture_output=True, text=True, encoding="utf-8", timeout=20,
            )
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])
            events = [json.loads(line) for line in run.stdout.splitlines()]
            self.assertEqual([e["type"] for e in events if e["type"].startswith("compaction_")],
                             ["compaction_start", "compaction_end"])
            result = next(e["result"] for e in events if e["type"] == "turn_end")
            self.assertEqual((result["compactions"], result["tool_calls"], result["model_steps"]), (1, 1, 2))
            saved = json.loads((self.root / "checkpoint.json").read_bytes())
            self.assertEqual(saved["messages"][1]["reasoning"], "synthetic" * 450)
            self.assertEqual(saved["messages"][1]["tool_calls"][0]["id"], "call_a")

    def test_slm_repeated_log_lines_keep_tool_roles_and_full_saved_content(self):
        logs = [f"id={i}\n" + "unchanged\n" * 120 + "end\n" for i in range(3)]
        for i, text in enumerate(logs):
            (self.root / f"{i}.log").write_bytes(text.encode())
        checkpoint = self.root / "logs.json"
        with provider("ollama-fold") as (scenario, base):
            run = self.local_ask(base, "--session-file", str(checkpoint), "--context-window", "4096")
            self.assertEqual(run.returncode, 0, (run.stderr, scenario.errors))
            self.assertEqual(len(scenario.requests), 2)
            self.assertEqual(scenario.errors, [])
            result = json.loads(run.stdout)["result"]
            self.assertEqual((result["compactions"], result["tool_calls"]), (0, 3))
            saved = json.loads(checkpoint.read_bytes())
            self.assertEqual([m["content"] for m in saved["messages"] if m["role"] == "tool"], logs)

    def test_chat_reasoning_configuration_streaming_and_tool_replay(self):
        checkpoint = self.root / "reasoning.json"
        with provider("chat-reasoning") as (scenario, base):
            result = self.ask(base, "--session-file", str(checkpoint), "--tools", "read_file",
                              "--reasoning", "high", "--thinking", "enabled", "--output-limit-field", "max_tokens")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["result"]["usage"]["reasoning_tokens"], 24)
            self.assertEqual(scenario.errors, [])
            saved = json.loads(checkpoint.read_text())
            self.assertEqual(saved["messages"][1]["reasoning"], "planned step")
            self.assertEqual(saved["config"]["model_options"]["reasoning"]["effort"], "high")
            self.assertNotIn("fixture-key", checkpoint.read_text())

    def test_responses_sse_and_json_preserve_opaque_reasoning_after_reopen(self):
        for mode in ("responses-sse", "responses-json"):
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                checkpoint = self.root / f"{mode}.json"
                profile = self.root / "model.json"
                profile.write_text(json.dumps({
                    "base_url": base, "api": "responses", "api_key": "fixture-key",
                    "model_id": "fixture-model", "context_window": 32768,
                    "reasoning": {"effort": "low", "summary": "auto"},
                }))
                options = ("--session-file", str(checkpoint), "--config", str(profile), "--tools", "read_file")
                result = self.ask(base, *options)
                self.assertEqual(result.returncode, 0, result.stderr)
                task = json.loads(result.stdout)["result"]
                self.assertEqual(task["text"], "BASELINE_OK")
                self.assertEqual(task["tool_calls"], 1)
                self.assertEqual(task["usage"]["reasoning_tokens"], 24)
                self.assertEqual(task["usage"]["cache_read_tokens"], 128)
                self.assertIn("opaque-fixture", checkpoint.read_text())
                self.assertNotIn("fixture-key", checkpoint.read_text())
                result = self.ask(base, *options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["result"]["tool_calls"], 0)
                self.assertEqual(scenario.errors, [])

    def test_responses_incomplete_and_disconnected_streams_never_dispatch_tools(self):
        for mode in ("responses-incomplete", "responses-broken"):
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                result = self.ask(base, "--ephemeral", "--tools", "write_file", "--api", "responses",
                                  "--reasoning", "low", "--reasoning-summary", "auto")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(scenario.requests), 2)
                self.assertFalse((self.root / "must-not-exist.txt").exists())
                self.assertEqual(scenario.errors, [])

    def test_auto_compaction_and_explicit_provider_overflow_preserve_full_history(self):
        evidence = "fixture-evidence " * 1000
        (self.root / "large.txt").write_text(evidence)
        for mode in ("compact-many", "compact-overflow"):
            with self.subTest(mode=mode), provider(mode) as (scenario, base):
                checkpoint = self.root / f"{mode}.json"
                context_bytes = "131072" if mode == "compact-overflow" else "8192"
                result = self.ask(base, "--session-file", str(checkpoint), "--tools", "read_file",
                                  "--context-bytes", context_bytes, "--max-output-tokens", "1024")
                self.assertEqual(result.returncode, 0, result.stderr)
                task = json.loads(result.stdout)["result"]
                count = 5 if mode == "compact-many" else 1
                self.assertEqual(task["compactions"], count)
                self.assertEqual(task["tool_calls"], count)
                self.assertEqual(task["model_steps"], count + 1)
                saved = json.loads(checkpoint.read_text())
                self.assertEqual(saved["version"], 3)
                self.assertEqual(saved["checkpoint"]["sequence"], count)
                results = [m["content"] for m in saved["messages"] if m["role"] == "tool"]
                self.assertEqual(results, [evidence] * count)
                self.assertEqual(scenario.errors, [])

    def test_failed_compaction_keeps_original_history_and_pending_state(self):
        evidence = "fixture-evidence " * 1000
        (self.root / "large.txt").write_text(evidence)
        checkpoint = self.root / "failed-compaction.json"
        with provider("compact-bad") as (scenario, base):
            result = self.ask(base, "--session-file", str(checkpoint), "--tools", "read_file",
                              "--context-bytes", "8192", "--max-output-tokens", "1024")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("compaction_failed", result.stderr)
            saved = json.loads(checkpoint.read_text())
            self.assertIsNone(saved["checkpoint"])
            self.assertEqual(saved["phase"]["state"], "compact")
            self.assertEqual(saved["messages"][-1]["content"], evidence)
            self.assertEqual(scenario.errors, [])

    def test_killed_compaction_recovers_without_reexecuting_recorded_tools(self):
        (self.root / "large.txt").write_text("fixture-evidence " * 1000)
        checkpoint = self.root / "compact-recover.json"
        with provider("compact-hold") as (scenario, base):
            options = ("--session-file", str(checkpoint), "--tools", "read_file",
                       "--context-bytes", "8192", "--max-output-tokens", "1024", "--json")
            process = subprocess.Popen(
                self.args("ask", base, *options, "Complete the fixture task."),
                cwd=self.root, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8",
            )
            try:
                self.assertTrue(scenario.started.wait(timeout=10))
                self.assertEqual(json.loads(checkpoint.read_text())["phase"]["state"], "compact")
                process.kill()
                process.communicate(timeout=10)
                result = subprocess.run(
                    self.args("resume", base, *options), cwd=self.root, env=child_env(),
                    capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                task = json.loads(result.stdout)["result"]
                self.assertEqual(task["tool_calls"], 1)
                self.assertEqual(task["compactions"], 1)
                self.assertEqual(scenario.state["reads"], 1)
                self.assertEqual(scenario.errors, [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=10)

    def test_invalid_protocol_reasoning_and_context_fail_before_network(self):
        with provider("text") as (scenario, base):
            for options in [
                ("--api", "messages"),
                ("--reasoning-summary", "auto"),
                ("--context-window", "1023"),
                ("--api", "responses", "--thinking", "enabled"),
                ("--reasoning", "invented"),
            ]:
                result = self.ask(base, "--ephemeral", "--tools", "none", *options)
                self.assertNotEqual(result.returncode, 0, options)
                self.assertNotIn("fixture-key", result.stderr)
            self.assertEqual(scenario.requests, [])

    def test_compaction_events_keep_checkpoint_text_out_of_the_answer_stream(self):
        (self.root / "large.txt").write_text("fixture-evidence " * 1000)
        with provider("compact-many") as (scenario, base):
            result = subprocess.run(
                self.args("ask", base, "--ephemeral", "--tools", "read_file",
                          "--context-bytes", "8192", "--max-output-tokens", "1024",
                          "--events", "Complete the fixture task."),
                cwd=self.root, env=child_env(), capture_output=True, text=True,
                encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            events = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(sum(e["type"] == "compaction_end" for e in events), 5)
            visible = "".join(e["delta"] for e in events if e["type"] == "text_delta")
            self.assertEqual(visible, "BASELINE_OK")
            self.assertEqual(scenario.errors, [])

    def test_responses_compaction_preserves_opaque_history_without_summarizing_it(self):
        evidence = "fixture-evidence " * 1000
        (self.root / "large.txt").write_text(evidence)
        checkpoint = self.root / "responses-compact.json"
        with provider("responses-compact") as (scenario, base):
            result = self.ask(base, "--session-file", str(checkpoint), "--tools", "read_file",
                              "--context-bytes", "8192", "--max-output-tokens", "1024",
                              "--api", "responses", "--reasoning", "low")
            self.assertEqual(result.returncode, 0, result.stderr)
            task = json.loads(result.stdout)["result"]
            self.assertEqual(task["text"], "BASELINE_OK")
            self.assertEqual(task["compactions"], 1)
            self.assertEqual(task["model_steps"], 2)
            self.assertEqual(task["tool_calls"], 1)
            self.assertEqual(task["usage"]["reasoning_tokens"], 36)
            saved = json.loads(checkpoint.read_text())
            self.assertEqual(saved["messages"][1]["response_items"][0]["encrypted_content"], "opaque-compaction-fixture")
            self.assertEqual(saved["messages"][2]["content"], evidence)
            self.assertEqual(scenario.errors, [])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path)
    args, remaining = parser.parse_known_args()
    if args.binary:
        BINARY = args.binary.resolve()
    unittest.main(argv=[sys.argv[0], *remaining], verbosity=2)
