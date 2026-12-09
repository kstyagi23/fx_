"""Exercise the built executable and shared library without external models."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
import psutil

from mock_provider import EXPECTED, NUMBERS, provider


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

    def test_git_milestone_verification_and_deferred_publication_recover_after_kill(self):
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
                ("--context-window", "1024"),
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
