"""Reconcile blocked-preflight evidence without printing credential values."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from preflight_config import read_selected_env

EVAL = Path(__file__).resolve().parents[1]
TEMP = Path(os.environ["LOCALAPPDATA"]) / "Temp" / "opencode"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def secret_values() -> tuple[set[bytes], dict]:
    values = set()
    configuration = read_selected_env()
    for source in (configuration, os.environ):
        for key, value in source.items():
            if (any(word in key.upper() for word in ("TOKEN", "API_KEY", "PASSWORD", "SECRET", "CREDENTIAL"))
                    and len(value) >= 8):
                values.add(value.encode("utf-8"))
    hub_checked = False
    try:
        from huggingface_hub import get_token
        token = get_token()
        hub_checked = True
        if token and len(token) >= 8:
            values.add(token.encode("utf-8"))
    except (ImportError, OSError):
        site = TEMP / f"mue-harbor-{EVAL.name}" / "Lib" / "site-packages"
        if site.is_dir():
            sys.path.insert(0, str(site))
            try:
                from huggingface_hub import get_token
                token = get_token()
                hub_checked = True
                if token and len(token) >= 8:
                    values.add(token.encode("utf-8"))
            except (ImportError, OSError):
                pass
    return values, {
        "configured_credential_names_checked": True,
        "inherited_secret_named_variables_checked": True,
        "cached_huggingface_token_checked": hub_checked,
        "exact_matches_only": True,
    }


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.external = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            source = dict(attrs).get("src")
            if source:
                self.external.append(source)


def main() -> None:
    summary = load(EVAL / "summary.json")
    env = load(EVAL / "environment.json")
    specs = load(EVAL / "benchmark_results" / "leaderboard-methodology" / "benchmarks.json")["benchmarks"]
    planned = rows(EVAL / "planned_trials.csv")
    trials = rows(EVAL / "trials.csv")
    calls = [json.loads(line) for line in (EVAL / "model_calls.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip()]
    metrics = rows(EVAL / "resource_metrics.csv")
    model_diag = load(EVAL / "task_logs" / "diagnostic-model-tool-01" / "diagnostic.json")
    resource_diag = load(EVAL / "task_logs" / "diagnostic-resource-tree-01" / "diagnostic.json")
    check: dict[str, dict] = {}

    def add(name: str, passed: bool, detail: str) -> None:
        check[name] = {"passed": bool(passed), "detail": detail}

    expected = {
        (benchmark, task, str(attempt))
        for benchmark in ("terminal-bench-2.1", "deep-swe")
        for task in specs[benchmark]["subsets"]["full"]
        for attempt in range(1, 4)
    }
    actual = [(r["benchmark"], r["task_id"], r["attempt"]) for r in planned]
    add("planned_slots_match_pinned_manifest",
        len(actual) == len(expected) == len(set(actual)) and set(actual) == expected
        and all(r["status"] == "not_started" for r in planned),
        f"{len(actual)} unique planned slots; no slot is labeled as a completed trial.")
    add("no_fabricated_benchmark_rows",
        not trials and summary["overall"]["started_attempts"] == 0
        and summary["overall"]["scored_attempts"] == 0
        and summary["overall"]["macro_average_resolve_rate"] is None,
        f"{len(trials)} benchmark trial rows; scores are unavailable.")
    by_benchmark = Counter(r["benchmark"] for r in planned)
    add("summary_reconciles_with_plan",
        all(summary["benchmarks"][key]["planned_attempts"] == by_benchmark[key]
            and summary["benchmarks"][key]["resolve_rate"] is None
            and summary["benchmarks"][key]["confidence_interval_95_pct"] is None
            for key in ("terminal-bench-2.1", "deep-swe"))
        and summary["overall"]["planned_attempts"] == len(planned),
        "Planned counts match the manifest; no unsupported score or interval is published.")
    add("probes_separate_from_benchmark",
        summary["infrastructure_probes"]["synthetic_probe_failures"] == 2
        and not summary["infrastructure_probes"]["docker"]["benchmark_trial"]
        and not summary["infrastructure_probes"]["hf_sandbox"]["benchmark_trial"]
        and summary["infrastructure_probes"]["docker"]["container_launched"] is False
        and summary["infrastructure_probes"]["hf_sandbox"]["container_launched"] is False,
        "Two failed synthetic isolation probes are not counted as benchmark failures.")

    diagnostic_calls = [c for c in calls if c.get("task_id") == "diagnostic-model-tool-01"]
    forbidden_keys = {"authorization", "api_key", "headers", "request_body", "response_body",
                      "messages", "prompt", "content"}
    add("all_observed_model_calls_accounted_for",
        len(diagnostic_calls) == model_diag["model_call_records"]
        == model_diag["events"].get("request_metadata", 0)
        and len({c.get("request_id") for c in calls}) == len(calls)
        and all(c.get("benchmark") == "diagnostic" for c in calls),
        f"{len(diagnostic_calls)} diagnostic request records; no benchmark calls.")
    add("usage_has_source_or_unavailable_marker",
        all(c.get("usage_source") in {"provider_reported", "unavailable"}
            and (not c.get("usage_complete")
                 or c.get("input_tokens") is not None and c.get("output_tokens") is not None)
            for c in calls),
        "Every recorded call identifies provider-reported or unavailable usage.")
    native_usage = (model_diag.get("final_event") or {}).get("result", {}).get("usage") or {}
    complete = bool(diagnostic_calls) and all(c.get("usage_complete") for c in diagnostic_calls)
    add("provider_usage_reconciles_with_native_diagnostic",
        complete
        and sum(c["input_tokens"] for c in diagnostic_calls) == native_usage.get("input_tokens")
        == summary["diagnostic_model_tool"]["provider_reported_input_tokens"]
        and sum(c["output_tokens"] for c in diagnostic_calls) == native_usage.get("output_tokens")
        == summary["diagnostic_model_tool"]["provider_reported_output_tokens"],
        "Meter totals match native final usage for the diagnostic, including repeated context.")
    add("call_records_exclude_bodies_and_credentials",
        all(not (set(c) & forbidden_keys) for c in calls),
        "Structured call records contain no body, message, prompt or authorization fields.")
    add("diagnostic_tool_call_succeeded",
        model_diag["exit_code"] == 0 and model_diag["tool_call_observed"]
        and model_diag["tool_calls_failed"] == 0
        and (model_diag.get("final_event") or {}).get("answer_contains_expected") is True
        and resource_diag["exit_code"] == 0 and resource_diag["tool_is_error"] is False,
        "The calculator diagnostic and the fixed model-free sleep diagnostic both completed.")

    diagnostic_ids = {"diagnostic-model-tool-01", "diagnostic-resource-tree-01"}
    sample_counts = Counter(r["trial_id"] for r in metrics if r["root_alive"] == "True")
    add("diagnostic_resource_samples_present",
        set(sample_counts) == diagnostic_ids and all(sample_counts[k] > 0 for k in diagnostic_ids),
        "Both diagnostics have at least one live process-tree sample; samples do not cover benchmark trials.")
    add("diagnostic_executable_identity_reconciles",
        model_diag["executable_sha256"] == resource_diag["executable_sha256"]
        == env["software"]["measured_executable_sha256"],
        "Both diagnostics use the release executable hash recorded in environment.json.")
    provenance = EVAL / "task_logs" / "sampler-provenance.json"
    if provenance.exists():
        p = load(provenance)
        original = EVAL / p["captured_source_path"]
        updated = EVAL / p["updated_source_path"]
        add("sampler_provenance_preserved",
            hashlib.sha256(original.read_bytes()).hexdigest() == p["captured_source_sha256"]
            and hashlib.sha256(updated.read_bytes()).hexdigest() == p["updated_source_sha256"],
            "The sampler used for the saved data and the corrected sampler are both retained.")

    offline = (EVAL / "tests" / "offline-test-results.txt").read_text(encoding="utf-8")
    add("offline_instrumentation_tests_passed",
        bool(re.search(r"(?m)^Ran [1-9][0-9]* tests? in ", offline))
        and bool(re.search(r"(?m)^OK\s*$", offline)),
        "The saved deterministic test log reports OK.")
    html_file = (EVAL / "report.html").read_text(encoding="utf-8")
    parser = Scripts()
    parser.feed(html_file)
    add("interactive_report_has_no_external_scripts",
        not parser.external and "Plotly.newPlot" in html_file and "No official benchmark attempts" in html_file,
        "The HTML embeds its plotting library and identifies the blocked status.")
    report_text = (EVAL / "report.md").read_text(encoding="utf-8")
    links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", report_text)
    missing = [
        link for link in links
        if not link.startswith(("https://", "http://", "#"))
        and link != "validation.json"
        and not (EVAL / link).exists()
    ]
    add("local_report_links_resolve",
        not missing,
        f"Checked {len(links)} report links; unresolved: {', '.join(missing) if missing else 'none'}.")
    png_names = ("diagnostic_cpu.png", "diagnostic_ram.png", "diagnostic_gpu.png", "diagnostic_tokens.png")
    pngs = [EVAL / "plots" / name for name in png_names]
    add("diagnostic_plot_files_present",
        all(path.is_file() and path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for path in pngs),
        "Diagnostic-only CPU, RAM, GPU and token plots have valid PNG signatures.")

    secrets, scan_scope = secret_values()
    matches = []
    scanned = 0
    for path in EVAL.rglob("*"):
        if not path.is_file() or path.name == "validation.json":
            continue
        raw = path.read_bytes()
        scanned += 1
        if any(value in raw for value in secrets):
            matches.append(path.relative_to(EVAL).as_posix())
    add("no_exact_known_credential_matches",
        not matches,
        f"Scanned {scanned} files for exact known values; this is not an exhaustive secret audit.")
    hard_checks_passed = all(item["passed"] for item in check.values())
    output = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "integrity_checks_passed": hard_checks_passed,
        "evaluation_complete": False,
        "official_benchmark_smoke_complete": False,
        "official_benchmark_trials_started": 0,
        "model_identity_verified": False,
        "complete_period_resource_coverage": False,
        "checks": check,
        "secret_scan_scope": scan_scope,
        "files_with_exact_known_credential_match": matches,
        "unverified": [
            "absence of unknown secrets",
            "original environment file before/after hash (no baseline hash was recorded)",
            "hidden-test access by any future agent",
            "network isolation and official verifiers",
            "full-evaluation metering and resource coverage",
        ],
    }
    (EVAL / "validation.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "integrity_checks_passed": hard_checks_passed,
        "evaluation_complete": False,
        "checks": len(check),
        "failed_checks": [name for name, item in check.items() if not item["passed"]],
        "files_with_known_credential_matches": matches,
    }, indent=2))
    if not hard_checks_passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
