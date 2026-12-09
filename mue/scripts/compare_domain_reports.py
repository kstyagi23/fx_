"""Compare preserved paired evaluations without re-running scored work."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics

from benchmark_domains import ROOT, save_json


def totals(tasks):
    wall = sum(task["resources"]["wall_seconds"] for task in tasks)
    cpu = sum(task["resources"]["workload"]["cpu_seconds"] for task in tasks)
    usage = {field: sum(task["evidence"]["provider_reported_usage"].get(field) or 0 for task in tasks)
             for field in ("input_tokens", "output_tokens", "cache_read_tokens")}
    return {
        "attempts": len(tasks),
        "native_completed": sum(task["status"] == "completed" for task in tasks),
        "mode_compliant_completed": sum(task["status"] == "completed" and task["mode_valid"] for task in tasks),
        "primary_checks_all_passed": sum(task["checks_all_passed"] for task in tasks),
        "mean_review_score": statistics.mean(task["review"]["score"] for task in tasks),
        "model_requests": sum(task["model_requests"] for task in tasks),
        "wall_seconds": wall, "cpu_seconds": cpu,
        "avg_cpu_percent_host": cpu / wall * 100 / tasks[0]["resources"]["logical_cpus"],
        "ram_avg_mib": sum(task["resources"]["workload"]["ram_avg_mib"] * task["resources"]["wall_seconds"]
                           for task in tasks) / wall,
        "ram_sampled_peak_mib": max(task["resources"]["workload"]["ram_max_mib"] for task in tasks),
        "provider_usage": usage,
        "reported_cache_share_percent": usage["cache_read_tokens"] / usage["input_tokens"] * 100,
        "reported_uncached_input_tokens": usage["input_tokens"] - usage["cache_read_tokens"],
    }


def instruction_prefixes(output):
    suffix = hashlib.sha256(str(output).encode("utf-8")).hexdigest()[:8]
    workspace = ROOT / "benchmarks/work" / f"{output.name}-{suffix}"
    evidence = {}
    for path in sorted(workspace.glob("*/run.sqlite")):
        with closing(sqlite3.connect(path)) as db:
            effects = [json.loads(row[0]) for row in db.execute("SELECT record FROM effects")]
        instructions = [
            item["request"]["request"]["instructions"] for item in effects
            if item["owner"] == "root" and item["request"].get("type") == "model"
            and item["request"]["request"].get("purpose") == "turn"
        ]
        hashes = [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in instructions]
        evidence[path.parent.name] = {"root_turn_request_records": len(hashes), "distinct_instruction_hashes": len(set(hashes))}
    return evidence


def compare(baseline, current):
    before = json.loads((baseline / "results.json").read_text(encoding="utf-8"))
    after = json.loads((current / "results.json").read_text(encoding="utf-8"))
    old = {task["id"]: task for task in before["tasks"]}
    new = {task["id"]: task for task in after["tasks"]}
    assert set(old) == set(new) and len(new) == 10
    rows = []
    for name in sorted(new):
        a = json.loads((baseline / "tasks" / name / "configuration.json").read_text(encoding="utf-8"))
        b = json.loads((current / "tasks" / name / "configuration.json").read_text(encoding="utf-8"))
        assert a["prompt"] == b["prompt"]
        assert a["input_sha256"] == b["input_sha256"]
        rows.append({
            "task": name, "identical_prompt_and_inputs": True,
            "before_status": old[name]["status"], "after_status": new[name]["status"],
            "before_mode_valid": old[name]["mode_valid"], "after_mode_valid": new[name]["mode_valid"],
            "before_score": old[name]["review"]["score"], "after_score": new[name]["review"]["score"],
            "before_requests": old[name]["model_requests"], "after_requests": new[name]["model_requests"],
        })
    summary = {
        "comparison": "One attempt per domain/mode, same inputs and prompts, updated harness/workflow; not a repeated statistical experiment.",
        "configuration_changes": [
            "mue 0.2.0 to 0.3.0",
            "native calculate/task_check added",
            "artifact/invariant contracts enabled",
            "soft step extensions, persistent retries, closing reserves and per-child allowances enabled",
        ],
        "all": {"before": totals(before["tasks"]), "after": totals(after["tasks"])},
        "by_requested_mode": {
            mode: {
                "before": totals([task for task in before["tasks"] if task["mode"] == mode]),
                "after": totals([task for task in after["tasks"] if task["mode"] == mode]),
            } for mode in ("standalone", "swarm")
        },
        "tasks": rows,
        "instruction_prefix_evidence": {
            "before": instruction_prefixes(baseline), "after": instruction_prefixes(current),
            "interpretation": "Changing system/instruction prefixes is cache-hostile. Provider cache measurements are observational; this alone does not isolate all latency causes.",
        },
    }
    save_json(current / "comparison.json", summary)
    print(json.dumps(summary["all"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("current", type=Path)
    args = parser.parse_args()
    compare(args.baseline.resolve(), args.current.resolve())
