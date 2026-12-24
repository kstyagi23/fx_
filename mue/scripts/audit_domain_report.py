"""Audit saved benchmark evidence without rerunning or altering scored tasks."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def artifact_path(directory, original, overrides):
    relative = Path(overrides.get(original, original))
    assert not relative.is_absolute() and ".." not in relative.parts, "invalid archived artifact path"
    return directory / "artifacts" / relative


def measured_binary(metadata, binary=None):
    root = Path(__file__).resolve().parents[1]
    candidate = binary or root / "target/release" / metadata["binary"]
    if candidate.is_file() and digest(candidate) == metadata["binary_sha256"]:
        return str(candidate)
    if binary is not None:
        raise AssertionError("selected binary does not match the measured hash")
    for archive in sorted((root / "artifacts").rglob("*.zip")):
        with zipfile.ZipFile(archive) as package:
            try:
                entry = package.getinfo(metadata["binary"])
            except KeyError:
                continue
            if entry.file_size != metadata["binary_bytes"] or entry.file_size > 64 * 1024 * 1024:
                continue
            if hashlib.sha256(package.read(entry)).hexdigest() == metadata["binary_sha256"]:
                return str(archive) + "::" + metadata["binary"]
    raise AssertionError("measured binary unavailable; supply --binary with the original executable")


def audit(output, binary=None):
    report = load(output / "results.json")
    tasks = report["tasks"]
    expected = {f"{domain}-{mode}" for domain in ("software", "analytics", "finance", "logistics", "research")
                for mode in ("standalone", "swarm")}
    assert len(tasks) == 10 and {task["id"] for task in tasks} == expected, "need exactly ten unique scored tasks"
    root = Path(__file__).resolve().parents[1]
    for name, value in report["metadata"]["suite_files_sha256"].items():
        assert digest(root / "benchmarks/domains-v1" / name) == value, f"suite changed: {name}"
    binary_evidence = measured_binary(report["metadata"], binary)
    configurations = {}
    sample_total = 0
    for task in tasks:
        directory = output / "tasks" / task["id"]
        config = load(directory / "configuration.json")
        configurations[task["id"]] = config
        instruction_file = directory / "instructions.txt"
        assert digest(instruction_file) == config["instructions_sha256"]
        assert instruction_file.read_bytes().decode("utf-8").replace("\r\n", "\n") == config["instructions"]
        mapping_path = directory / "artifact-paths.json"
        overrides = load(mapping_path)["original_to_archived"] if mapping_path.is_file() else {}
        assert set(overrides).issubset(task["artifact_sha256"]), "mapping names an unknown artifact"
        archived_names = [overrides.get(name, name) for name in task["artifact_sha256"]]
        assert len(set(archived_names)) == len(archived_names), "artifact storage paths must be unique"
        for name, value in task["artifact_sha256"].items():
            assert digest(artifact_path(directory, name, overrides)) == value, f"artifact changed: {task['id']}/{name}"
        assert task["inputs_preserved"], f"original inputs changed: {task['id']}"
        checks = load(directory / "checks.json")
        assert task["checks_total"] == len(checks["checks"])
        assert task["checks_passed"] == sum(check["passed"] for check in checks["checks"])
        assert task["checks_all_passed"] == all(check["passed"] for check in checks["checks"])
        evidence = task["evidence"]
        agents = load(directory / "agents.json")
        assert len(evidence["agents"]) == len(agents)
        assert all(1 <= agent["level"] <= 4 for agent in agents)
        children = sum(agent["parent"] is not None and agent["status"] == "completed" for agent in agents)
        assert children == evidence["completed_children"]
        valid_mode = len(agents) == 1 if task["mode"] == "standalone" else children >= 2
        assert task["mode_valid"] == valid_mode
        assert task["status"] == load(directory / "result.json")["status"]
        resources = task["resources"]
        assert resources == load(directory / "resources.json")
        assert not resources["observer_timeout"]
        assert resources["active_processes_at_root_exit"] == 0
        with (directory / "resources.csv").open(newline="", encoding="utf-8") as stream:
            samples = [{key: float(value) for key, value in row.items()} for row in csv.DictReader(stream)]
        assert len(samples) == resources["sample_count"]
        sample_total += len(samples)
        wall = resources["wall_seconds"]
        times = [sample["seconds"] for sample in samples]
        assert 0 <= times[0] <= times[-1] <= wall
        assert all(right > left for left, right in zip(times, times[1:]))
        for scope in ("harness", "workload"):
            values = resources[scope]
            ram = [sample[f"{scope}_rss_bytes"] / 1048576 for sample in samples]
            assert min(ram) > 0
            assert math.isclose(min(ram), values["ram_min_mib"], abs_tol=1e-10)
            assert math.isclose(max(ram), values["ram_max_mib"], abs_tol=1e-10)
            # Independently reconstruct the area using boundary-extended pairs.
            points = [(0.0, ram[0]), *zip(times, ram), (wall, ram[-1])]
            area = sum((right[0] - left[0]) * (right[1] + left[1]) / 2
                       for left, right in zip(points, points[1:]))
            assert math.isclose(area / wall, values["ram_avg_mib"], rel_tol=1e-10)
            cpu = [sample[f"{scope}_cpu_seconds"] for sample in samples]
            assert all(right >= left for left, right in zip(cpu, cpu[1:])), "CPU counter went backwards"
            assert values["cpu_seconds"] >= cpu[-1]
            assert math.isclose(values["cpu_seconds"] / wall * 100, values["avg_cpu_percent_one_core"], rel_tol=1e-10)
            assert math.isclose(values["avg_cpu_percent_one_core"] / resources["logical_cpus"],
                                values["avg_cpu_percent_host"], rel_tol=1e-10)
        assert resources["workload"]["cpu_seconds"] >= resources["harness"]["cpu_seconds"]
        review = task["review"]
        maximum = {"correctness": 4, "completeness": 2, "evidence_and_verification": 2, "clarity_and_judgment": 2}
        assert set(review["dimensions"]) == set(maximum)
        assert all(0 <= value <= maximum[name] for name, value in review["dimensions"].items())
        assert sum(review["dimensions"].values()) == review["score"]
        assert review["strengths"] and review["evidence"]
        assert all((output / path).is_file() for path in review["evidence"])
    for domain in ("software", "analytics", "finance", "logistics", "research"):
        left, right = (configurations[f"{domain}-{mode}"] for mode in ("standalone", "swarm"))
        assert left["input_sha256"] == right["input_sha256"], f"unpaired inputs: {domain}"
        assert left["prompt"] == right["prompt"], f"unpaired task prompts: {domain}"
    summary = {
        "audit_passed": True, "tasks": len(tasks), "raw_samples_reconciled": sample_total,
        "binary_evidence": binary_evidence,
        "checks": [
            "exactly five paired domains / ten tasks", "frozen suite and binary hashes",
            "paired input and task-prompt identities", "all archived artifact hashes, including portable path mappings",
            "preserved input fixtures", "outcome/check/agent evidence consistency",
            "four-level bound and real swarm completion flags", "no observer timeout or orphan tool process",
            "monotonic raw CPU counters and final-accounting bounds",
            "independently recomputed time-weighted RAM and sampled extrema",
            "CPU average definitions and host normalization", "review arithmetic and evidence paths",
        ],
    }
    (output / "audit.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    audit(args.output.resolve(), args.binary.resolve() if args.binary else None)
