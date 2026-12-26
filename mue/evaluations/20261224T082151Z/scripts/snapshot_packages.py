"""Snapshot installed Harbor dependency versions without URLs or credentials."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1]
TEMP = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"
PYTHON = TEMP / f"mue-harbor-{EVAL.name}" / "Scripts" / "python.exe"
LOCK = EVAL / "benchmark_results" / "harbor-requirements-lock.txt"

PROGRAM = r"""
from importlib.metadata import distributions
import re
rows = set()
for dist in distributions():
    name = dist.metadata.get("Name", "")
    version = dist.version
    if re.fullmatch(r"[A-Za-z0-9_.-]+", name) and re.fullmatch(r"[A-Za-z0-9_.+!-]+", version):
        rows.add(f"{name}=={version}")
print("\n".join(sorted(rows, key=str.casefold)))
"""


def main() -> None:
    if LOCK.exists():
        raise SystemExit("package snapshot exists; start a new evaluation directory")
    result = subprocess.run([str(PYTHON), "-c", PROGRAM], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            encoding="utf-8", timeout=30, check=True)
    lines = result.stdout.splitlines()
    if not lines or not all(re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+!-]+", line)
                            for line in lines):
        raise SystemExit("invalid package snapshot")
    LOCK.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Recorded {len(lines)} Harbor environment package versions (no source URLs).")


if __name__ == "__main__":
    main()
