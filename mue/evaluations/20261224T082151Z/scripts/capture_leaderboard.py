"""Save public leaderboard methodology and task-name manifests, never task files."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

EVAL = Path(__file__).resolve().parents[1]
COMMIT = "62314e1806886cf53a2277c5b976911b95e71eef"
BASE = f"https://huggingface.co/spaces/harness-hub/harness-leaderboard/raw/{COMMIT}/"
FILES = ("README.md", "CHANGELOG.md", "hlb/data/benchmarks.json", "pyproject.toml")


def main() -> None:
    outdir = EVAL / "benchmark_results" / "leaderboard-methodology"
    outdir.mkdir(parents=True, exist_ok=True)
    sources = []
    for path in FILES:
        request = Request(BASE + path, headers={"User-Agent": "mue-evaluation-preflight"})
        with urlopen(request, timeout=30) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise RuntimeError("public methodology file exceeds safety limit")
        local = outdir / Path(path).name
        if local.exists():
            raise RuntimeError("refusing to overwrite an earlier public source snapshot")
        local.write_bytes(raw)
        sources.append({
            "url": BASE + path,
            "local_file": local.name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        })
    manifest = json.loads((outdir / "benchmarks.json").read_text(encoding="utf-8"))
    specs = manifest["benchmarks"]
    planned = EVAL / "planned_trials.csv"
    with planned.open("x", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=["benchmark", "task_id", "attempt", "status", "reason"])
        writer.writeheader()
        for key in ("terminal-bench-2.1", "deep-swe"):
            for task in specs[key]["subsets"]["full"]:
                for attempt in range(1, 4):
                    writer.writerow({
                        "benchmark": key, "task_id": task, "attempt": attempt,
                        "status": "not_started",
                        "reason": "isolation_preflight_failed",
                    })
    metadata = {
        "captured_utc": datetime.now(timezone.utc).isoformat(),
        "leaderboard_space_commit": COMMIT,
        "leaderboard_version": "0.1.22",
        "sources": sources,
        "benchmarks": {
            key: {
                "version": specs[key]["version"], "repository": specs[key]["repo"],
                "commit": specs[key]["commit"], "path": specs[key]["path"],
                "upstream_tasks": specs[key]["n_upstream"],
                "leaderboard_full_tasks": len(specs[key]["subsets"]["full"]),
                "excluded": specs[key]["excluded"], "smoke_tasks": specs[key]["subsets"]["smoke"],
            } for key in ("terminal-bench-2.1", "deep-swe")
        },
        "planned_trials": sum(len(specs[k]["subsets"]["full"]) * 3
                              for k in ("terminal-bench-2.1", "deep-swe")),
        "task_definitions_or_hidden_tests_downloaded": False,
    }
    (outdir / "sources.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
