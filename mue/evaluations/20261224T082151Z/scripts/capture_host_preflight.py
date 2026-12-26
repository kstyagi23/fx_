"""Record container-runtime availability and the read-only WSL status check."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1]


def main() -> None:
    paths = {name: shutil.which(name) for name in ("docker", "podman", "wsl")}
    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "executables": paths,
        "wsl_status_exit_code": None,
        "wsl_status_text": None,
    }
    if paths["wsl"]:
        try:
            call = subprocess.run(
                [paths["wsl"], "--status"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=20, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            raw = call.stdout[:8192]
            text = (raw.decode("utf-16-le", errors="replace") if raw.count(b"\x00") > len(raw) // 8
                    else raw.decode("utf-8", errors="replace"))
            result["wsl_status_exit_code"] = call.returncode
            result["wsl_status_text"] = text.strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            result["wsl_status_error_kind"] = type(exc).__name__
    out = EVAL / "benchmark_results" / "host-container-preflight.json"
    if out.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        out = out.with_name(f"host-container-preflight-{stamp}.json")
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
