"""One-second psutil sampler for one root process and its live descendants."""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil

COLUMNS = [
    "timestamp_utc", "elapsed_seconds", "scope", "trial_id", "phase",
    "root_pid", "root_alive", "logical_cpus", "system_cpu_pct",
    "system_memory_used_bytes", "system_memory_available_bytes", "system_swap_used_bytes",
    "root_cpu_pct_normalized", "children_cpu_pct_normalized", "tree_cpu_pct_normalized",
    "root_cpu_seconds_cumulative", "children_cpu_seconds_observed",
    "tree_cpu_seconds_observed", "root_rss_bytes", "root_vms_bytes",
    "children_rss_bytes", "children_vms_bytes", "tree_rss_bytes", "tree_vms_bytes",
    "process_count", "thread_count", "handle_count", "system_disk_read_bytes_total",
    "system_disk_write_bytes_total", "system_network_sent_bytes_total",
    "system_network_recv_bytes_total", "gpu_global_utilization_pct",
    "gpu_global_memory_used_mib", "gpu_global_memory_total_mib", "gpu_global_power_w",
    "gpu_global_temperature_c",
]


def safe_number(value: str) -> float | None:
    try:
        return float(value.strip())
    except ValueError:
        return None


def gpu() -> dict:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu",
             "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=0.8,
            check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return {}
        values = result.stdout.splitlines()[0].split(",")
        if len(values) < 5:
            return {}
        return dict(zip(
            ("gpu_global_utilization_pct", "gpu_global_memory_used_mib",
             "gpu_global_memory_total_mib", "gpu_global_power_w", "gpu_global_temperature_c"),
            map(safe_number, values[:5]),
        ))
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return {}


def process_data(proc: psutil.Process) -> dict | None:
    try:
        with proc.oneshot():
            cpu = proc.cpu_times()
            memory = proc.memory_info()
            return {
                "key": (proc.pid, proc.create_time()),
                "cpu": cpu.user + cpu.system,
                "rss": memory.rss,
                "vms": memory.vms,
                "threads": proc.num_threads(),
                "handles": proc.num_handles() if hasattr(proc, "num_handles") else proc.num_fds(),
            }
    except (psutil.Error, OSError):
        return None


def sample(pid: int, root_start: float, previous: dict, phase_file: Path,
           started: float, scope: str, trial_id: str, include_gpu: bool) -> tuple[dict, dict]:
    logical = psutil.cpu_count(logical=True) or 1
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = psutil.disk_io_counters()
    net = psutil.net_io_counters()
    try:
        phase = json.loads(phase_file.read_text(encoding="utf-8")).get("phase", "unknown")
    except (OSError, ValueError, AttributeError):
        phase = "unknown"
    # Pair wall and monotonic clocks after potentially slow system counters.
    # Process data are gathered immediately after this timestamp.
    now = time.monotonic()
    timestamp = datetime.now(timezone.utc).isoformat()
    row = {
        "timestamp_utc": timestamp,
        "elapsed_seconds": now - started,
        "scope": scope,
        "trial_id": trial_id,
        "phase": phase,
        "root_pid": pid,
        "root_alive": False,
        "logical_cpus": logical,
        "system_cpu_pct": psutil.cpu_percent(interval=None),
        "system_memory_used_bytes": vm.used,
        "system_memory_available_bytes": vm.available,
        "system_swap_used_bytes": swap.used,
        "system_disk_read_bytes_total": disk.read_bytes if disk else None,
        "system_disk_write_bytes_total": disk.write_bytes if disk else None,
        "system_network_sent_bytes_total": net.bytes_sent if net else None,
        "system_network_recv_bytes_total": net.bytes_recv if net else None,
    }
    try:
        root = psutil.Process(pid)
        if root.create_time() != root_start:
            raise psutil.NoSuchProcess(pid)
        root_data = process_data(root)
        if root_data is None:
            raise psutil.NoSuchProcess(pid)
        children = [data for child in root.children(recursive=True)
                    if (data := process_data(child)) is not None]
        row["root_alive"] = True
        row["root_rss_bytes"] = root_data["rss"]
        row["root_vms_bytes"] = root_data["vms"]
        row["children_rss_bytes"] = sum(c["rss"] for c in children)
        row["children_vms_bytes"] = sum(c["vms"] for c in children)
        row["tree_rss_bytes"] = row["root_rss_bytes"] + row["children_rss_bytes"]
        row["tree_vms_bytes"] = row["root_vms_bytes"] + row["children_vms_bytes"]
        row["process_count"] = 1 + len(children)
        row["thread_count"] = root_data["threads"] + sum(c["threads"] for c in children)
        row["handle_count"] = root_data["handles"] + sum(c["handles"] for c in children)
        row["root_cpu_seconds_cumulative"] = root_data["cpu"]
        child_totals = previous.setdefault("child_totals", {})
        old_child_totals = child_totals.copy()
        for child in children:
            child_totals[child["key"]] = max(child_totals.get(child["key"], 0), child["cpu"])
        child_cpu = sum(child_totals.values())
        row["children_cpu_seconds_observed"] = child_cpu
        row["tree_cpu_seconds_observed"] = root_data["cpu"] + child_cpu
        if "monotonic" in previous and now > previous["monotonic"]:
            delta = now - previous["monotonic"]
            root_delta = max(0.0, root_data["cpu"] - previous["root_cpu"])
            child_delta = sum(max(0.0, val - old_child_totals.get(key, 0.0))
                              for key, val in child_totals.items())
            row["root_cpu_pct_normalized"] = 100 * root_delta / delta / logical
            row["children_cpu_pct_normalized"] = 100 * child_delta / delta / logical
            row["tree_cpu_pct_normalized"] = 100 * (root_delta + child_delta) / delta / logical
        previous["monotonic"] = now
        previous["root_cpu"] = root_data["cpu"]
    except psutil.Error:
        pass
    if include_gpu:
        row.update(gpu())
    return row, previous


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--phase-file", type=Path, required=True)
    parser.add_argument("--stop-file", type=Path, required=True)
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--scope", default="diagnostic")
    parser.add_argument("--gpu", action="store_true")
    args = parser.parse_args()
    root = psutil.Process(args.pid)
    root_start = root.create_time()
    started = time.monotonic()
    psutil.cpu_percent(interval=None)  # The first delta is a warm-up.
    previous = {}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    exists = args.output.exists() and args.output.stat().st_size > 0
    with args.output.open("a", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=COLUMNS, extrasaction="ignore")
        if not exists:
            writer.writeheader()
        next_sample = started
        while True:
            row, previous = sample(args.pid, root_start, previous, args.phase_file,
                                   started, args.scope, args.trial_id, args.gpu)
            writer.writerow(row)
            output.flush()
            if args.stop_file.exists() or not row["root_alive"]:
                break
            next_sample += 1.0
            time.sleep(max(0.0, next_sample - time.monotonic()))


if __name__ == "__main__":
    main()
