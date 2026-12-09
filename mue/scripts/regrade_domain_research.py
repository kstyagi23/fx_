"""Correct source-classification grading without rerunning a live task."""

import argparse
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_domains import SUITE, save_json, sha256
from domain_cases import approved_temp, verify_task


def regrade(output):
    amendment = output / "grading-amendment.json"
    if amendment.exists():
        raise ValueError("The grading amendment already exists; preserve its original checks.")
    suite = json.loads((SUITE / "suite.json").read_text(encoding="utf-8"))
    task = next(item for item in suite["tasks"] if item["id"] == "research")
    records = []
    for mode in ("standalone", "swarm"):
        directory = output / "tasks" / f"research-{mode}"
        summary = json.loads((directory / "task.json").read_text(encoding="utf-8"))
        for name, expected in summary["artifact_sha256"].items():
            assert sha256(directory / "artifacts" / name) == expected, "scored output changed"
        before = json.loads((directory / "checks.json").read_text(encoding="utf-8"))
        initial = directory / "checks.initial.json"
        if initial.exists():
            raise ValueError("Initial checks already archived")
        shutil.copyfile(directory / "checks.json", initial)
        with tempfile.TemporaryDirectory(prefix="mue-research-regrade-", dir=approved_temp()) as temporary:
            workspace = Path(temporary) / "workspace"
            shutil.copytree(SUITE / "research", workspace)
            shutil.copytree(directory / "artifacts", workspace, dirs_exist_ok=True)
            after = verify_task(task, workspace, directory)
        records.append({"task": summary["id"], "initial_passed": before["passed"],
                        "corrected_passed": after["passed"], "total": after["total"]})
        summary.update(checks_passed=after["passed"], checks_total=after["total"], checks_all_passed=after["all_passed"])
        save_json(directory / "task.json", summary)
    save_json(amendment, {
        "reason": "The initial checker imposed an unstated order on source-ID arrays and required the secondary newsletter S5 in a cohort-duplication field. The spec requires recognizing S6's overlap and auditing S5 in the prose; either explicit secondary-source classification is acceptable.",
        "correction": "Primary-study IDs are order-insensitive. Duplicate/follow-up IDs must include S6, may include secondary newsletter S5, cannot contain a primary cohort, and cannot repeat IDs.",
        "scope": "Only offline research grading changed. No live reruns; no prompts, limits, artifacts, CPU/RAM measurements, or native run statuses changed.",
        "original_checks": "tasks/research-*/checks.initial.json",
        "evaluator_sha256": sha256(Path(__file__).with_name("domain_cases.py")),
        "tasks": records,
    })
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    regrade(parser.parse_args().output.resolve())
