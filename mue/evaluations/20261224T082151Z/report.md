# μe evaluation — blocked preflight

## Executive Summary

**BLOCKED — no official benchmark task was started or scored.** Scores, confidence intervals, reliability, task-level economics and leaderboard ranks are unavailable.

The configured `electron` endpoint responded to a model-list request, but the alias's weights and revision are **not verified**. A separate, narrowly scoped, non-benchmark calculator diagnostic succeeded; it is not evidence of benchmark capability. Docker was not installed or on PATH; the Hugging Face Sandbox infrastructure probe failed with HTTP 401. No isolated benchmark smoke or full run was possible. Two synthetic probe failures are **not** benchmark trial failures.

| Benchmark | Selected tasks | Planned attempts | Started | Scored | Resolve rate / 95% CI |
|---|---:|---:|---:|---:|---|
| Terminal-Bench 2.1 | 87 | 261 | 0 | 0 | unavailable |
| DeepSWE v1.1 | 108 | 324 | 0 | 0 | unavailable |
| **Overall** | **195** | **585** | **0** | **0** | **unavailable** |

See [planned_trials.csv](planned_trials.csv) for all unstarted slots; [trials.csv](trials.csv) has a header and **no trial rows**. [summary.json](summary.json) uses `null` for unavailable scores, not zero.

## 1. Evaluation Setup

- **Leaderboard source:** v0.1.22, Space commit `62314e1806886cf53a2277c5b976911b95e71eef`. Pinned public [README, changelog and benchmark manifest](benchmark_results/leaderboard-methodology/); their hashes are in [sources.json](benchmark_results/leaderboard-methodology/sources.json).
- **Terminal-Bench 2.1:** `https://github.com/harbor-framework/terminal-bench-2-1.git` at `d49e28f1e4ddd13d289e85a5f312a66750951932`; the board's 87-task full subset excludes two QEMU tasks. Agent internet access must be available as required by the tasks.
- **DeepSWE v1.1:** `https://github.com/datacurve-ai/deep-swe.git` at `0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea`; the board's 108-task full subset excludes five tasks. Agent execution must be offline, with only controlled model access.
- **Model:** `electron`, OpenAI-compatible Chat Completions, `https://xyz.aisdlcmarutisuzuki.com/v1`. The model-list endpoint returned HTTP 200; alias listed: True; server owner: `vllm`. Provider weights/revision are not established by an alias or server path. Reasoning effort, temperature and extra model parameters were not explicitly configured; the server defaults are not verified.
- **Context mismatch:** the original configuration specifies 1100000 tokens; the endpoint advertises 1048576, a difference of 51424. Neither the file nor its values were changed. Confirm the actual limit and maximum reply with the provider before benchmark setup.
- **Host:** Windows-11-10.0.26300-SP0; AMD Ryzen AI 9 365 w/ Radeon 880M, 10 physical cores / 20 threads; 23.12 GiB RAM; NVIDIA GeForce RTX 4050 Laptop GPU (6141 MiB reported). The model endpoint is remote; local GPU readings are not inference-server usage.
- **Software:** Python 3.13.9, Harbor 0.24.0, mue 0.3.0 (native Rust, ABI 1); repository HEAD `53150a9f1ebc97f1a1b69014622cc04cc9b99854`, latest source-changing commit `eaa0341f7e0980fd176c9145f1a2dd41ff5b3586`, measured release SHA-256 `2414d8cfc1c38a928aa18032e2dad5a7f7ae8ef995bc04fd0d915fc0c57543db`. [environment.json](environment.json) records details. The locked release build succeeded; [build log](benchmark_results/release-build.log).
- **Concurrency:** each diagnostic used one process/workload; benchmark concurrency was not selected or exercised. Isolation, model capacity and attribution must be validated before choosing it.

## 2. μe Architecture

`mue-cli` exposes headless `ask`, event streaming, direct tool invocation and supervised `run`/swarm modes. `mue-core` owns the state machine, budgets, context and recovery decisions; `mue-runtime` owns the streaming provider, tools, process execution and storage; `mue-control` owns supervision. The default CLI instructions and native tool registry are defined in [main.rs](../../crates/mue-cli/src/main.rs); no μe source or original environment file was changed.

The provider sends streaming Chat Completions with usage requested, assembles tool calls and reasoning, and supplies outputs to the core. Native events expose model starts, request metadata, tool starts/ends, retries, compaction and final usage. The agent retains/trims history and may compact it. Retryable transport/invalid responses and HTTP 408, 429 and 5xx use up to five retries after the first call, with backoff and `Retry-After`. See [provider.rs](../../crates/mue-runtime/src/provider.rs), [runner.rs](../../crates/mue-runtime/src/runner.rs) and [recovery.rs](../../crates/mue-core/src/recovery.rs).

The normal CLI defaults are materially relevant: 4,096 maximum requested output tokens, 32 steps plus up to five five-step extensions, 256 KiB context-byte limit, 80% compaction trigger, 300 s turn timeout, 120 s request timeout, 45 s stream-idle timeout and 30 s tool timeout. Core defaults also limit a completion to 16 tool calls. These are native defaults, not measured benchmark settings. The leaderboard supplies the model's real window and longest reply and applies the benchmark's time limit; those values and any native flags needed to match it must be resolved and disclosed before a run. No additional token or step caps were applied in the diagnostics.

## 3. Benchmark Results

There are no task-level verifier verdicts or completed attempts for either benchmark. The two infrastructure probes used a synthetic `nop` fixture, not official tasks. Docker was not installed or on PATH: [console](benchmark_results/harbor-infrastructure-probe/probe-console.txt). The Hugging Face Sandbox infrastructure probe failed with HTTP 401: [console](benchmark_results/harbor-hf-sandbox-probe/probe-console.txt). The HF command exited 0; its trial recorded `HfHubHTTPError` and no verifier. A zero CLI exit is not proof of success; inspect the trial. The read-only WSL status request timed out; no usable alternate isolation backend was demonstrated.

Official task definitions, hidden tests and reference solutions were not downloaded or inspected. No smoke test was run, and no benchmark attempts were classified as agent failures or infrastructure failures. The planned slots are marked not started rather than fabricated as failures.

## 4. Overall Performance and Reliability

Macro-average resolve rate, benchmark resolve rates, confidence intervals and percentages solved on all/any/exactly one or two attempts are **unavailable**. There are no scored task outcomes.

For a future complete run, calculate the average of the two benchmark resolve rates, not a pooled trial rate. Bootstrap at least 10,000 times over tasks, keeping each task's three attempts together and resampling separately within each benchmark; use the 2.5th and 97.5th percentiles. Report incomplete coverage and infrastructure exceptions separately. This prospective statistical method has not been executed.

## 5. Token Consumption Analysis

Only the live, non-benchmark calculator diagnostic made model requests. It used the normal model and original reasoning settings but explicitly limited its tool registry to `calculate`, ran ephemerally, and routed the same Chat Completions bytes through a loopback meter. It is a smoke diagnostic, not the benchmark configuration.

| Diagnostic call | HTTP | Input | Output | Reasoning | Cached input | Observed TTFT (s) | Request duration (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 200 | 649 | 43 | 0 | unavailable | 0.442 | 0.488 |
| 2 | 200 | 743 | 5 | 0 | unavailable | 0.155 | 0.155 |

Provider-reported sum: **1392 input + 48 output = 1440 tokens** across 2 calls. Each input count includes all context resent on that call; reasoning and cache values, when present, are subsets and are not added a second time. Missing cache counts are unavailable, not assumed zero. The native final usage and per-call meter reconcile for this diagnostic. [model_calls.jsonl](model_calls.jsonl) holds usage and non-secret metadata only; no prompts, response text or authorization headers. Benchmark token statistics are unavailable.

## 6. Latency and Throughput

The diagnostic's agent wall time was 0.745 s; observed calculator tool time was 0.0068 s. TTFT is measured from proxy receipt to the first generation-bearing SSE event, not from inside the server. Request duration includes network and proxy time. The meter also records first-to-last observed generation-event windows when at least two events are seen; chunking and hidden server timing make its derived rate an **observation, not actual server decoding TPS**. No per-task latency distribution, benchmark throughput or reliable server-side TPS is available from this sample.

## 7. CPU Profiling

Only one live process-tree sample was obtained, so the calculator diagnostic's average/peak CPU and complete core-seconds are unavailable. A separate, fixed, model-free `run_command` sleep lasting four seconds verified sampling: 5 live samples, up to 3 observed processes, and 0.453 tree CPU-seconds accumulated through the last live sample. Short-lived children and the unsampled startup/end can be missed.

The monitor samples at nominal one-second intervals and normalizes process CPU percentages against 20 logical host CPUs. Host CPU, disk and network counters include unrelated work and are not attributed to μe. Initial CPU percentages have no prior sample and remain blank. See [resource_metrics.csv](resource_metrics.csv) and the **synthetic** [CPU chart](plots/diagnostic_cpu.png).

The captured sampler took its monotonic elapsed reading before system-counter collection and its UTC timestamp afterward. The first sleep-sample interval differs by 0.399 s between those clocks; use caution when correlating them. [The exact captured sampler](scripts/resource_monitor_captured.py) is retained; [the current sampler](scripts/resource_monitor.py) pairs the clocks after collection for future runs. The original data were not altered.

## 8. RAM Profiling

The calculator diagnostic's sole live tree RSS observation was 11.94 MiB; it is neither an average nor a true peak. The separate sleep diagnostic's largest sampled tree RSS was 34.91 MiB, including observed live descendants. It is not a benchmark memory requirement, and sampled peaks may miss short processes. No memory-leak assessment, cgroup limit, container peak or OOM analysis is possible. [Synthetic RSS chart](plots/diagnostic_ram.png).

## 9. GPU Profiling

`nvidia-smi` reports local GPU-wide counters. During the synthetic sleep, sampled global utilization was 0.0% at maximum, and sampled global memory was 307 MiB at maximum. These totals include unrelated applications and cannot be attributed to μe; the remotely hosted model server was not monitored. [Synthetic GPU chart](plots/diagnostic_gpu.png).

## 10. Operational Economics

Actual inference pricing, model-server hourly cost and local infrastructure pricing were not provided or verified. Monetary cost per token, task, success, benchmark and 1,000 tasks is **unavailable**, not zero. The diagnostic's measured tokens above are the only reported consumption; they cannot estimate benchmark economics.

## 11. Failure Analysis

- Docker: Docker was not installed or on PATH; local Harbor did not launch the probe.
- HF Sandbox: the Hugging Face Sandbox infrastructure probe failed with HTTP 401; no verifier ran. A zero Harbor CLI exit would not indicate trial success.
- WSL: the read-only WSL status request timed out; no WSL-backed container runtime was established.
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
2. Confirm `electron`'s exact weights/revision, tokenizer, context window, maximum reply, reasoning setting and any pricing. Reconcile the configured window with the server's advertised value without editing the original `.env`.
3. Build and pin a native Linux μe binary and implement/qualify a Harbor agent adapter; neither is supplied by these preflight scripts. Preserve native behavior and official verifiers; respect task deadlines. Keep the inference credential outside agent-readable task data.
4. Prove Terminal-Bench connectivity and DeepSWE agent-offline enforcement while allowing only the intended model proxy; test fresh trial state, credential redaction, verifier access boundaries and trajectory/anti-answer-leak auditing.
5. Qualify per-call metering and cgroup/process monitoring; run the leaderboard smoke subset and validate records before starting all 585 planned attempts with a documented safe concurrency and infrastructure-retry policy.
6. Only after valid verifier outcomes exist, compute the requested benchmark summaries, task-level reliability, task-cluster bootstrap intervals and costs where known.

### Reproducing this preflight (Windows)

These commands reproduce **preflight diagnostics only**, not benchmark execution. Start a new directory so previous evidence is not overwritten. From `mue/`, using Python 3.13 and Rust/Cargo:

```powershell
$ref = "evaluations/20261224T082151Z"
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
& "$measure/Scripts/python.exe" -m pip install psutil==7.0.0 aiohttp==3.14.3 matplotlib==3.10.6 plotly==6.3.0 Markdown==3.8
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
