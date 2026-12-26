"""Generate a transparent *blocked preflight* report, never benchmark scores.

This intentionally refuses to overwrite actual trial rows: a completed
evaluation requires a separate scorer, Harbor adapter and validation.
"""

from __future__ import annotations

import csv
import html
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

import markdown
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import plotly.graph_objects as go
import plotly.io as pio
from plotly.subplots import make_subplots

EVAL = Path(__file__).resolve().parents[1]
PLOTS = EVAL / "plots"
MODEL_DIAGNOSTIC = "diagnostic-model-tool-01"
RESOURCE_DIAGNOSTIC = "diagnostic-resource-tree-01"
TRIAL_COLUMNS = [
    "benchmark", "task_id", "attempt", "final_status", "passed",
    "infrastructure_failure", "duration_seconds", "input_tokens", "output_tokens",
    "reasoning_tokens", "total_tokens", "model_calls", "tool_calls", "tool_calls_failed",
    "average_cpu_pct_normalized", "peak_cpu_pct_normalized", "average_rss_bytes",
    "peak_rss_bytes", "gpu_utilization_pct", "gpu_memory_peak_mib",
]


def load(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def json_lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def number(row: dict, key: str) -> float | None:
    try:
        return float(row[key]) if row.get(key) not in ("", None) else None
    except (ValueError, TypeError):
        return None


def present(values):
    return [x for x in values if x is not None]


def complete_sum(rows: list[dict], key: str) -> int | None:
    if not rows or any(row.get(key) is None for row in rows):
        return None
    return sum(row[key] for row in rows)


def fmt(value, places: int = 3) -> str:
    if value is None:
        return "unavailable"
    if isinstance(value, float):
        return f"{value:.{places}f}"
    return str(value)


def mib(value: float | None) -> float | None:
    return value / (1024 * 1024) if value is not None else None


def alive_rows(rows: list[dict], trial: str) -> list[dict]:
    return [r for r in rows if r.get("trial_id") == trial and r.get("root_alive") == "True"]


def savefig(name: str):
    plt.tight_layout()
    plt.savefig(PLOTS / name, dpi=135, bbox_inches="tight")
    plt.close()


def create_charts(resource_rows: list[dict], calls: list[dict]) -> list:
    """Create only charts grounded in observed diagnostics."""
    figures = []
    rows = alive_rows(resource_rows, RESOURCE_DIAGNOSTIC)
    if rows:
        x = [number(r, "elapsed_seconds") for r in rows]
        cpu_system = [number(r, "system_cpu_pct") for r in rows]
        cpu_tree = [number(r, "tree_cpu_pct_normalized") for r in rows]
        plt.figure(figsize=(9, 4))
        plt.plot(x, cpu_system, marker="o", label="Whole host CPU (includes unrelated work)")
        plt.plot(x, [v if v is not None else math.nan for v in cpu_tree],
                 marker="o", label="μe process tree (normalized)")
        plt.title("Model-free 4 s sleep diagnostic — NOT benchmark")
        plt.xlabel("Seconds since monitor started")
        plt.ylabel("CPU utilization (%)")
        plt.ylim(bottom=0)
        plt.legend(loc="best", fontsize=8)
        savefig("diagnostic_cpu.png")

        fig = go.Figure()
        fig.add_scatter(x=x, y=cpu_system, mode="lines+markers", name="Whole host CPU")
        fig.add_scatter(x=x, y=cpu_tree, mode="lines+markers", name="μe tree CPU")
        fig.update_layout(title="CPU — synthetic sleep, not benchmark",
                          xaxis_title="Seconds since monitor start", yaxis_title="CPU (% of host)",
                          hovermode="x unified", template="plotly_white")
        figures.append(fig)

        root = [mib(number(r, "root_rss_bytes")) for r in rows]
        children = [mib(number(r, "children_rss_bytes")) for r in rows]
        tree = [mib(number(r, "tree_rss_bytes")) for r in rows]
        plt.figure(figsize=(9, 4))
        plt.plot(x, root, marker="o", label="μe root")
        plt.plot(x, children, marker="o", label="Live descendants")
        plt.plot(x, tree, marker="o", label="Observed tree")
        plt.title("Process RSS: model-free 4 s sleep diagnostic — NOT benchmark")
        plt.xlabel("Seconds since monitor started")
        plt.ylabel("RSS (MiB)")
        plt.ylim(bottom=0)
        plt.legend(loc="best", fontsize=8)
        savefig("diagnostic_ram.png")

        fig = go.Figure()
        for name, values in (("μe root", root), ("Live descendants", children), ("Observed tree", tree)):
            fig.add_scatter(x=x, y=values, mode="lines+markers", name=name)
        fig.update_layout(title="RSS — synthetic sleep, not benchmark",
                          xaxis_title="Seconds since monitor start", yaxis_title="RSS (MiB)",
                          hovermode="x unified", template="plotly_white")
        figures.append(fig)

        gpu = [number(r, "gpu_global_utilization_pct") for r in rows]
        gpu_mem = [number(r, "gpu_global_memory_used_mib") for r in rows]
        if present(gpu):
            fig, axes = plt.subplots(figsize=(9, 4))
            axes.plot(x, gpu, marker="o", color="#0f766e", label="Whole-GPU utilization")
            axes.set_ylim(0, 100)
            axes.set_xlabel("Seconds since monitor started")
            axes.set_ylabel("Global GPU utilization (%)")
            axes.set_title("Local GPU globally — synthetic diagnostic, not inference")
            other = axes.twinx()
            other.plot(x, gpu_mem, marker="s", color="#b45309", label="Whole-GPU memory")
            other.set_ylabel("Global GPU memory (MiB)")
            axes.legend(loc="upper left", fontsize=8)
            other.legend(loc="upper right", fontsize=8)
            savefig("diagnostic_gpu.png")

            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_scatter(x=x, y=gpu, mode="lines+markers", name="Whole-GPU utilization",
                            secondary_y=False)
            fig.add_scatter(x=x, y=gpu_mem, mode="lines+markers", name="Whole-GPU memory",
                            secondary_y=True)
            fig.update_layout(title="Local GPU globally — not remote inference",
                              xaxis_title="Seconds since monitor start",
                              hovermode="x unified", template="plotly_white")
            fig.update_yaxes(title_text="Utilization (%)", range=[0, 100], secondary_y=False)
            fig.update_yaxes(title_text="Memory (MiB)", secondary_y=True)
            figures.append(fig)

    if calls:
        names = [f"Call {i + 1}" for i in range(len(calls))]
        inputs = [c.get("input_tokens") for c in calls]
        outputs = [c.get("output_tokens") for c in calls]
        width = 0.34
        xs = list(range(len(calls)))
        fig, ax = plt.subplots(figsize=(9, 4))
        for offset, values, label in ((-width / 2, inputs, "Input"), (width / 2, outputs, "Output")):
            bars = ax.bar([i + offset for i in xs],
                          [x if x is not None else math.nan for x in values], width, label=label)
            for bar, value in zip(bars, values):
                ax.annotate("unavailable" if value is None else str(value),
                            (bar.get_x() + bar.get_width() / 2,
                             bar.get_height() if value is not None else 0),
                            ha="center", va="bottom", fontsize=8)
        ax.set_xticks(xs, names)
        ax.set_ylabel("Provider-reported tokens")
        ax.set_title("Live calculator diagnostic — NOT benchmark")
        ax.legend()
        savefig("diagnostic_tokens.png")

        fig = go.Figure()
        fig.add_bar(x=names, y=inputs, name="Input", text=inputs, textposition="auto")
        fig.add_bar(x=names, y=outputs, name="Output", text=outputs, textposition="auto")
        fig.update_layout(title="Provider tokens — calculator diagnostic, not benchmark",
                          barmode="group", yaxis_title="Tokens",
                          hovermode="x unified", template="plotly_white")
        figures.append(fig)
    return figures


def main() -> None:
    env = load(EVAL / "environment.json")
    sources = load(EVAL / "benchmark_results" / "leaderboard-methodology" / "sources.json")
    if not env or not sources:
        raise SystemExit("capture the environment and public benchmark manifest first")
    planned = csv_rows(EVAL / "planned_trials.csv")
    groups = defaultdict(list)
    for row in planned:
        if row.get("status") != "not_started":
            raise SystemExit("this blocked-report generator cannot summarize started benchmark attempts")
        groups[(row["benchmark"], row["task_id"])].append(int(row["attempt"]))
    if (len(planned) != sources["planned_trials"]
            or any(sorted(attempts) != [1, 2, 3] for attempts in groups.values())):
        raise SystemExit("planned manifest does not have exactly three attempts per task")
    trial_file = EVAL / "trials.csv"
    if csv_rows(trial_file):
        raise SystemExit("refusing to replace recorded benchmark trial rows")
    with trial_file.open("w", encoding="utf-8", newline="") as stream:
        csv.DictWriter(stream, fieldnames=TRIAL_COLUMNS).writeheader()

    diagnostic = load(EVAL / "task_logs" / MODEL_DIAGNOSTIC / "diagnostic.json", {})
    resource_diag = load(EVAL / "task_logs" / RESOURCE_DIAGNOSTIC / "diagnostic.json", {})
    calls = [r for r in json_lines(EVAL / "model_calls.jsonl") if r.get("task_id") == MODEL_DIAGNOSTIC]
    metrics = csv_rows(EVAL / "resource_metrics.csv")
    model_samples = alive_rows(metrics, MODEL_DIAGNOSTIC)
    tool_samples = alive_rows(metrics, RESOURCE_DIAGNOSTIC)
    sampler_provenance = load(EVAL / "task_logs" / "sampler-provenance.json", {})
    recorded_sampler = sampler_provenance.get("captured_source_path", "scripts/resource_monitor.py")
    timestamp_discrepancy = None
    if len(tool_samples) >= 2:
        wall_interval = (datetime.fromisoformat(tool_samples[1]["timestamp_utc"])
                         - datetime.fromisoformat(tool_samples[0]["timestamp_utc"])).total_seconds()
        elapsed_interval = (number(tool_samples[1], "elapsed_seconds")
                            - number(tool_samples[0], "elapsed_seconds"))
        timestamp_discrepancy = abs(wall_interval - elapsed_interval)
    probes = [load(p, {}) for p in sorted(EVAL.glob("endpoint_probe_*.json"))]
    endpoint = probes[-1] if probes else load(EVAL / "endpoint_probe.json", {})
    docker_probe = load(EVAL / "benchmark_results" / "harbor-infrastructure-probe" / "probe.json", {})
    hf_probe = load(EVAL / "benchmark_results" / "harbor-hf-sandbox-probe" / "probe.json", {})
    if not docker_probe or not hf_probe or any(
        probe.get("container_launched") is not False for probe in (docker_probe, hf_probe)
    ):
        raise SystemExit("blocked report requires two recorded failed isolation probes")
    docker_console = (EVAL / "benchmark_results" / "harbor-infrastructure-probe" /
                      "probe-console.txt").read_text(encoding="utf-8", errors="replace")
    hf_console = (EVAL / "benchmark_results" / "harbor-hf-sandbox-probe" /
                  "probe-console.txt").read_text(encoding="utf-8", errors="replace")
    host_preflight = load(EVAL / "benchmark_results" / "host-container-preflight.json", {})
    docker_detail = ("Docker was not installed or on PATH" if "Docker is not installed" in docker_console
                     else f"Docker Harbor preflight failed (exit {fmt(docker_probe.get('exit_code'))})")
    hf_detail = ("the Hugging Face Sandbox infrastructure probe failed with HTTP 401"
                 if "401 Unauthorized" in hf_console
                 else f"Hugging Face Sandbox failed with {fmt(hf_probe.get('harbor_exception_type'))}")
    wsl_detail = ("the read-only WSL status request timed out"
                  if host_preflight.get("wsl_status_error_kind") == "TimeoutExpired"
                  else f"the WSL status request returned {fmt(host_preflight.get('wsl_status_exit_code'))}")
    model_settings = env["model_file_configuration_sanitized"]
    limits = endpoint.get("public_model_metadata") or {}
    reported_input = complete_sum(calls, "input_tokens")
    reported_output = complete_sum(calls, "output_tokens")
    reasoning = complete_sum(calls, "reasoning_tokens")
    cached = complete_sum(calls, "cached_input_tokens")
    total = (reported_input + reported_output
             if reported_input is not None and reported_output is not None else None)
    last_cpu = number(tool_samples[-1], "tree_cpu_seconds_observed") if tool_samples else None
    max_rss = max(present([number(r, "tree_rss_bytes") for r in tool_samples]), default=None)
    gpu_samples = present([number(r, "gpu_global_utilization_pct") for r in tool_samples])
    gpu_mem_samples = present([number(r, "gpu_global_memory_used_mib") for r in tool_samples])
    benchmark_summaries = {}
    for key in ("terminal-bench-2.1", "deep-swe"):
        spec = sources["benchmarks"][key]
        count = sum(1 for b, _ in groups if b == key)
        if count != spec["leaderboard_full_tasks"]:
            raise SystemExit(f"task manifest mismatch: {key}")
        benchmark_summaries[key] = {
            "version": spec["version"],
            "repository": spec["repository"],
            "commit": spec["commit"],
            "selected_tasks": count,
            "planned_attempts": count * 3,
            "started_attempts": 0,
            "scored_attempts": 0,
            "agent_failures": 0,
            "benchmark_infrastructure_failures": 0,
            "not_started_attempts": count * 3,
            "resolve_rate": None,
            "confidence_interval_95_pct": None,
            "reliability": None,
            "status": "not_started_isolation_preflight_failed",
        }
    summary = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "evaluation_status": "blocked_preflight_no_benchmark_score",
        "leaderboard_space_commit": sources["leaderboard_space_commit"],
        "leaderboard_version": sources["leaderboard_version"],
        "model_identifier": model_settings["model_identifier"],
        "model_weights_and_revision_verified": False,
        "configured_context_tokens": model_settings.get("context_window_tokens"),
        "endpoint_advertised_max_model_len": limits.get("max_model_len"),
        "benchmarks": benchmark_summaries,
        "overall": {
            "planned_attempts": len(planned),
            "started_attempts": 0,
            "scored_attempts": 0,
            "not_started_attempts": len(planned),
            "macro_average_resolve_rate": None,
            "confidence_interval_95_pct": None,
            "reliability": None,
        },
        "infrastructure_probes": {
            "synthetic_probe_failures": 2,
            "docker": docker_probe,
            "hf_sandbox": hf_probe,
            "benchmark_retries": 0,
        },
        "diagnostic_model_tool": {
            "scope": "not_benchmark",
            "agent_wall_seconds": diagnostic.get("agent_wall_seconds"),
            "exit_code": diagnostic.get("exit_code"),
            "expected_answer_observed": (diagnostic.get("final_event") or {}).get("answer_contains_expected"),
            "tool_call_observed": diagnostic.get("tool_call_observed"),
            "tool_calls_failed": diagnostic.get("tool_calls_failed"),
            "model_calls": len(calls),
            "provider_reported_input_tokens": reported_input,
            "provider_reported_output_tokens": reported_output,
            "provider_reported_total_tokens": total,
            "provider_reported_reasoning_tokens": reasoning,
            "provider_reported_cached_input_tokens": cached,
            "calls_with_complete_provider_usage": sum(bool(c.get("usage_complete")) for c in calls),
            "native_retry_events": diagnostic.get("events", {}).get("model_retry", 0),
            "individual_retry_indices_available": False,
            "tool_execution_seconds_observed": diagnostic.get("tool_execution_seconds_observed"),
            "resource_alive_samples": len(model_samples),
            "single_tree_rss_bytes": number(model_samples[0], "tree_rss_bytes")
            if len(model_samples) == 1 else None,
            "average_cpu_pct_normalized": None,
            "true_peak_rss_bytes": None,
        },
        "diagnostic_resource_tree": {
            "scope": "model_free_not_benchmark",
            "agent_wall_seconds": resource_diag.get("agent_wall_seconds"),
            "exit_code": resource_diag.get("exit_code"),
            "alive_samples": len(tool_samples),
            "sampled_peak_tree_rss_bytes": max_rss,
            "tree_cpu_seconds_observed_through_last_alive_sample": last_cpu,
            "sampled_peak_process_count": max(
                present([number(r, "process_count") for r in tool_samples]), default=None
            ),
            "gpu_global_utilization_pct_samples": gpu_samples,
            "gpu_global_memory_mib_samples": gpu_mem_samples,
            "sampler_source_for_recorded_samples": recorded_sampler,
            "first_interval_wall_elapsed_discrepancy_seconds": timestamp_discrepancy,
            "sampler_was_updated_after_capture": bool(sampler_provenance),
        },
        "inference_cost": None,
        "infrastructure_cost": None,
        "unavailable_or_unqualified": [
            "benchmark scores and confidence intervals", "task-level efficiency and reliability",
            "exact model weights and revision", "actual model-server GPU usage and generation time",
            "model-call retry indices", "benchmark container/cgroup metrics",
            "offline-network enforcement and Harbor μe agent adapter",
            "inference and infrastructure pricing", "benchmark trajectories and verifier outputs",
        ],
    }
    (EVAL / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    PLOTS.mkdir(exist_ok=True)
    figures = create_charts(metrics, calls)
    (PLOTS / "README.md").write_text(
        "# Diagnostic plots only\n\n"
        "These charts are from a live calculator preflight and a separate, fixed, model-free "
        "4-second sleep. Neither is a benchmark task. The CPU, RAM and GPU charts contain "
        "only sampled observations; host and GPU totals include unrelated processes.\n\n"
        "No benchmark success, reliability, tokens-per-task, latency distribution, model-TPS, "
        "or resource-versus-success chart is available: no benchmark trial ran.\n",
        encoding="utf-8",
    )

    call_rows = []
    for i, c in enumerate(calls, 1):
        call_rows.append(
            f"| {i} | {fmt(c.get('http_status'))} | {fmt(c.get('input_tokens'))} | "
            f"{fmt(c.get('output_tokens'))} | {fmt(c.get('reasoning_tokens'))} | "
            f"{fmt(c.get('cached_input_tokens'))} | {fmt(c.get('ttft_seconds'))} | "
            f"{fmt(c.get('request_duration_seconds'))} |"
        )
    call_table = "\n".join(call_rows) or "| — | — | — | — | — | — | — | — |"
    b1, b2 = benchmark_summaries["terminal-bench-2.1"], benchmark_summaries["deep-swe"]
    cpu_model = env["host"].get("cpu") or {}
    if isinstance(cpu_model, list):
        cpu_model = cpu_model[0] if cpu_model else {}
    cpu_name = (cpu_model.get("Name") or "unavailable").strip()
    nv = env["host"].get("nvidia_gpus") or []
    gpu_name = (f"{nv[0]['name']} ({nv[0]['vram_mib']} MiB reported)" if nv else "unavailable")
    version = env["software"].get("measured_executable_version") or "unavailable"
    model_rss = mib(number(model_samples[0], "tree_rss_bytes")) if len(model_samples) == 1 else None
    sampled_mem = mib(max_rss)
    if len(model_samples) == 1:
        model_cpu_note = ("Only one live process-tree sample was obtained, so the calculator "
                          "diagnostic's average/peak CPU and complete core-seconds are unavailable.")
        model_memory_note = (f"The calculator diagnostic's sole live tree RSS observation was "
                             f"{fmt(model_rss, 2)} MiB; it is neither an average nor a true peak.")
    else:
        model_cpu_note = (f"The calculator diagnostic produced {len(model_samples)} live process-tree "
                          "samples; these do not establish exact peaks or full-period attribution.")
        model_memory_note = (f"The calculator diagnostic produced {len(model_samples)} live RSS samples; "
                             "sampled values are not true peaks.")
    if sampler_provenance:
        time_note = (
            f"The captured sampler took its monotonic elapsed reading before system-counter collection "
            f"and its UTC timestamp afterward. The first sleep-sample interval differs by "
            f"{fmt(timestamp_discrepancy, 3)} s between those clocks; use caution when correlating them. "
            f"[The exact captured sampler]({recorded_sampler}) is retained; "
            f"[the current sampler](scripts/resource_monitor.py) pairs the clocks after collection "
            f"for future runs. The original data were not altered."
        )
    else:
        time_note = (
            f"The sampler pairs UTC and monotonic timestamps after system-counter collection. "
            f"The first sleep-sample wall-versus-elapsed interval difference is "
            f"{fmt(timestamp_discrepancy, 3)} s; short phases can still be missed."
        )
    model_ok = bool(diagnostic.get("exit_code") == 0
                    and diagnostic.get("tool_call_observed")
                    and (diagnostic.get("final_event") or {}).get("answer_contains_expected"))
    native_usage = ((diagnostic.get("final_event") or {}).get("result") or {}).get("usage") or {}
    reconciled = (reported_input is not None and reported_output is not None
                  and native_usage.get("input_tokens") == reported_input
                  and native_usage.get("output_tokens") == reported_output)
    usage_note = ("The native final usage and per-call meter reconcile for this diagnostic."
                  if reconciled else "Native final usage and meter totals are unavailable or do not reconcile.")
    build_note = ("The locked release build succeeded; [build log](benchmark_results/release-build.log)."
                  if (EVAL / "benchmark_results" / "release-build.log").exists()
                  else "A release binary was recorded; the build log is unavailable.")
    hf_sentence = hf_detail[:1].upper() + hf_detail[1:]
    wsl_sentence = wsl_detail[:1].upper() + wsl_detail[1:]
    expected_context = model_settings.get("context_window_tokens")
    advertised_context = limits.get("max_model_len")
    diff = (expected_context - advertised_context
            if isinstance(expected_context, int) and isinstance(advertised_context, int) else None)
    attempt_counts = Counter(row["benchmark"] for row in planned)
    status_note = (
        "**BLOCKED — no official benchmark task was started or scored.** "
        "Scores, confidence intervals, reliability, task-level economics and leaderboard ranks are unavailable."
    )
    report = f"""# μe evaluation — blocked preflight

## Executive Summary

{status_note}

The configured `{model_settings['model_identifier']}` endpoint {'responded to a model-list request' if endpoint.get('endpoint_reachable') else 'was not established by the model-list request'}, but the alias's weights and revision are **not verified**. A separate, narrowly scoped, non-benchmark calculator diagnostic {'succeeded' if model_ok else 'did not establish success'}; it is not evidence of benchmark capability. {docker_detail}; {hf_detail}. No isolated benchmark smoke or full run was possible. Two synthetic probe failures are **not** benchmark trial failures.

| Benchmark | Selected tasks | Planned attempts | Started | Scored | Resolve rate / 95% CI |
|---|---:|---:|---:|---:|---|
| Terminal-Bench 2.1 | {b1['selected_tasks']} | {attempt_counts['terminal-bench-2.1']} | 0 | 0 | unavailable |
| DeepSWE v1.1 | {b2['selected_tasks']} | {attempt_counts['deep-swe']} | 0 | 0 | unavailable |
| **Overall** | **{b1['selected_tasks'] + b2['selected_tasks']}** | **{len(planned)}** | **0** | **0** | **unavailable** |

See [planned_trials.csv](planned_trials.csv) for all unstarted slots; [trials.csv](trials.csv) has a header and **no trial rows**. [summary.json](summary.json) uses `null` for unavailable scores, not zero.

## 1. Evaluation Setup

- **Leaderboard source:** v{sources['leaderboard_version']}, Space commit `{sources['leaderboard_space_commit']}`. Pinned public [README, changelog and benchmark manifest](benchmark_results/leaderboard-methodology/); their hashes are in [sources.json](benchmark_results/leaderboard-methodology/sources.json).
- **Terminal-Bench 2.1:** `{b1['repository']}` at `{b1['commit']}`; the board's {b1['selected_tasks']}-task full subset excludes two QEMU tasks. Agent internet access must be available as required by the tasks.
- **DeepSWE v1.1:** `{b2['repository']}` at `{b2['commit']}`; the board's {b2['selected_tasks']}-task full subset excludes five tasks. Agent execution must be offline, with only controlled model access.
- **Model:** `{model_settings['model_identifier']}`, OpenAI-compatible Chat Completions, `{model_settings['base_url_sanitized']}`. The model-list endpoint returned HTTP {fmt(endpoint.get('http_status'))}; alias listed: {fmt(endpoint.get('configured_identifier_listed'))}; server owner: `{fmt(limits.get('owned_by'))}`. Provider weights/revision are not established by an alias or server path. Reasoning effort, temperature and extra model parameters were not explicitly configured; the server defaults are not verified.
- **Context mismatch:** the original configuration specifies {fmt(expected_context)} tokens; the endpoint advertises {fmt(advertised_context)}, a difference of {fmt(diff)}. Neither the file nor its values were changed. Confirm the actual limit and maximum reply with the provider before benchmark setup.
- **Host:** {env['host']['os']}; {cpu_name}, {env['host']['physical_cpu_cores']} physical cores / {env['host']['logical_cpu_threads']} threads; {fmt(env['host']['total_ram_bytes'] / (1024**3), 2)} GiB RAM; {gpu_name}. The model endpoint is remote; local GPU readings are not inference-server usage.
- **Software:** Python {env['software']['python']}, Harbor {env['software']['harbor']}, {version}; repository HEAD `{env['software']['repository_commit']}`, latest source-changing commit `{env['software']['mue_source_last_commit']}`, measured release SHA-256 `{env['software']['measured_executable_sha256']}`. [environment.json](environment.json) records details. {build_note}
- **Concurrency:** each diagnostic used one process/workload; benchmark concurrency was not selected or exercised. Isolation, model capacity and attribution must be validated before choosing it.

## 2. μe Architecture

`mue-cli` exposes headless `ask`, event streaming, direct tool invocation and supervised `run`/swarm modes. `mue-core` owns the state machine, budgets, context and recovery decisions; `mue-runtime` owns the streaming provider, tools, process execution and storage; `mue-control` owns supervision. The default CLI instructions and native tool registry are defined in [main.rs](../../crates/mue-cli/src/main.rs); no μe source or original environment file was changed.

The provider sends streaming Chat Completions with usage requested, assembles tool calls and reasoning, and supplies outputs to the core. Native events expose model starts, request metadata, tool starts/ends, retries, compaction and final usage. The agent retains/trims history and may compact it. Retryable transport/invalid responses and HTTP 408, 429 and 5xx use up to five retries after the first call, with backoff and `Retry-After`. See [provider.rs](../../crates/mue-runtime/src/provider.rs), [runner.rs](../../crates/mue-runtime/src/runner.rs) and [recovery.rs](../../crates/mue-core/src/recovery.rs).

The normal CLI defaults are materially relevant: 4,096 maximum requested output tokens, 32 steps plus up to five five-step extensions, 256 KiB context-byte limit, 80% compaction trigger, 300 s turn timeout, 120 s request timeout, 45 s stream-idle timeout and 30 s tool timeout. Core defaults also limit a completion to 16 tool calls. These are native defaults, not measured benchmark settings. The leaderboard supplies the model's real window and longest reply and applies the benchmark's time limit; those values and any native flags needed to match it must be resolved and disclosed before a run. No additional token or step caps were applied in the diagnostics.

## 3. Benchmark Results

There are no task-level verifier verdicts or completed attempts for either benchmark. The two infrastructure probes used a synthetic `nop` fixture, not official tasks. {docker_detail}: [console](benchmark_results/harbor-infrastructure-probe/probe-console.txt). {hf_sentence}: [console](benchmark_results/harbor-hf-sandbox-probe/probe-console.txt). The HF command exited {fmt(hf_probe.get('exit_code'))}; its trial recorded `{fmt(hf_probe.get('harbor_exception_type'))}` and no verifier. A zero CLI exit is not proof of success; inspect the trial. {wsl_sentence}; no usable alternate isolation backend was demonstrated.

Official task definitions, hidden tests and reference solutions were not downloaded or inspected. No smoke test was run, and no benchmark attempts were classified as agent failures or infrastructure failures. The planned slots are marked not started rather than fabricated as failures.

## 4. Overall Performance and Reliability

Macro-average resolve rate, benchmark resolve rates, confidence intervals and percentages solved on all/any/exactly one or two attempts are **unavailable**. There are no scored task outcomes.

For a future complete run, calculate the average of the two benchmark resolve rates, not a pooled trial rate. Bootstrap at least 10,000 times over tasks, keeping each task's three attempts together and resampling separately within each benchmark; use the 2.5th and 97.5th percentiles. Report incomplete coverage and infrastructure exceptions separately. This prospective statistical method has not been executed.

## 5. Token Consumption Analysis

Only the live, non-benchmark calculator diagnostic made model requests. It used the normal model and original reasoning settings but explicitly limited its tool registry to `calculate`, ran ephemerally, and routed the same Chat Completions bytes through a loopback meter. It is a smoke diagnostic, not the benchmark configuration.

| Diagnostic call | HTTP | Input | Output | Reasoning | Cached input | Observed TTFT (s) | Request duration (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
{call_table}

Provider-reported sum: **{fmt(reported_input)} input + {fmt(reported_output)} output = {fmt(total)} tokens** across {len(calls)} calls. Each input count includes all context resent on that call; reasoning and cache values, when present, are subsets and are not added a second time. Missing cache counts are unavailable, not assumed zero. {usage_note} [model_calls.jsonl](model_calls.jsonl) holds usage and non-secret metadata only; no prompts, response text or authorization headers. Benchmark token statistics are unavailable.

## 6. Latency and Throughput

The diagnostic's agent wall time was {fmt(diagnostic.get('agent_wall_seconds'))} s; observed calculator tool time was {fmt(diagnostic.get('tool_execution_seconds_observed'), 4)} s. TTFT is measured from proxy receipt to the first generation-bearing SSE event, not from inside the server. Request duration includes network and proxy time. The meter also records first-to-last observed generation-event windows when at least two events are seen; chunking and hidden server timing make its derived rate an **observation, not actual server decoding TPS**. No per-task latency distribution, benchmark throughput or reliable server-side TPS is available from this sample.

## 7. CPU Profiling

{model_cpu_note} A separate, fixed, model-free `run_command` sleep lasting four seconds verified sampling: {len(tool_samples)} live samples, up to {fmt(summary['diagnostic_resource_tree']['sampled_peak_process_count'], 0)} observed processes, and {fmt(last_cpu)} tree CPU-seconds accumulated through the last live sample. Short-lived children and the unsampled startup/end can be missed.

The monitor samples at nominal one-second intervals and normalizes process CPU percentages against {env['host']['logical_cpu_threads']} logical host CPUs. Host CPU, disk and network counters include unrelated work and are not attributed to μe. Initial CPU percentages have no prior sample and remain blank. See [resource_metrics.csv](resource_metrics.csv) and the **synthetic** [CPU chart](plots/diagnostic_cpu.png).

{time_note}

## 8. RAM Profiling

{model_memory_note} The separate sleep diagnostic's largest sampled tree RSS was {fmt(sampled_mem, 2)} MiB, including observed live descendants. It is not a benchmark memory requirement, and sampled peaks may miss short processes. No memory-leak assessment, cgroup limit, container peak or OOM analysis is possible. [Synthetic RSS chart](plots/diagnostic_ram.png).

## 9. GPU Profiling

`nvidia-smi` reports local GPU-wide counters. During the synthetic sleep, sampled global utilization was {fmt(max(gpu_samples) if gpu_samples else None, 1)}% at maximum, and sampled global memory was {fmt(max(gpu_mem_samples) if gpu_mem_samples else None, 0)} MiB at maximum. These totals include unrelated applications and cannot be attributed to μe; the remotely hosted model server was not monitored. [Synthetic GPU chart](plots/diagnostic_gpu.png).

## 10. Operational Economics

Actual inference pricing, model-server hourly cost and local infrastructure pricing were not provided or verified. Monetary cost per token, task, success, benchmark and 1,000 tasks is **unavailable**, not zero. The diagnostic's measured tokens above are the only reported consumption; they cannot estimate benchmark economics.

## 11. Failure Analysis

- Docker: {docker_detail}; local Harbor did not launch the probe.
- HF Sandbox: {hf_detail}; no verifier ran. A zero Harbor CLI exit would not indicate trial success.
- WSL: {wsl_detail}; no WSL-backed container runtime was established.
- Model: alias is reachable but exact weights/revision, actual context and output limits are not verified.
- Task failures, intermittent successes, timeouts, context overflows and benchmark tool failures: **not observed because no official task ran**. No benchmark retries occurred.

For a future run, retain every physical attempt and label infrastructure errors separately. The proposed policy is up to two fresh-environment retries of each *confirmed infrastructure failure*, preserving the original record and logical attempt ID; do not retry ordinary agent failures under this policy. Exhausted retries leave an explicitly incomplete slot. This is prospective and is not implemented by the current scripts.

## 12. Efficiency and Instrumentation Limitations

The experimental proxy has offline checks for byte-preserving request/response forwarding, fragmented SSE, reasoning/tool-call frames, usage, HTTP 429/`Retry-After` and truncated streams. The live check exercised only Chat Completions and two successful calls. It does not yet establish equivalence for all redirects, compression, disconnect timing, parallel subagents, failures or long streams, and it does not identify individual retries. Numeric usage is provider-reported; no character-based token estimate is substituted. Exact-tokenizer fallback is unavailable until the weights/tokenizer are identified.

The sampler covers a local Windows process tree, not a whole evaluation or container cgroups. A child existing between samples can be missed; RSS sums can double-count shared pages; startup, end and short phases may be unsampled. The monitor and proxy themselves are not included in the μe process tree. System and GPU counters are global. These limits prevent an efficiency ranking or claims of peak usage.

Before a real run, validate meter transparency and cancellation, correlate retries and subagent calls, add Linux cgroup resource collection, capture sanitized full trajectories, and test network controls. Do not optimize prompts, tool semantics or verification to alter scores.

## 13. Comparison With Harness Leaderboard

No exact matching model weights, revision, reasoning setting and inference route were verified, and μe has no scored trials here. No side-by-side result, equivalence claim or rank is supportable. Native context/reply limits and the Windows diagnostic versus the board's Linux sandboxes are further differences. The public methodology requires three attempts and audits answer access; actual official publication would require its own review.

## 14. Final Assessment and Resume Requirements

**Assessment:** connectivity, a native calculator tool call, provider usage capture and a basic sampled process-tree monitor were demonstrated only in diagnostics. Capability, reliability, token efficiency, CPU/RAM efficiency and benchmark rank remain unknown.

To resume safely:

1. Obtain a working Harbor-supported isolated Linux container/sandbox backend. For HF Sandbox, resolve the authorization failure through the normal secure login/billing process; never paste credentials into reports. Do not install or reconfigure the host without authorization.
2. Confirm `{model_settings['model_identifier']}`'s exact weights/revision, tokenizer, context window, maximum reply, reasoning setting and any pricing. Reconcile the configured window with the server's advertised value without editing the original `.env`.
3. Build and pin a native Linux μe binary and implement/qualify a Harbor agent adapter; neither is supplied by these preflight scripts. Preserve native behavior and official verifiers; respect task deadlines. Keep the inference credential outside agent-readable task data.
4. Prove Terminal-Bench connectivity and DeepSWE agent-offline enforcement while allowing only the intended model proxy; test fresh trial state, credential redaction, verifier access boundaries and trajectory/anti-answer-leak auditing.
5. Qualify per-call metering and cgroup/process monitoring; run the leaderboard smoke subset and validate records before starting all {len(planned)} planned attempts with a documented safe concurrency and infrastructure-retry policy.
6. Only after valid verifier outcomes exist, compute the requested benchmark summaries, task-level reliability, task-cluster bootstrap intervals and costs where known.

### Reproducing this preflight (Windows)

These commands reproduce **preflight diagnostics only**, not benchmark execution. Start a new directory so previous evidence is not overwritten. From `mue/`, using Python 3.13 and Rust/Cargo:

```powershell
$ref = "evaluations/{EVAL.name}"
$id = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ")
$out = "evaluations/$id"
New-Item -ItemType Directory -Force "$out/scripts", "$out/tests" | Out-Null
Copy-Item "$ref/scripts/*.py" "$out/scripts"
Copy-Item "$ref/tests/*.py" "$out/tests"
Copy-Item -Recurse "$ref/fixtures" "$out/fixtures"
$temp = Join-Path $env:LOCALAPPDATA "Temp/opencode"
$build = Join-Path $temp "mue-build-$id"
$harbor = Join-Path $temp "mue-harbor-$id"
$measure = Join-Path $temp "mue-measure-$id"
cargo build --workspace --release --locked --target-dir $build
python -m venv $harbor
& "$harbor/Scripts/python.exe" -m pip install -r "$ref/benchmark_results/harbor-requirements-lock.txt"
python -m venv $measure
& "$measure/Scripts/python.exe" -m pip install psutil=={env['software']['psutil']} aiohttp=={env['software']['aiohttp']} matplotlib=={env['software']['matplotlib']} plotly=={env['software']['plotly']} Markdown==3.8
& "$measure/Scripts/python.exe" "$out/scripts/capture_leaderboard.py"
& "$measure/Scripts/python.exe" "$out/scripts/probe_endpoint.py"
& "$measure/Scripts/python.exe" "$out/scripts/capture_host_preflight.py"
& "$harbor/Scripts/python.exe" "$out/scripts/run_harbor_probe.py" docker
& "$harbor/Scripts/python.exe" "$out/scripts/run_harbor_probe.py" hf-sandbox
& "$measure/Scripts/python.exe" "$out/scripts/run_offline_tests.py"
& "$measure/Scripts/python.exe" "$out/scripts/collect_environment.py"
& "$measure/Scripts/python.exe" "$out/scripts/snapshot_packages.py"
& "$measure/Scripts/python.exe" "$out/scripts/run_diagnostic.py"
& "$measure/Scripts/python.exe" "$out/scripts/run_resource_diagnostic.py"
& "$measure/Scripts/python.exe" "$out/scripts/generate_blocked_report.py"
& "$measure/Scripts/python.exe" "$out/scripts/validate_artifacts.py"
```

The HF probe intentionally removes inherited credential environment variables but can use the normal cached Hugging Face login. Run it only if HF Sandbox usage is authorized. A changed server, dependency index or machine may produce different observations. The captured Harbor dependency versions are listed without URLs in [harbor-requirements-lock.txt](benchmark_results/harbor-requirements-lock.txt); package hashes were not captured.

## Artifact and Security Notes

[environment.json](environment.json), [summary.json](summary.json), [planned_trials.csv](planned_trials.csv), [trials.csv](trials.csv), [model_calls.jsonl](model_calls.jsonl), [resource_metrics.csv](resource_metrics.csv), [task_logs/](task_logs/), [benchmark_results/](benchmark_results/) and [plots/](plots/) distinguish diagnostics, probes and missing benchmark data. The self-contained interactive [report.html](report.html) contains diagnostic plots. Per-model output text is deliberately not retained in this preflight; no official task trajectories exist. The original `.env` was not modified or copied, and its contents and credentials were not dumped. See [validation.json](validation.json) for reconciliation and an exact-known-credential scan; such a scan cannot prove absence of unknown secrets.
"""
    (EVAL / "report.md").write_text(report, encoding="utf-8")

    dashboard_charts = []
    for i, figure in enumerate(figures):
        dashboard_charts.append(pio.to_html(
            figure, full_html=False, include_plotlyjs="inline" if i == 0 else False,
            config={"responsive": True, "displaylogo": False},
        ))
    charts_html = "\n".join(dashboard_charts) or "<p>No diagnostic chart is available.</p>"
    rendered_report = markdown.markdown(report, extensions=["tables", "fenced_code", "toc"])
    page = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>μe evaluation — blocked preflight</title>
<style>
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #172334; background:#f4f7fa; }
body { max-width: 1200px; margin:auto; padding:24px; line-height:1.55; }
header,section,details { background:white; border:1px solid #d9e2eb; border-radius:12px; padding:20px; margin-bottom:18px; }
h1,h2,h3 { line-height:1.2; } h1 { margin-top:0; }
.alert { padding:14px; border-left:5px solid #b45309; background:#fff7ed; font-weight:650; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin:18px 0 0; }
.card { padding:12px; background:#f1f5f9; border-radius:8px; }
.card strong { display:block; font-size:1.55rem; color:#0f4860; }
.muted { color:#536476; } summary { cursor:pointer; font-weight:700; font-size:1.2rem; }
a { color:#005e87; } code { background:#f1f5f9; padding:1px 3px; border-radius:3px; }
pre { overflow:auto; background:#f1f5f9; padding:14px; } pre code { background:transparent; }
table { border-collapse:collapse; width:100%; margin:12px 0; font-size:0.94rem; }
th,td { padding:8px; text-align:left; border-bottom:1px solid #dce3eb; }
img { max-width:100%; } .plotly-graph-div { max-width:100%; }
@media (max-width:600px) { body { padding:10px; } table { display:block; overflow:auto; } }
</style></head><body><header><h1>μe evaluation</h1>
<div class="alert">Blocked preflight. No official benchmark attempts were started or scored.</div>
<div class="cards">"""
    cards = [
        ("Planned attempts", len(planned)), ("Started / scored", "0 / 0"),
        ("Benchmark score", "Unavailable"), ("Diagnostic model calls", len(calls)),
    ]
    page += "".join(
        f'<div class="card"><strong>{html.escape(str(value))}</strong>{html.escape(label)}</div>'
        for label, value in cards
    )
    page += """</div></header><section><h2>Interactive diagnostics</h2>
<p class="muted">These are not benchmark results. The resource workload is a fixed model-free sleep;
host/GPU totals include unrelated processes. Zoom and toggle series using the legend.</p>"""
    page += charts_html
    page += "</section><details open><summary>Full technical report</summary><article>"
    page += rendered_report
    page += "</article></details></body></html>\n"
    (EVAL / "report.html").write_text(page, encoding="utf-8")
    print(json.dumps({
        "status": summary["evaluation_status"], "planned": len(planned),
        "benchmark_started": 0, "diagnostic_calls": len(calls),
        "resource_diagnostic_live_samples": len(tool_samples),
        "interactive_charts": len(figures),
    }, indent=2))


if __name__ == "__main__":
    main()
