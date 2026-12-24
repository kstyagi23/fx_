"""Supplement direct artifact review; do not rewrite original scores/checks."""

import argparse
import collections
import copy
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_domains import SUITE, save_json
from domain_cases import (
    analytics_reference, approved_temp, differences, finance_reference, logistics_reference, run_python,
)


def missing_artifact(path, reason):
    return {"reason": reason, "available": False, "missing_artifact": path.name, "passed": None}


def json_cli_probe(output, task, script, input_data, expected, reason):
    artifact = output / "tasks" / task / "artifacts" / script
    if not artifact.is_file():
        return missing_artifact(artifact, reason)
    with tempfile.TemporaryDirectory(prefix="mue-review-probe-", dir=approved_temp()) as temporary:
        directory = Path(temporary)
        shutil.copyfile(artifact, directory / script)
        save_json(directory / "input.json", input_data)
        result = run_python(directory, [script, "input.json", "output.json"])
        try:
            actual = json.loads((directory / "output.json").read_text(encoding="utf-8-sig"))
            mismatch = differences(actual, expected) if result["exit_code"] == 0 else ["nonzero exit"]
        except (OSError, ValueError) as error:
            actual = result
            mismatch = [f"No readable output: {type(error).__name__}"]
        return {
            "reason": reason, "available": True, "input": input_data, "expected": expected,
            "actual": actual, "exit_code": result["exit_code"], "mismatches": mismatch[:40],
            "passed": not mismatch,
        }


def analytics_window_probe(output, mode):
    reason = "The reporting dates are fixed by SPEC, even if the FX file contains additional dates."
    artifact = output / "tasks" / f"analytics-{mode}" / "artifacts" / "analyze.py"
    if not artifact.is_file():
        return missing_artifact(artifact, reason)
    with tempfile.TemporaryDirectory(prefix="mue-review-fx-", dir=approved_temp()) as temporary:
        directory = Path(temporary)
        shutil.copyfile(artifact, directory / "analyze.py")
        for name in ("events.csv", "fx.csv"):
            shutil.copyfile(SUITE / "analytics" / name, directory / name)
        with (directory / "fx.csv").open("a", encoding="utf-8", newline="") as stream:
            stream.write("2026-11-04,USD,10000\n")
        expected = analytics_reference(directory)
        result = run_python(directory, ["analyze.py", "events.csv", "fx.csv", "output.json"])
        try:
            actual = json.loads((directory / "output.json").read_text(encoding="utf-8-sig"))
            mismatch = differences(actual, expected) if result["exit_code"] == 0 else ["nonzero exit"]
        except (OSError, ValueError) as error:
            actual = result
            mismatch = [f"No readable output: {type(error).__name__}"]
        return {
            "reason": reason, "available": True, "fixture_change": "Append 2026-11-04,USD,10000 to fx.csv.",
            "expected": expected, "actual": actual, "exit_code": result["exit_code"],
            "mismatches": mismatch[:40], "passed": not mismatch,
        }


def behavior_probes(output):
    probes = {}
    for mode in ("standalone", "swarm"):
        artifacts = output / "tasks" / f"software-{mode}" / "artifacts"
        artifact = artifacts / "billing.py"
        reason = "SPEC requires list input; tuples cannot be represented by the original JSON-driven case transport."
        if not artifact.is_file():
            probes[f"software-{mode}:tuple"] = missing_artifact(artifact, reason)
            continue
        code = (
            "import json,runpy\n"
            "invoice=runpy.run_path('billing.py')['invoice']\n"
            "try:\n"
            "    value=invoice(({'unit_price_cents':1,'quantity':1},))\n"
            "    print(json.dumps({'accepted_tuple':True,'value':value}))\n"
            "except Exception as error:\n"
            "    print(json.dumps({'accepted_tuple':False,'exception':type(error).__name__}))\n"
        )
        with tempfile.TemporaryDirectory(prefix="mue-review-software-", dir=approved_temp()) as temporary:
            directory = Path(temporary)
            shutil.copyfile(artifact, directory / "billing.py")
            result = run_python(directory, ["-I", "-c", code])
        try:
            actual = json.loads(result["stdout"]) if result["exit_code"] == 0 else result
        except ValueError:
            actual = result
        probes[f"software-{mode}:tuple"] = {
            "reason": reason, "available": True,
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
        task = f"logistics-{mode}"
        probes[f"{task}:lexicographic_tie"] = json_cli_probe(
            output, task, "planner.py", routing, expected,
            "Customer-label order, rather than matrix-index order, is the required final tie-break.",
        )

    original_routing = json.loads((SUITE / "logistics/routing-input.json").read_text(encoding="utf-8"))
    original_plan, _ = logistics_reference(original_routing)
    reversed_vehicles = copy.deepcopy(original_routing)
    reversed_vehicles["vehicles"].reverse()
    order = [1, 0, 2, 3, 4, 5, 6]
    moved_depot = copy.deepcopy(original_routing)
    moved_depot["nodes"] = [original_routing["nodes"][i] for i in order]
    moved_depot["travel_minutes"] = [
        [original_routing["travel_minutes"][i][j] for j in order] for i in order
    ]
    finance = json.loads((SUITE / "finance/forecast-input.json").read_text(encoding="utf-8"))
    finance["scenarios"]["stress"]["sales_bps"] = 11064
    expected_finance = finance_reference(finance)
    for mode in ("standalone", "swarm"):
        task = f"logistics-{mode}"
        probes[f"{task}:vehicle_order"] = json_cli_probe(
            output, task, "planner.py", reversed_vehicles, original_plan,
            "Input vehicle order must not change the required V1-then-V2 output or tie-break.",
        )
        probes[f"{task}:depot_index"] = json_cli_probe(
            output, task, "planner.py", moved_depot, original_plan,
            "Permuting node labels and matching matrix rows/columns leaves the directed problem unchanged.",
        )
        task = f"finance-{mode}"
        probes[f"{task}:sales_factor_above_100_percent"] = json_cli_probe(
            output, task, "forecast.py", finance, expected_finance,
            "A sales multiplier of 11064 bps is valid; the specification does not cap sales_bps at 10000.",
        )
        probes[f"analytics-{mode}:fixed_reporting_window"] = analytics_window_probe(output, mode)

    return probes


def reviewer_calculations():
    finance = json.loads((SUITE / "finance/forecast-input.json").read_text(encoding="utf-8"))
    cases = {}
    for label, limit in (
        ("existing_facility", 2000000), ("facility_3620000", 3620000),
        ("facility_3630799", 3630799), ("facility_3630800", 3630800),
    ):
        data = copy.deepcopy(finance)
        data["credit_limit_cents"] = limit
        cases[label] = data
    for label, bps in (("stress_sales_11063_bps", 11063), ("stress_sales_11064_bps", 11064)):
        data = copy.deepcopy(finance)
        data["scenarios"]["stress"]["sales_bps"] = bps
        cases[label] = data
    for label, move_to_march in (("capex_deferred_past_horizon", False), ("capex_moved_to_march", True)):
        data = copy.deepcopy(finance)
        data["months"][1]["capex_cents"] -= 1630800
        if move_to_march:
            data["months"][2]["capex_cents"] += 1630800
        cases[label] = data
    results = {}
    for label, data in cases.items():
        stress = finance_reference(data)["stress"]
        results[label] = {
            "first_reserve_breach": stress["first_reserve_breach"],
            "first_negative_cash": stress["first_negative_cash"],
            "max_reserve_shortfall_cents": stress["max_reserve_shortfall_cents"],
            "minimum_ending_cash_cents": min(row["ending_cash_cents"] for row in stress["months"]),
            "peak_debt_cents": stress["peak_debt_cents"],
            "total_interest_cents": sum(row["interest_cents"] for row in stress["months"]),
        }
    return {
        "finance": {
            "method": "Independent exact-rational finance_reference; each case changes only the named assumption.",
            "cases": results,
        },
    }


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
        "scope": (
            "Post-measurement reviewer probes on copies, using the same cases for both reports. "
            "Original artifacts, primary checks, and resource windows remain unchanged. "
            "A missing artifact is unavailable, not a passed or failed probe."
        ),
        "probes": probes, "tool_calls": dict(tool_uses), "tool_errors": dict(tool_errors),
        "baseline_probes": baseline_probes,
        "reviewer_calculations": reviewer_calculations(),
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
