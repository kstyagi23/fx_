"""Bounded live domain evaluation, with external Windows process-family accounting."""

import argparse
from contextlib import closing
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

import psutil

from domain_cases import verify_task


ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "benchmarks/domains-v1"
MIB = 1024 * 1024


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class Accounting(ctypes.Structure):
    _fields_ = [
        ("user", ctypes.c_int64), ("kernel", ctypes.c_int64),
        ("period_user", ctypes.c_int64), ("period_kernel", ctypes.c_int64),
        ("page_faults", wintypes.DWORD), ("total_processes", wintypes.DWORD),
        ("active_processes", wintypes.DWORD), ("terminated_processes", wintypes.DWORD),
    ]


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD), ("minimum_working_set", ctypes.c_size_t),
        ("maximum_working_set", ctypes.c_size_t), ("active_process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling_class", wintypes.DWORD),
    ]


class IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in
                ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits), ("io", IoCounters), ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t), ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    ]


class MemoryCounters(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("page_faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in
        ("peak_rss", "rss", "peak_paged_pool", "paged_pool", "peak_nonpaged_pool",
         "nonpaged_pool", "pagefile", "peak_pagefile", "private")
    ]


class WindowsJob:
    """Account for short-lived descendants; never allow breakaway from this job."""

    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("This benchmark observer currently requires native Windows Job Objects.")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.SetInformationJobObject.restype = wintypes.BOOL
        self.kernel.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        ]
        self.kernel.QueryInformationJobObject.restype = wintypes.BOOL
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        self.kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.kernel.TerminateJobObject.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.kernel.GetProcessTimes.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
        ]
        self.kernel.GetProcessTimes.restype = wintypes.BOOL
        self.kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]
        self.kernel.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def assign(self, process):
        # CPython retains the CreateProcess handle even after wait(), allowing
        # exact final CPU accounting instead of losing the last sample interval.
        self.process_handle = wintypes.HANDLE(int(process._handle))
        if not self.kernel.AssignProcessToJobObject(self.handle, self.process_handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def query(self, kind, structure):
        value = structure()
        if not self.kernel.QueryInformationJobObject(self.handle, kind, ctypes.byref(value), ctypes.sizeof(value), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return value

    def accounting(self):
        value = self.query(1, Accounting)
        return {"cpu_seconds": (value.user + value.kernel) / 10_000_000,
                "total_processes": value.total_processes, "active_processes": value.active_processes}

    def pids(self):
        buffer = ctypes.create_string_buffer(8 + ctypes.sizeof(ctypes.c_size_t) * 1024)
        if not self.kernel.QueryInformationJobObject(self.handle, 3, buffer, len(buffer), None):
            raise ctypes.WinError(ctypes.get_last_error())
        count = ctypes.c_uint32.from_buffer(buffer, 4).value
        if count > 1024:
            raise RuntimeError("Process-family observation bound exceeded.")
        return list((ctypes.c_size_t * count).from_buffer(buffer, 8))

    def root_cpu(self):
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not self.kernel.GetProcessTimes(self.process_handle, ctypes.byref(created), ctypes.byref(exited),
                                          ctypes.byref(kernel), ctypes.byref(user)):
            raise ctypes.WinError(ctypes.get_last_error())
        return sum((value.dwHighDateTime << 32) + value.dwLowDateTime for value in (kernel, user)) / 10_000_000

    def root_memory(self):
        value = MemoryCounters()
        value.size = ctypes.sizeof(value)
        if not self.kernel.K32GetProcessMemoryInfo(self.process_handle, ctypes.byref(value), value.size):
            raise ctypes.WinError(ctypes.get_last_error())
        return value

    def terminate(self):
        if self.handle:
            self.kernel.TerminateJobObject(self.handle, 124)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def weighted_mean(samples, key, wall_seconds):
    """Trapezoidal mean; hold first/last measured values to lifetime boundaries."""
    points = [(row["seconds"], row[key]) for row in samples if row.get(key) is not None and row[key] > 0]
    if not points or wall_seconds <= 0:
        return None
    area = points[0][0] * points[0][1]
    for (left_time, left), (right_time, right) in zip(points, points[1:]):
        area += (right_time - left_time) * (left + right) / 2
    area += max(0, wall_seconds - points[-1][0]) * points[-1][1]
    return area / wall_seconds


def metric_summary(samples, wall_seconds, final_cpu, scope, logical_cpus):
    rss_key, private_key, cpu_key = f"{scope}_rss_bytes", f"{scope}_private_bytes", f"{scope}_cpu_seconds"
    memory = [row[rss_key] for row in samples if row.get(rss_key) and row[rss_key] > 0]
    points = [(0.0, 0.0)] + [(row["seconds"], row[cpu_key]) for row in samples if row.get(cpu_key) is not None]
    if points[-1][0] < wall_seconds:
        points.append((wall_seconds, final_cpu))
    peaks = [max(0, (right - left) / (right_time - left_time) * 100)
             for (left_time, left), (right_time, right) in zip(points, points[1:]) if right_time > left_time]
    mean = final_cpu / wall_seconds * 100
    ram_mean = weighted_mean(samples, rss_key, wall_seconds)
    private_mean = weighted_mean(samples, private_key, wall_seconds)
    return {
        "cpu_seconds": final_cpu,
        "avg_cpu_percent_one_core": mean,
        "avg_cpu_percent_host": mean / logical_cpus,
        "peak_interval_cpu_percent_one_core": max(peaks, default=0),
        "peak_interval_cpu_percent_host": max(peaks, default=0) / logical_cpus,
        "ram_avg_mib": ram_mean / MIB if ram_mean is not None else None,
        "ram_min_mib": min(memory) / MIB if memory else None,
        "ram_max_mib": max(memory) / MIB if memory else None,
        "private_commit_avg_mib": private_mean / MIB if private_mean is not None else None,
    }


def measure_process(arguments, cwd, env, stdout_path, stderr_path, timeout, interval=0.1):
    job = WindowsJob()
    samples, errors, seen_pids = [], [], set()
    finished = threading.Event()
    process = None
    root_peak = 0
    missed_process_samples = 0
    start = time.perf_counter()
    timed_out = False
    try:
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            process = subprocess.Popen(arguments, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       stdout=stdout, stderr=stderr, creationflags=0x4)
            # Assign before any user code or tool process can run.
            job.assign(process)
            psutil.Process(process.pid).resume()

            def sample():
                nonlocal root_peak, missed_process_samples
                psutil.cpu_percent(interval=None)
                while not finished.is_set():
                    try:
                        pids = job.pids()
                        root_rss = root_private = tree_rss = tree_private = 0
                        for pid in pids:
                            seen_pids.add(pid)
                            try:
                                memory = psutil.Process(pid).memory_info()
                                tree_rss += memory.rss
                                tree_private += memory.private
                                if pid == process.pid:
                                    root_rss, root_private = memory.rss, memory.private
                                    root_peak = max(root_peak, memory.peak_wset)
                            except psutil.NoSuchProcess:
                                missed_process_samples += 1
                        if root_rss:
                            samples.append({
                                "seconds": time.perf_counter() - start,
                                "harness_cpu_seconds": job.root_cpu(),
                                "workload_cpu_seconds": job.accounting()["cpu_seconds"],
                                "harness_rss_bytes": root_rss, "workload_rss_bytes": tree_rss,
                                "harness_private_bytes": root_private, "workload_private_bytes": tree_private,
                                "active_processes": len(pids), "host_cpu_percent": psutil.cpu_percent(interval=None),
                            })
                    except Exception as error:
                        errors.append(f"{type(error).__name__}: {error}")
                        break
                    finished.wait(interval)

            sampler = threading.Thread(target=sample, name="resource-observer", daemon=True)
            sampler.start()
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                job.terminate()
                process.wait(timeout=10)
            finally:
                wall_seconds = time.perf_counter() - start
                finished.set()
                sampler.join(timeout=10)
            if sampler.is_alive():
                raise RuntimeError("Resource observer did not stop.")
            account = job.accounting()
            root_cpu = job.root_cpu()
            root_peak = max(root_peak, job.root_memory().peak_rss)
            peak_commit = job.query(9, ExtendedLimits).peak_job_memory
            logical = psutil.cpu_count() or 1
            samples[:] = [row for row in samples if row["seconds"] <= wall_seconds]
            if errors or not samples:
                raise RuntimeError(f"Resource observations incomplete: {errors}")
            intervals = [right["seconds"] - left["seconds"] for left, right in zip(samples, samples[1:])]
            result = {
                "wall_seconds": wall_seconds, "exit_code": process.returncode, "observer_timeout": timed_out,
                "sample_count": len(samples), "target_interval_ms": interval * 1000,
                "median_actual_interval_ms": statistics.median(intervals) * 1000 if intervals else None,
                "max_actual_interval_ms": max(intervals) * 1000 if intervals else None,
                "first_sample_seconds": samples[0]["seconds"], "last_sample_seconds": samples[-1]["seconds"],
                "logical_cpus": logical, "os_accounted_processes": account["total_processes"],
                "sampled_distinct_processes": len(seen_pids), "exited_during_memory_observation": missed_process_samples,
                "max_sampled_active_processes": max(row["active_processes"] for row in samples),
                "active_processes_at_root_exit": account["active_processes"],
                "cpu_accounting": "Windows Job Object (family) and GetProcessTimes (root), including final counters",
                "harness": metric_summary(samples, wall_seconds, root_cpu, "harness", logical),
                "workload": metric_summary(samples, wall_seconds, account["cpu_seconds"], "workload", logical),
            }
            result["harness"]["os_peak_working_set_mib"] = root_peak / MIB
            result["workload"]["os_peak_private_commit_mib"] = peak_commit / MIB
            return result, samples
    finally:
        finished.set()
        if process is not None and process.poll() is None:
            job.terminate()
            process.kill()
            process.wait(timeout=10)
        job.close()


def provider_metadata(env_file):
    values = {}
    for raw in env_file.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    values.update(os.environ)

    def first(*keys):
        return next((values[key] for key in keys if values.get(key)), None)

    model = first("MUE_MODEL", "MUE_MODEL_ID", "CE_MODEL", "CE_MODEL_ID", "LLM_MODEL_ID", "LLM_MODEL", "OPENAI_MODEL")
    base = first("MUE_BASE_URL", "CE_BASE_URL", "LLM_BASE_URL", "OPENAI_BASE_URL") or "https://api.openai.com/v1"
    credentials = first("MUE_API_KEY", "CE_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY", "AZURE_OPENAI_API_KEY")
    if not credentials or not model:
        raise ValueError("The selected environment must explicitly configure a model and credentials.")
    return {
        "model": model, "api": first("MUE_API", "CE_API", "LLM_API") or "chat_completions",
        "provider_host": urlsplit(base).hostname, "reasoning": first("MUE_REASONING", "CE_REASONING", "LLM_REASONING"),
        "temperature": first("MUE_TEMPERATURE", "CE_TEMPERATURE"),
        "credential_source": "external environment file / environment; credentials excluded",
    }


def git_output(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8").strip()


def metadata(binary, env_file, context_window, suite):
    files = {str(path.relative_to(SUITE)).replace("\\", "/"): sha256(path)
             for path in sorted(SUITE.rglob("*")) if path.is_file()}
    return {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "suite": suite["name"], "suite_files_sha256": files,
        "binary": binary.name, "binary_bytes": binary.stat().st_size, "binary_sha256": sha256(binary),
        "binary_version": subprocess.check_output([str(binary), "--version"], text=True).strip(),
        "repository_commit": git_output("rev-parse", "HEAD"),
        "harness_source_commit": git_output("log", "-1", "--format=%H", "--", "crates", "Cargo.toml", "Cargo.lock"),
        "platform": platform.platform(), "processor": platform.processor(),
        "logical_cpus": psutil.cpu_count(), "physical_cpus": psutil.cpu_count(logical=False),
        "host_ram_bytes": psutil.virtual_memory().total, "python": sys.version.split()[0], "psutil": psutil.__version__,
        "provider": provider_metadata(env_file), "effective_context_cap": context_window,
        "limits": {key: suite[key] for key in (
            "timeout_seconds", "max_steps", "max_output_tokens", "max_requests", "max_tokens",
            "max_agents", "concurrency", "sample_interval_ms")},
        "native_tools": suite["tools"], "repetitions_per_cell": 1,
        "measurement_scope": "Local native harness + descendant tools; remote inference and observer excluded",
    }


def extract_evidence(path, destination):
    if not path.exists():
        return {"agents": [], "model_effects": [], "tool_calls": 0, "tool_errors": 0}
    with closing(sqlite3.connect(path)) as db:
        state = json.loads(db.execute("SELECT state FROM checkpoint WHERE id=1").fetchone()[0])
        records = [json.loads(row[0]) for row in db.execute("SELECT record FROM effects")]
        events = [json.loads(row[0]) for row in db.execute("SELECT record FROM events ORDER BY sequence")]
    agents = []
    for identifier, agent in state["agents"].items():
        result = agent.get("result") or {}
        agents.append({
            "id": identifier, "parent": agent.get("parent"), "level": agent["level"], "status": agent["status"],
            "prompt": state["tasks"][agent["task"]]["prompt"], "result": result,
        })
    tools, models = [], []
    for record in sorted(records, key=lambda r: int(r["id"].split("-")[-1])):
        action = record["request"]
        receipt = record.get("result") or {}
        if action["type"] == "tool":
            call = action["call"]
            try:
                arguments = json.loads(call["arguments"])
            except ValueError:
                arguments = {"unparseable": call["arguments"][:2048]}
            if "content" in arguments:
                content = arguments.pop("content")
                arguments["content_bytes"] = len(content.encode("utf-8"))
                arguments["content_sha256"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
            tools.append({"effect": record["id"], "owner": record["owner"], "name": call["name"],
                          "arguments": arguments, "result": receipt})
        elif action["type"] == "model":
            models.append({"effect": record["id"], "owner": record["owner"],
                           "purpose": action["request"].get("purpose"), "usage": receipt.get("usage"),
                           "finish_reason": receipt.get("finish_reason"), "error": receipt.get("error")})
    token_totals = {}
    for field in ("input_tokens", "output_tokens", "reasoning_tokens", "cache_read_tokens"):
        known = [item["usage"].get(field) for item in models if item.get("usage") and item["usage"].get(field) is not None]
        token_totals[field] = sum(known) if known else None
    save_json(destination / "agents.json", agents)
    save_json(destination / "tool-trace.json", tools)
    save_json(destination / "model-usage.json", {"totals": token_totals, "effects": models})
    save_json(destination / "events.json", events)
    return {
        "agents": [{"id": a["id"], "parent": a["parent"], "level": a["level"], "status": a["status"]} for a in agents],
        "tool_calls": len(tools), "tool_errors": sum(bool(item["result"].get("is_error")) for item in tools),
        "completed_children": sum(a["parent"] is not None and a["status"] == "completed" for a in agents),
        "max_agent_level": max((a["level"] for a in agents), default=0),
        "model_errors": sum(item.get("error") is not None for item in models),
        "provider_reported_usage": token_totals,
    }


def run_task(task, mode, suite, args, work_root):
    name = f"{task['id']}-{mode}"
    destination = args.output / "tasks" / name
    run_directory = work_root / name
    if destination.exists() or run_directory.exists():
        raise ValueError(f"Refusing to overwrite an existing scored task: {name}")
    destination.mkdir(parents=True)
    workspace = run_directory / "workspace"
    shutil.copytree(SUITE / task["id"], workspace)
    input_hashes = {str(p.relative_to(workspace)).replace("\\", "/"): sha256(p)
                    for p in sorted(workspace.rglob("*")) if p.is_file()}
    instructions = (SUITE / "instructions.txt").read_text(encoding="utf-8")
    if mode == "swarm":
        instructions += (
            "\nSWARM MODE: If your agent ID is root, delegate at least two meaningful, independent "
            "specialist analysis/review subtasks with agent_spawn(read_only=true), then use agent_wait "
            "to integrate their completed results. Give each child the task/file context it needs. "
            "Root owns writing deliverables and running commands. If you are a child, perform only "
            "your assigned subtask and return concise evidence and recommendations; do not repeat "
            "the root's obligation to create two children. Never substitute a claim of delegation "
            "for actual tool calls.\n"
        )
    else:
        instructions += "\nSTANDALONE MODE: Complete all analysis, implementation, and verification yourself.\n"
    instruction_file = run_directory / "instructions.txt"
    instruction_file.write_text(instructions, encoding="utf-8")
    arguments = [
        str(args.binary), "run", "--env-file", str(args.env_file), "--workspace", str(workspace),
        "--run-file", str(run_directory / "run.sqlite"), "--instructions-file", str(instruction_file),
        "--context-window", str(args.context_window), "--tools", ",".join(suite["tools"]), "--json",
        "--timeout-seconds", str(suite["timeout_seconds"]), "--tool-timeout-seconds", "30",
        "--max-steps", str(suite["max_steps"]), "--max-output-tokens", str(suite["max_output_tokens"]),
        "--max-requests", str(suite["max_requests"]), "--max-tokens", str(suite["max_tokens"]),
        "--max-agents", str(suite["max_agents"]), "--concurrency", str(suite["concurrency"]),
    ]
    if mode == "swarm":
        arguments.append("--swarm")
    contract = None
    if args.acceptance:
        from domain_contracts import contract_for
        contract = contract_for(task, input_hashes)
        contract_path = run_directory / "acceptance.json"
        save_json(contract_path, contract)
        shutil.copyfile(contract_path, destination / "acceptance.json")
        arguments += ["--contract", str(contract_path)]
    arguments.append(task["prompt"])
    safe_arguments = [value.replace(str(args.env_file), "<external.env>").replace(str(args.binary), "<mue>")
                      .replace(str(run_directory), "<run>") for value in arguments]
    config = {
        "id": name, "domain": task["domain"], "mode": mode, "prompt": task["prompt"],
        "instructions": instructions, "instructions_sha256": sha256(instruction_file),
        "input_sha256": input_hashes, "command": safe_arguments,
        "acceptance_contract": contract,
    }
    save_json(destination / "configuration.json", config)
    print(json.dumps({"starting": name, "utc": datetime.now(timezone.utc).isoformat()}), flush=True)
    resources, samples = measure_process(
        arguments, workspace, dict(os.environ, PYTHONUTF8="1"), run_directory / "stdout.json",
        run_directory / "stderr.txt", suite["timeout_seconds"] + 30, suite["sample_interval_ms"] / 1000,
    )
    with (destination / "resources.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(samples[0]))
        writer.writeheader()
        writer.writerows(samples)
    save_json(destination / "resources.json", resources)
    try:
        report = json.loads((run_directory / "stdout.json").read_text(encoding="utf-8-sig"))
    except ValueError:
        report = {"status": "invalid_output", "text": (run_directory / "stdout.json").read_text(encoding="utf-8", errors="replace")[-32000:]}
    report["run_file"] = "<local durable checkpoint in benchmarks/work>"
    save_json(destination / "result.json", report)
    shutil.copyfile(run_directory / "stderr.txt", destination / "stderr.txt")
    evidence = extract_evidence(run_directory / "run.sqlite", destination)
    immutable = {name: digest for name, digest in input_hashes.items() if not (task["id"] == "software" and name == "billing.py")}
    preserved = all((workspace / name).is_file() and sha256(workspace / name) == digest for name, digest in immutable.items())
    checks = verify_task(task, workspace, destination)
    mode_valid = (len(evidence["agents"]) == 1 if mode == "standalone"
                  else evidence.get("completed_children", 0) >= 2)
    artifacts = {}
    for path in sorted(workspace.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and not path.is_symlink():
            relative = str(path.relative_to(workspace)).replace("\\", "/")
            digest = sha256(path)
            if relative not in input_hashes or digest != input_hashes[relative]:
                if path.stat().st_size > 2 * 1024 * 1024:
                    raise ValueError(f"Artifact exceeds report size bound: {relative}")
                target = destination / "artifacts" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                artifacts[relative] = digest
    task_result = {
        "id": name, "domain": task["domain"], "mode": mode,
        "status": report.get("status"), "exit_code": resources["exit_code"],
        "mode_valid": mode_valid, "inputs_preserved": preserved,
        "checks_passed": checks["passed"], "checks_total": checks["total"], "checks_all_passed": checks["all_passed"],
        "model_requests": report.get("model_requests"), "charged_tokens": report.get("charged_tokens"),
        "evidence": evidence, "resources": resources, "artifact_sha256": artifacts,
    }
    save_json(destination / "task.json", task_result)
    print(json.dumps({
        "finished": name, "status": task_result["status"], "mode_valid": mode_valid,
        "checks": f"{checks['passed']}/{checks['total']}", "wall_seconds": round(resources["wall_seconds"], 2),
        "avg_cpu_percent_host": round(resources["workload"]["avg_cpu_percent_host"], 3),
        "ram_avg_mib": round(resources["workload"]["ram_avg_mib"], 2),
        "ram_min_mib": round(resources["workload"]["ram_min_mib"], 2),
        "ram_max_mib": round(resources["workload"]["ram_max_mib"], 2),
        "agents": len(evidence["agents"]), "model_requests": report.get("model_requests"),
    }), flush=True)
    return task_result


def summarize(output):
    meta = json.loads((output / "metadata.json").read_text(encoding="utf-8"))
    tasks = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((output / "tasks").glob("*/task.json"))]
    review_file = output / "reviews.json"
    reviews = json.loads(review_file.read_text(encoding="utf-8")) if review_file.exists() else {}
    for task in tasks:
        if task["id"] in reviews:
            task["review"] = reviews[task["id"]]
    save_json(output / "results.json", {"metadata": meta, "tasks": tasks})
    fields = [
        "task", "domain", "mode", "status", "mode_valid", "strict_completed", "agents", "completed_children",
        "model_requests", "charged_tokens", "wall_seconds",
        "harness_cpu_seconds", "harness_avg_cpu_percent_host", "harness_avg_cpu_percent_one_core",
        "harness_ram_avg_mib", "harness_ram_min_mib", "harness_ram_max_mib",
        "workload_cpu_seconds", "workload_avg_cpu_percent_host", "workload_avg_cpu_percent_one_core",
        "workload_peak_interval_cpu_percent_host", "workload_ram_avg_mib", "workload_ram_min_mib",
        "workload_ram_max_mib", "checks_passed", "checks_total", "score_out_of_10",
    ]
    with (output / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for task in tasks:
            resources = task["resources"]
            row = {
                "task": task["id"], "domain": task["domain"], "mode": task["mode"], "status": task["status"],
                "mode_valid": task["mode_valid"], "strict_completed": task["status"] == "completed" and task["mode_valid"],
                "completed_children": task["evidence"]["completed_children"],
                "agents": len(task["evidence"]["agents"]), "model_requests": task["model_requests"],
                "charged_tokens": task["charged_tokens"], "wall_seconds": resources["wall_seconds"],
                "checks_passed": task["checks_passed"], "checks_total": task["checks_total"],
                "score_out_of_10": task.get("review", {}).get("score"),
            }
            for scope in ("harness", "workload"):
                for field in fields:
                    prefix = scope + "_"
                    if field.startswith(prefix):
                        row[field] = resources[scope][field[len(prefix):]]
            writer.writerow(row)
    return tasks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "target/release/mue.exe")
    parser.add_argument("--binary-source-commit",
                        help="Source commit of a separately verified historical executable")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--context-window", type=int, default=32768)
    parser.add_argument("--domain", choices=["software", "analytics", "finance", "logistics", "research"])
    parser.add_argument("--mode", choices=["standalone", "swarm"])
    parser.add_argument("--summarize", action="store_true")
    parser.add_argument("--acceptance", action="store_true",
                        help="Enable native calculation/task checks and pin artifact/invariant contracts (0.3+)")
    args = parser.parse_args()
    args.output = args.output.resolve()
    if args.summarize:
        summarize(args.output)
        return 0
    if args.env_file is None:
        parser.error("--env-file is required for live evaluation")
    args.binary, args.env_file = args.binary.resolve(), args.env_file.resolve()
    if not 16384 <= args.context_window <= 1_000_000:
        parser.error("context cap must be in 16384..1000000")
    suite = json.loads((SUITE / "suite.json").read_text(encoding="utf-8"))
    if args.acceptance:
        suite["tools"] = [*suite["tools"], "calculate", "task_check"]
    meta = metadata(args.binary, args.env_file, args.context_window, suite)
    if args.binary_source_commit:
        meta["harness_source_commit"] = git_output(
            "rev-parse", "--verify", f"{args.binary_source_commit}^{{commit}}")
    meta["acceptance_contracts"] = args.acceptance
    args.output.mkdir(parents=True, exist_ok=True)
    metadata_path = args.output / "metadata.json"
    if metadata_path.exists():
        previous = json.loads(metadata_path.read_text(encoding="utf-8"))
        for key in ("suite_files_sha256", "binary_sha256", "harness_source_commit", "provider",
                    "effective_context_cap", "limits", "native_tools", "acceptance_contracts"):
            if key == "acceptance_contracts" and previous.get(key, False) == meta[key]:
                continue
            if previous[key] != meta[key]:
                parser.error(f"Existing benchmark configuration differs: {key}")
    else:
        save_json(metadata_path, meta)
    suffix = hashlib.sha256(str(args.output).encode("utf-8")).hexdigest()[:8]
    work_root = ROOT / "benchmarks/work" / f"{args.output.name}-{suffix}"
    selected = [task for task in suite["tasks"] if args.domain is None or task["id"] == args.domain]
    for task in selected:
        for mode in task["order"]:
            if args.mode is None or args.mode == mode:
                run_task(task, mode, suite, args, work_root)
                summarize(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
