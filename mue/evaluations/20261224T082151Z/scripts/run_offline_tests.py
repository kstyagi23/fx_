"""Run only the deterministic evaluation-instrumentation checks and save output."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1]


def main() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(EVAL / "tests"), "-v"],
        cwd=EVAL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", check=False,
    )
    (EVAL / "tests" / "offline-test-results.txt").write_text(result.stdout, encoding="utf-8")
    print(result.stdout, end="")
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
