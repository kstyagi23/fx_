"""Supplement direct artifact review; do not rewrite original scores/checks."""

import argparse
import collections
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_domains import SUITE, save_json
from domain_cases import approved_temp, logistics_reference, run_python


def behavior_probes(output):
    probes = {}
    for mode in ("standalone", "swarm"):
        artifacts = output / "tasks" / f"software-{mode}" / "artifacts"
        code = (
            "import json,runpy\n"
            f"invoice=runpy.run_path({str(artifacts / 'billing.py')!r})['invoice']\n"
            "try:\n"
            "    value=invoice(({'unit_price_cents':1,'quantity':1},))\n"
            "    print(json.dumps({'accepted_tuple':True,'value':value}))\n"
            "except Exception as error:\n"
            "    print(json.dumps({'accepted_tuple':False,'exception':type(error).__name__}))\n"
        )
        result = run_python(artifacts, ["-I", "-c", code])
        actual = json.loads(result["stdout"]) if result["exit_code"] == 0 else result
        probes[f"software-{mode}:tuple"] = {
            "reason": "SPEC requires list input; tuples cannot be represented by the original JSON-driven case transport.",
            "expected": {"accepted_tuple": False, "exception": "ValueError"},
            "actual": actual,
            "passed": actual == {"accepted_tuple": False, "exception": "ValueError"},
        }

    routing = {
        "nodes": ["DEPOT", "B", "A"],
        "travel_minutes": [[0, 1, 1], [1, 0, 1], [1, 1, 0]],
        "vehicles": [{"id": name, "capacity": 2, "departure": 0, "deadline": 100} for name in ("V1", "V2")],
        "customers": [{"id": name, "demand": 1, "earliest": 0, "latest": 100, "service": 1} for name in ("A", "B")],
    }
    expected, _ = logistics_reference(routing)
    for mode in ("standalone", "swarm"):
        with tempfile.TemporaryDirectory(prefix="mue-review-tie-", dir=approved_temp()) as temporary:
            directory = Path(temporary)
            shutil.copyfile(output / "tasks" / f"logistics-{mode}" / "artifacts/planner.py", directory / "planner.py")
            save_json(directory / "input.json", routing)
            result = run_python(directory, ["planner.py", "input.json", "output.json"])
            actual = json.loads((directory / "output.json").read_text(encoding="utf-8")) if result["exit_code"] == 0 else result
            probes[f"logistics-{mode}:lexicographic_tie"] = {
                "reason": "Customer-label order, rather than matrix-index order, is the required final tie-break.",
                "input": routing, "expected": expected, "actual": actual, "passed": actual == expected,
            }

    return probes


def review(output, baseline=None):
    probes = behavior_probes(output)
    baseline_probes = behavior_probes(baseline) if baseline else None
    tool_errors = collections.Counter()
    tool_uses = collections.Counter()
    recoveries = []
    outcomes = []
    for directory in sorted((output / "tasks").iterdir()):
        if not (directory / "task.json").exists():
            continue
        task = json.loads((directory / "task.json").read_text(encoding="utf-8"))
        trace = json.loads((directory / "tool-trace.json").read_text(encoding="utf-8"))
        for item in trace:
            tool_uses[item["name"]] += 1
            if item["result"].get("is_error"):
                tool_errors[item["name"]] += 1
        usage = json.loads((directory / "model-usage.json").read_text(encoding="utf-8"))
        for effect in usage["effects"]:
            if effect.get("error"):
                recoveries.append({"task": task["id"], **effect})
        outcomes.append({
            "task": task["id"], "native_status": task["status"],
            "mode_valid": task["mode_valid"], "agents": len(task["evidence"]["agents"]),
            "completed_children": task["evidence"]["completed_children"],
        })
    save_json(output / "review-probes.json", {
        "scope": "Post-measurement reviewer probes; original artifacts, primary checks, and resource windows remain unchanged.",
        "probes": probes, "tool_calls": dict(tool_uses), "tool_errors": dict(tool_errors),
        "baseline_probes": baseline_probes,
        "model_error_effects": recoveries, "outcomes": outcomes,
    })
    print(json.dumps({
        "probes": {name: item["passed"] for name, item in probes.items()},
        "tool_errors": dict(tool_errors), "model_errors": recoveries,
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    review(args.output.resolve(), args.baseline.resolve() if args.baseline else None)
