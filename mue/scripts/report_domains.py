"""Render audited domain benchmark measurements and review scores."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import statistics

from benchmark_domains import ROOT, summarize


ORDER = ("software", "analytics", "finance", "logistics", "research")


def render(output):
    tasks = summarize(output)
    suffix = hashlib.sha256(str(output).encode("utf-8")).hexdigest()[:8]
    work_root = ROOT / "benchmarks/work" / f"{output.name}-{suffix}"
    for task in tasks:
        target = output / "tasks" / task["id"] / "instructions.txt"
        source = work_root / task["id"] / "instructions.txt"
        if not target.exists() and source.is_file():
            shutil.copyfile(source, target)
    logical_cpus = json.loads((output / "metadata.json").read_text(encoding="utf-8"))["logical_cpus"]
    tasks.sort(key=lambda task: (ORDER.index(task["id"].rsplit("-", 1)[0]), task["mode"] == "swarm"))
    lines = [
        "# Per-task measurements",
        "",
        f"CPU is local user + kernel time. Host-normalized percentages use {logical_cpus} logical CPUs.",
        "RAM is resident working set in MiB. Lower/upper values are sampled extrema including startup.",
        "See [methodology](METHODOLOGY.md) for accounting, sampling, and review definitions.",
        "Mode labels are requested modes. The execution table identifies runs that did not satisfy the delegation protocol.",
        "",
        "## Harness plus tool processes",
        "",
        "| Domain | Mode | Wall s | CPU s | Avg CPU, host % | Avg CPU, one core % | Peak interval CPU, host % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | Score / 10 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for task in tasks:
        r = task["resources"]
        w = r["workload"]
        score = task.get("review", {}).get("score", "pending")
        lines.append(
            f"| {task['domain']} | {task['mode']} | {r['wall_seconds']:.2f} | {w['cpu_seconds']:.3f} | "
            f"{w['avg_cpu_percent_host']:.3f} | {w['avg_cpu_percent_one_core']:.2f} | "
            f"{w['peak_interval_cpu_percent_host']:.2f} | {w['ram_avg_mib']:.2f} | "
            f"{w['ram_min_mib']:.2f} | {w['ram_max_mib']:.2f} | {score} |"
        )
    lines += [
        "", "## Harness process only", "",
        "| Domain | Mode | CPU s | Avg CPU, host % | Avg CPU, one core % | Avg RAM MiB | Lower RAM MiB | Upper RAM MiB | OS peak RSS MiB |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for task in tasks:
        h = task["resources"]["harness"]
        lines.append(
            f"| {task['domain']} | {task['mode']} | {h['cpu_seconds']:.3f} | {h['avg_cpu_percent_host']:.3f} | "
            f"{h['avg_cpu_percent_one_core']:.2f} | {h['ram_avg_mib']:.2f} | {h['ram_min_mib']:.2f} | "
            f"{h['ram_max_mib']:.2f} | {h['os_peak_working_set_mib']:.2f} |"
        )
    lines += [
        "", "## Execution and usage", "",
        "Provider-reported token totals include repeated context across requests. Cached input is a subset of input.",
        "`Not reported` means unknown, not zero; totals cover available usage records and may be partial.",
        "Charged admission tokens are recorded separately in JSON/CSV and are not a monetary bill.",
        "",
        "| Domain | Mode | Native status | Mode valid | Agents | Completed children | Requests | Input tokens | Output tokens | Cache-read tokens | Tool calls / errors | Independent checks |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for task in tasks:
        e = task["evidence"]
        u = e["provider_reported_usage"]
        usage = {field: value if value is not None else "not reported" for field, value in u.items()}
        lines.append(
            f"| {task['domain']} | {task['mode']} | {task['status']} | {task['mode_valid']} | {len(e['agents'])} | {e.get('completed_children', 0)} | "
            f"{task['model_requests']} | {usage['input_tokens']} | {usage['output_tokens']} | {usage['cache_read_tokens']} | "
            f"{e['tool_calls']} / {e['tool_errors']} | {task['checks_passed']} / {task['checks_total']} |"
        )
    lines += [
        "", "## Sampling coverage", "",
        "Job CPU includes processes that end between memory samples. Family peak commit is private memory, not RSS.",
        "",
        "| Task | Samples | Median interval ms | Max interval ms | Processes accounted / sampled | Peak family private commit MiB |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for task in tasks:
        r = task["resources"]
        lines.append(
            f"| {task['id']} | {r['sample_count']} | {r['median_actual_interval_ms']:.2f} | "
            f"{r['max_actual_interval_ms']:.2f} | {r['os_accounted_processes']} / "
            f"{r['sampled_distinct_processes']} | {r['workload']['os_peak_private_commit_mib']:.2f} |"
        )
    lines += [
        "", "## Mode totals and averages", "",
        "CPU and RAM here are weighted by each task's wall time. Quality is the arithmetic mean of task scores.",
        "These are aggregates of the observed runs, not estimates of repeated-run performance.",
        "They include paused and mode-noncompliant attempts; a nominal swarm-group average is not a clean swarm-performance estimate.",
        "",
        "| Mode | Tasks | Total wall s | Total CPU s | Avg CPU, host % | Avg workload RAM MiB | Requests | Mean score / 10 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode in ("standalone", "swarm"):
        selected = [task for task in tasks if task["mode"] == mode]
        if not selected:
            continue
        wall = sum(task["resources"]["wall_seconds"] for task in selected)
        cpu = sum(task["resources"]["workload"]["cpu_seconds"] for task in selected)
        ram = sum(task["resources"]["workload"]["ram_avg_mib"] * task["resources"]["wall_seconds"] for task in selected) / wall
        scores = [task["review"]["score"] for task in selected if "review" in task]
        score = f"{statistics.mean(scores):.2f}" if scores else "pending"
        lines.append(
            f"| {mode} | {len(selected)} | {wall:.2f} | {cpu:.3f} | {cpu / wall * 100 / logical_cpus:.3f} | "
            f"{ram:.2f} | {sum(task['model_requests'] or 0 for task in selected)} | {score} |"
        )
    lines += ["", "## Raw task evidence", ""]
    for task in tasks:
        name = task["id"]
        lines.append(
            f"- **{name}**: [resources](tasks/{name}/resources.json) · "
            f"[timeline CSV](tasks/{name}/resources.csv) · [artifacts](tasks/{name}/artifacts/) · "
            f"[checks](tasks/{name}/checks.json) · [agents](tasks/{name}/agents.json)"
        )
    (output / "MEASUREMENTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    reviewers = sorted({task["review"]["reviewer"] for task in tasks if task.get("review", {}).get("reviewer")})
    review_lines = [
        "# Personal artifact reviews",
        "",
        "Reviewer: " + ("; ".join(reviewers) if reviewers else "pending") + ".",
        "Each assessment follows direct reading of the delivered files,",
        "execution evidence, and independent checks. These are qualitative judgments, not model self-scores.",
        "",
        "Rubric: correctness **4**, completeness **2**, evidence/verification **2**, clarity/judgment **2**.",
        "Scores include incomplete delivery; local resource efficiency is reported separately.",
        "",
        "| Task | Native run status | Correctness / 4 | Completeness / 2 | Evidence / 2 | Clarity / 2 | Total / 10 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for task in tasks:
        if "review" not in task:
            continue
        review = task["review"]
        dimensions = review["dimensions"]
        review_lines.append(
            f"| {task['id']} | {task['status']} | {dimensions['correctness']} | {dimensions['completeness']} | "
            f"{dimensions['evidence_and_verification']} | {dimensions['clarity_and_judgment']} | **{review['score']}** |"
        )
    for task in tasks:
        if "review" not in task:
            continue
        review = task["review"]
        review_lines += ["", f"## {task['id']} — {review['score']}/10", "", f"**{review['verdict']}.**", "", "What worked:"]
        review_lines += [f"- {item}" for item in review["strengths"]]
        if review["deductions"]:
            review_lines += ["", "Why points were lost:"]
            review_lines += [f"- {item}" for item in review["deductions"]]
        review_lines += ["", "Evidence: " + " · ".join(
            f"[{Path(path).name}]({path})" for path in review["evidence"]
        )]
    (output / "REVIEWS.md").write_text("\n".join(review_lines) + "\n", encoding="utf-8", newline="\n")
    for task in tasks:
        timeline(output / "tasks" / task["id"], task)


def timeline(directory, task):
    with (directory / "resources.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    wall = task["resources"]["wall_seconds"]
    peak = max(float(row["workload_rss_bytes"]) for row in rows) / 1048576
    # Downsample only the illustration by time bucket, preserving each bucket's
    # maximum. Raw CSV and numeric summary retain every observation.
    buckets = {}
    for row in rows:
        key = min(719, int(float(row["seconds"]) / wall * 720))
        group = buckets.setdefault(key, [])
        group.append(row)
    points = {}
    for scope in ("harness", "workload"):
        series = []
        for key, group in sorted(buckets.items()):
            value = max(float(row[f"{scope}_rss_bytes"]) for row in group) / 1048576
            x = 60 + (key / 720) * 720
            y = 250 - value / peak * 180
            series.append(f"{x:.2f},{y:.2f}")
        points[scope] = " ".join(series)
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="840" height="315" viewBox="0 0 840 315" role="img" aria-label="{task['id']} resident memory over time">
<rect width="840" height="315" fill="#ffffff"/>
<g font-family="sans-serif" fill="#172033">
<text x="60" y="30" font-size="18">{task['id']}: resident memory</text>
<text x="60" y="53" font-size="12">MiB · 100 ms target sampling · plot buckets retain local maxima</text>
<line x1="60" y1="250" x2="780" y2="250" stroke="#94a3b8"/>
<line x1="60" y1="70" x2="60" y2="250" stroke="#94a3b8"/>
<text x="15" y="76" font-size="12">{peak:.1f}</text>
<text x="36" y="253" font-size="12">0</text>
<text x="60" y="274" font-size="12">0 s</text>
<text x="720" y="274" font-size="12">{wall:.1f} s</text>
<polyline fill="none" stroke="#d97706" stroke-width="2" points="{points['workload']}"/>
<polyline fill="none" stroke="#2563eb" stroke-width="2" points="{points['harness']}"/>
<text x="60" y="301" font-size="12" fill="#2563eb">Blue: harness</text>
<text x="220" y="301" font-size="12" fill="#b45309">Amber: harness + tool processes</text>
</g></svg>
"""
    (directory / "memory.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    render(parser.parse_args().output.resolve())
