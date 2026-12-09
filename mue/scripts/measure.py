"""Bounded local-provider measurements for the exact native executable."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import threading
import time

import psutil
from mock_provider import provider
from verify import child_env

ROOT = Path(__file__).resolve().parents[1]


def measure(binary, mode, index):
    with tempfile.TemporaryDirectory(prefix="mue-measure-") as temporary:
        directory = Path(temporary)
        env_file = directory / "settings.env"
        env_file.write_text("MUE_API_KEY=fixture-key\nMUE_MODEL=fixture-model\nMUE_CONTEXT_WINDOW=32768\n")
        scenario_name = "swarm" if mode == "swarm" else "text"
        with provider(scenario_name) as (scenario, base):
            args = [str(binary), "run", "--env-file", str(env_file), "--base-url", base,
                    "--workspace", str(directory), "--tools", "none", "--json",
                    "--instructions", "Complete the deterministic fixture.", "--timeout-seconds", "15"]
            if mode == "swarm":
                args += ["--swarm", "--ephemeral"]
            elif mode == "dormant-64":
                args += ["--run-file", str(directory / "run.sqlite")]
                for number in range(64):
                    flow = directory / f"flow-{number}.json"
                    flow.write_text(json.dumps({
                        "version": 1, "id": f"timer-{number}",
                        "on": {"type": "after", "milliseconds": 2000},
                        "steps": [{"op": "return", "value": None}],
                    }))
                    args += ["--flow", str(flow)]
            else:
                args += ["--ephemeral"]
            args += ["Complete the bounded benchmark fixture."]
            samples = []
            finished = threading.Event()
            start = time.perf_counter()
            process = subprocess.Popen(args, cwd=directory, env=child_env(), stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8")
            observed = psutil.Process(process.pid)

            def sample():
                while not finished.is_set():
                    try:
                        cpu = observed.cpu_times()
                        memory = observed.memory_info()
                        samples.append({"ms": (time.perf_counter() - start) * 1000,
                                        "rss": memory.rss, "cpu_ms": (cpu.user + cpu.system) * 1000,
                                        "private": getattr(memory, "private", None)})
                    except psutil.NoSuchProcess:
                        break
                    finished.wait(0.02)

            sampler = threading.Thread(target=sample)
            sampler.start()
            try:
                stdout, stderr = process.communicate(timeout=25)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=5)
                raise
            finally:
                finished.set()
                sampler.join()
            report = json.loads(stdout) if stdout else {}
            expected = 11 if mode == "swarm" else 1
            valid = process.returncode == 0 and report.get("status") == "completed" and len(scenario.requests) == expected and not scenario.errors
            idle = [sample for sample in samples if 300 <= sample["ms"] <= 1800]
            return {
                "mode": mode, "trial": index, "valid": valid,
                "wall_ms": (time.perf_counter() - start) * 1000,
                "peak_rss": max((s["rss"] for s in samples), default=None),
                "cpu_ms": max((s["cpu_ms"] for s in samples), default=None),
                "idle_cpu_ms": idle[-1]["cpu_ms"] - idle[0]["cpu_ms"] if len(idle) > 1 else None,
                "model_requests": len(scenario.requests), "reported_requests": report.get("model_requests"),
                "samples": samples, "error": stderr if not valid else None,
            }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=ROOT / "target/release" / ("mue.exe" if os.name == "nt" else "mue"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 10:
        parser.error("repetitions must be in 1..10")
    if args.output.exists():
        parser.error("choose a fresh output path")
    binary = args.binary.resolve()
    startup = []
    for _ in range(7):
        start = time.perf_counter()
        subprocess.run([str(binary), "--version"], check=True, capture_output=True, timeout=10)
        startup.append((time.perf_counter() - start) * 1000)
    trials = []
    for index in range(args.repetitions):
        for mode in ("solo", "swarm", "dormant-64"):
            trial = measure(binary, mode, index + 1)
            trials.append(trial)
            print(json.dumps({k: v for k, v in trial.items() if k != "samples"}))
    result = {
        "binary": binary.name, "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "binary_bytes": binary.stat().st_size, "platform": platform.platform(),
        "machine": platform.machine(), "logical_cpus": psutil.cpu_count(),
        "startup_ms": startup, "median_startup_ms": statistics.median(startup),
        "sample_interval_ms": 20,
        "scope": "Local scripted providers; process RSS/CPU; no model weights. Very short CPU intervals may be below OS counter resolution.",
        "trials": trials,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if all(t["valid"] for t in trials) else 1


if __name__ == "__main__":
    raise SystemExit(main())
