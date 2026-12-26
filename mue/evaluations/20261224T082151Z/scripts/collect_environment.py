"""Write an allowlisted, credential-free record of the evaluation environment."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

import psutil

from preflight_config import read_selected_env, summarize

EVAL = Path(__file__).resolve().parents[1]
MUE = Path(__file__).resolve().parents[3]
ROOT = MUE.parent
TEMP = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"
EXE = TEMP / f"mue-build-{EVAL.name}" / "release" / "mue.exe"
HARBOR = TEMP / f"mue-harbor-{EVAL.name}" / "Scripts" / "harbor.exe"


def run(command: list[str], cwd: Path = ROOT) -> str | None:
    try:
        result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", timeout=20, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def package(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def cim(query: str):
    raw = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query])
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def main() -> None:
    if (EVAL / "environment.json").exists():
        raise SystemExit("environment snapshot exists; start a new evaluation directory")
    manifest = json.loads((EVAL / "benchmark_results" / "leaderboard-methodology" /
                           "sources.json").read_text(encoding="utf-8"))
    nvidia_raw = run([
        "nvidia-smi", "--query-gpu=name,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ])
    nvidia = []
    if nvidia_raw:
        for line in nvidia_raw.splitlines():
            pieces = [x.strip() for x in line.split(",")]
            if len(pieces) == 3 and pieces[1].isdigit():
                nvidia.append({"name": pieces[0], "vram_mib": int(pieces[1]), "driver": pieces[2]})
    other_gpus = cim(
        "Get-CimInstance Win32_VideoController | "
        "Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress"
    )
    cpu = cim(
        "Get-CimInstance Win32_Processor | "
        "Select-Object Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress"
    )
    os_details = cim(
        "Get-CimInstance Win32_OperatingSystem | "
        "Select-Object Caption,Version,BuildNumber,OSArchitecture | ConvertTo-Json -Compress"
    )
    source_status = run([
        "git", "status", "--porcelain", "--",
        "mue/crates", "mue/Cargo.toml", "mue/Cargo.lock",
    ])
    binary_version = run([str(EXE), "--version"]) if EXE.is_file() else None
    result = {
        "captured_utc": datetime.now(timezone.utc).isoformat(),
        "evaluation_directory": str(EVAL),
        "host": {
            "os": platform.platform(),
            "kernel_version": platform.version(),
            "os_details": os_details,
            "cpu": cpu,
            "physical_cpu_cores": psutil.cpu_count(logical=False),
            "logical_cpu_threads": psutil.cpu_count(logical=True),
            "total_ram_bytes": psutil.virtual_memory().total,
            "nvidia_gpus": nvidia,
            "video_controllers": other_gpus,
            "video_controller_vram_note": (
                "Windows AdapterRAM can truncate discrete VRAM and can describe shared-memory "
                "apertures; prefer nvidia-smi for the NVIDIA GPU."
            ),
        },
        "software": {
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "psutil": package("psutil"),
            "aiohttp": package("aiohttp"),
            "matplotlib": package("matplotlib"),
            "plotly": package("plotly"),
            "harbor": run([str(HARBOR), "--version"]) if HARBOR.is_file() else None,
            "rustc": run(["rustc", "--version"]),
            "cargo": run(["cargo", "--version"]),
            "repository_commit": run(["git", "rev-parse", "HEAD"]),
            "mue_source_last_commit": run([
                "git", "log", "-1", "--format=%H", "--",
                "mue/crates", "mue/Cargo.toml", "mue/Cargo.lock",
            ]),
            "tracked_mue_source_dirty": (bool(source_status) if source_status is not None else None),
            "measured_executable": str(EXE) if EXE.is_file() else None,
            "measured_executable_sha256": hashlib.sha256(EXE.read_bytes()).hexdigest() if EXE.is_file() else None,
            "measured_executable_version": binary_version,
            "build_command": "cargo build --workspace --release --locked --target-dir <isolated-build-dir>",
        },
        "model_file_configuration_sanitized": summarize(read_selected_env()),
        "benchmark_snapshots": manifest["benchmarks"],
        "leaderboard_space_commit": manifest["leaderboard_space_commit"],
        "leaderboard_version": manifest["leaderboard_version"],
        "diagnostic_concurrency": 1,
        "benchmark_concurrency": None,
        "benchmark_attempts_started": 0,
        "credential_values_recorded": False,
    }
    (EVAL / "environment.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
