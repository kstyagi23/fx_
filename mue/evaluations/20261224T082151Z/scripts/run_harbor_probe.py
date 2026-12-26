"""Attempt a model-free, synthetic Harbor/Docker launch; never score it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from preflight_config import NAMES, read_selected_env

EVAL = Path(__file__).resolve().parents[1]
TEMP = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"
VENV = TEMP / f"mue-harbor-{EVAL.name}"
WORK = VENV / "probe-workdir"


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    backend = sys.argv[1] if len(sys.argv) > 1 else "docker"
    if backend not in {"docker", "hf-sandbox"}:
        raise SystemExit("backend must be docker or hf-sandbox")
    outdir = EVAL / "benchmark_results" / (
        "harbor-infrastructure-probe" if backend == "docker" else "harbor-hf-sandbox-probe"
    )
    if (outdir / "probe.json").exists() or (outdir / "container-probe").exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        outdir = outdir / f"rerun-{stamp}"
    outdir.mkdir(parents=True, exist_ok=True)
    executable = VENV / "Scripts" / "harbor.exe"
    command = [
        str(executable), "run", "--path", str(EVAL / "fixtures" / "harbor-container-probe"),
        "--agent", "nop", "--env", backend, "--n-concurrent", "1", "--n-attempts", "1",
        "--jobs-dir", str(outdir), "--job-name", "container-probe", "--quiet", "--yes",
    ]
    # This infrastructure check does not need any model or cloud credential.
    env = {k: v for k, v in os.environ.items()
           if k not in NAMES and not any(s in k.upper() for s in
                ("TOKEN", "API_KEY", "PASSWORD", "SECRET", "CREDENTIAL"))}
    started = datetime.now(timezone.utc)
    result = {
        "kind": "synthetic_model_free_infrastructure_probe",
        "started_utc": started.isoformat(),
        "benchmark_trial": False,
        "harbor_version": "0.24.0",
        "backend": backend,
        "n_concurrent": 1,
        "exit_code": None,
    }
    try:
        proc = subprocess.run(command, cwd=WORK, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=180, check=False)
        text = proc.stdout.decode("utf-8", errors="replace")
        result["exit_code"] = proc.returncode
    except subprocess.TimeoutExpired as exc:
        text = (exc.output or b"").decode("utf-8", errors="replace")
        result["error_kind"] = "probe_timeout"
    # Defense in depth: never write credential values even if a library echoed one.
    secret_values = [v for k, v in read_selected_env().items()
                     if any(s in k.upper() for s in ("KEY", "TOKEN", "PASSWORD", "SECRET")) and v]
    secret_values.extend(v for k, v in os.environ.items()
                         if any(s in k.upper() for s in ("TOKEN", "API_KEY", "PASSWORD", "SECRET"))
                         and len(v) >= 8)
    try:
        from huggingface_hub import get_token
        token = get_token()
        if token:
            secret_values.append(token)
    except ImportError:
        pass
    for secret in sorted(secret_values, key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    (outdir / "probe-console.txt").write_text(text, encoding="utf-8")
    result["ended_utc"] = datetime.now(timezone.utc).isoformat()
    result["container_launched"] = False if result["exit_code"] else None
    # A zero CLI exit alone is insufficient; inspect the actual trial record.
    trial_records = list((outdir / "container-probe").glob("*/result.json"))
    if len(trial_records) == 1:
        trial = json.loads(trial_records[0].read_text(encoding="utf-8"))
        exception = trial.get("exception_info") or {}
        result["harbor_exception_type"] = exception.get("exception_type")
        result["harbor_verifier_present"] = trial.get("verifier_result") is not None
        if trial.get("agent_setup") is not None:
            result["container_launched"] = True
        elif exception:
            result["container_launched"] = False
    result["cli_zero_is_not_proof_of_trial_success"] = True
    (outdir / "probe.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
