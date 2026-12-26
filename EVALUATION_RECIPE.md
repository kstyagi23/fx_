# Project: Comprehensive Evaluation of μe (mue)

You are acting as a **senior AI infrastructure engineer, benchmark engineer and performance analyst**.

Your task is to conduct a comprehensive, reproducible evaluation of my AI agent harness, **μe (mue)**, using the same benchmark datasets and evaluation methodology as the Hugging Face Harness Leaderboard.

This is not merely a test of whether the agent can solve coding problems. I want to understand:

1. How capable μe is at solving real-world agentic tasks.
2. How reliably it solves those tasks.
3. How efficiently it uses the underlying model.
4. How many input and output tokens it consumes.
5. How much CPU and RAM it requires.
6. How much time it spends executing tasks and interacting with the model.
7. How efficiently it uses available system resources.
8. What the overall operational economics of running μe look like.

The final deliverable must be a detailed technical evaluation report with raw measurements, aggregate statistics, charts, confidence intervals, and actionable findings.

---

# PHASE 1 — Understand the μe architecture

The harness is located at:

`./mue/`

Start by thoroughly understanding its implementation.

Inspect:

- Project structure.
- Entrypoint and execution commands.
- Agent execution lifecycle.
- Model client and API integration.
- Tool execution mechanisms.
- Subagent orchestration, if present.
- Context management and conversation history.
- Retry mechanisms.
- Streaming implementation.
- Tool calling and response parsing.
- Logging and telemetry.
- Existing token usage tracking.
- Configuration and environment variables.

Read:

`./mue/.env`

**IMPORTANT SECURITY REQUIREMENTS:**

- Never print API keys, passwords, tokens, or credentials.
- Never include secrets in logs, reports, CSV files or terminal output.
- Never overwrite or modify the original `.env`.
- Never expose the contents of `.env` in the evaluation artifacts.
- Read only the configuration necessary to identify the configured model and its endpoint.

Identify the following configuration:

- Model identifier.
- Provider.
- API base URL.
- API protocol.
- Context window.
- Maximum output token limit.
- Reasoning effort, if configured.
- Any inference parameters.
- Tool-calling configuration.
- Other relevant runtime parameters.

The model specified in `./mue/.env` MUST be used for every evaluation.

Do not silently substitute another model, provider, endpoint or model revision.

If the configured model cannot be accessed or its identity cannot be verified, report the issue before proceeding with the full evaluation.

Do not modify μe's system prompt, tools, agent logic, context management or reasoning implementation to artificially improve its performance.

The objective is to evaluate μe as it actually exists.

---

# PHASE 2 — Benchmark setup

Use the following two benchmarks.

## 2.1 Terminal-Bench 2.1

Official benchmark:

https://github.com/laude-institute/terminal-bench

Benchmark version: **Terminal-Bench 2.1**

This benchmark evaluates real-world terminal-based tasks, including software development, debugging, system administration and other command-line operations.

Requirements:

- Use the official benchmark task definitions.
- Preserve the official task verifiers.
- Preserve the default task time limits.
- Enable internet access as required by the benchmark.
- Use isolated environments for individual trials.
- Do not access hidden tests or reference solutions.

## 2.2 DeepSWE v1.1

Use the exact DeepSWE v1.1 benchmark used by the Harness Leaderboard.

Use its official benchmark repository and pinned task snapshot.

Requirements:

- Preserve the original task definitions.
- Preserve the official grading mechanism.
- Enforce offline execution for the agent, as in the current leaderboard methodology.
- Use isolated environments.
- Do not access hidden tests or reference solutions.

The current leaderboard's methodology and version information must be used as the authoritative reference:

https://huggingface.co/spaces/harness-hub/harness-leaderboard

Use Harbor as the benchmark orchestration and execution framework:

https://harborframework.com/

Before downloading or executing the benchmarks, inspect the current official Harness Leaderboard README and changelog.

Pin and record the exact benchmark versions, commits and task snapshots used.

Do not substitute a different version of either benchmark.

Do not add unrelated benchmarks to the primary leaderboard-comparable evaluation.

---

# PHASE 3 — Reproduce the leaderboard evaluation methodology

Follow the public leaderboard methodology as closely as possible.

### Execution requirements

1. Run μe in headless mode.
2. No human intervention is permitted during individual tasks.
3. Each task must execute in its own isolated environment.
4. Each task must start from a clean benchmark-provided state.
5. Use the model specified in `./mue/.env`.
6. Use a consistent reasoning effort across all attempts.
7. Preserve μe's own system prompt, tools and execution behaviour.
8. Respect the original benchmark time limits.
9. Do not artificially cap tokens, reasoning steps or tool calls.
10. Record every execution, including failures and infrastructure errors.

### Three attempts per task

Run every task exactly three times.

Each attempt must start from a fresh environment.

Do not reuse modified repositories, context, agent memory or previous solutions from another attempt.

Record each attempt independently.

For every task, calculate:

- Number of successful attempts.
- Number of failed attempts.
- Number of infrastructure failures.
- Success rate across three attempts.
- Whether the task was solved in all three attempts.
- Whether the task was solved at least once.

### Important

Do not count infrastructure failures as ordinary agent failures.

Retry infrastructure failures according to a documented policy, retain their original records, and report how many retries were required.

Do not silently exclude failed, incomplete or timed-out executions.

---

# PHASE 4 — Comprehensive model token accounting

This is a critical part of the evaluation.

I want exact token consumption statistics for μe.

Inspect the model client and implement instrumentation at the model API boundary.

If necessary, introduce a transparent metering proxy between μe and the model endpoint.

The instrumentation must preserve:

- Streaming.
- Tool calls.
- Function calling.
- Reasoning responses.
- Response formats.
- Error handling.
- Retry behaviour.

Do not change the actual model interaction semantics.

Capture every model request and response, including requests made by subagents if applicable.

### Record the following for every model API call:

**Input tokens**
- Input/prompt tokens.
- Cached input tokens.
- Cache-read tokens.
- Cache-write tokens, when available.

**Output tokens**
- Output/completion tokens.
- Reasoning tokens, when separately reported.
- Other generated token categories, when available.

**Request statistics**
- Model identifier.
- Timestamp.
- Request ID.
- Request latency.
- Time to first token (TTFT).
- Total generation time.
- Time to complete the request.
- Tokens per second.
- HTTP response status.
- Retry count.
- Whether the request succeeded.
- Whether the response was streamed.

Record provider-reported token counts wherever available.

Do not estimate token counts based on character length.

If the provider does not return usage information, use the exact model tokenizer and clearly label the resulting measurements as estimated rather than provider-reported.

Do not mix estimated and provider-reported token counts without identifying their source.

### Aggregate token statistics

Calculate:

- Total input tokens.
- Total output tokens.
- Total reasoning tokens.
- Total cached input tokens.
- Total tokens consumed.
- Average input tokens per task.
- Average output tokens per task.
- Average total tokens per task.
- Average input tokens per successful task.
- Average output tokens per successful task.
- Average tokens per API request.
- Median tokens per task.
- P95 token consumption per task.
- Maximum token consumption per task.
- Input/output token ratio.
- Token consumption across all three attempts.

Remember that input tokens must be summed across individual API calls, including repeated context sent to the model.

Do not count a conversation's initial prompt only once when it is transmitted multiple times.

Track token consumption separately for each benchmark, task and attempt.

---

# PHASE 5 — CPU and RAM monitoring

I want continuous system resource monitoring throughout the entire evaluation.

Implement a dedicated resource monitoring process.

Use an appropriate monitoring library such as `psutil`, alongside Linux cgroup metrics wherever available.

### Monitoring frequency

Capture resource measurements every 1 second.

Record the start and completion timestamps of every trial.

### CPU measurements

Capture:

- Overall system CPU utilization.
- CPU utilization of μe.
- CPU utilization of child processes.
- CPU utilization of the complete μe process tree.
- Average CPU utilization.
- Maximum CPU utilization.
- CPU time consumed.
- CPU core-seconds per task.
- CPU core-seconds per benchmark.
- CPU utilization during model generation.
- CPU utilization during tool execution.

Report utilization normalized against the number of available CPU cores.

### RAM measurements

Capture:

- Overall system RAM usage.
- Available system RAM.
- μe process RSS.
- μe process VMS.
- Child-process memory consumption.
- Total μe process-tree memory consumption.
- Average RAM consumption.
- Maximum RAM consumption.
- Peak RSS.
- Memory consumption per task.
- Memory consumption per benchmark.
- Swap usage.
- Out-of-memory events.
- Container/cgroup memory limits and peak usage, where available.

### Resource attribution

Where tasks execute inside containers, collect their individual cgroup statistics.

When task-level attribution is not possible, distinguish system-wide usage from harness-specific usage.

Do not attribute unrelated processes' resource consumption to μe.

### Optional GPU monitoring

If a GPU is available, also capture:

- GPU utilization.
- GPU memory utilization.
- GPU VRAM consumption.
- Peak GPU memory.
- GPU power consumption, when available.
- GPU temperature, when available.

Use `nvidia-smi` or the appropriate hardware monitoring interface.

Clearly distinguish the resources consumed by the local harness from those consumed by a remotely hosted inference server.

### Additional system metrics

Where feasible, also track:

- Disk read/write throughput.
- Disk usage.
- Network bytes transmitted and received.
- Process count.
- Thread count.
- Open file descriptors.
- Resource limit violations.

All resource measurements must be timestamped and available for correlation with model calls and individual task executions.

---

# PHASE 6 — Latency and execution performance

Measure the complete agent lifecycle.

For every task and attempt, capture:

- Total wall-clock execution time.
- Model initialization time, if applicable.
- Time to first model response.
- Total model API waiting time.
- Total model generation time.
- Total tool execution time.
- Total shell command execution time.
- Total time spent waiting on external operations.
- Number of model calls.
- Number of tool calls.
- Number of failed tool calls.
- Number of retries.
- Number of subagent invocations, if applicable.
- Final task completion time.

### Throughput calculations

Calculate:

**Model TPS**
- Output tokens / actual model generation time.

**Overall output throughput**
- Total output tokens / total agent wall-clock time.

**Task throughput**
- Number of completed tasks / total evaluation duration.

Report average, median and P95 wherever applicable.

Distinguish model generation time from overall agent execution time.

Do not use total wall-clock time as the denominator for model TPS.

---

# PHASE 7 — Evaluation scores and statistical analysis

Use the official benchmark verifiers as the source of truth.

Calculate the following separately for Terminal-Bench 2.1 and DeepSWE v1.1.

### Benchmark scores

- Total tasks.
- Total trials.
- Successful trials.
- Failed trials.
- Infrastructure failures.
- Resolve rate.
- Average attempt success rate.
- 95% confidence interval.
- Average task completion time.
- Median task completion time.
- P95 task completion time.
- Average input tokens.
- Average output tokens.
- Average total tokens.
- Average CPU utilization.
- Average RAM consumption.
- Peak RAM consumption.

### Reliability

Calculate:

- Percentage of tasks solved in all three attempts.
- Percentage of tasks solved at least once.
- Percentage solved in exactly two attempts.
- Percentage solved in exactly one attempt.
- Percentage never solved.

### Overall μe score

Calculate the macro-average resolve rate across the two benchmarks.

Do not simply pool all trials if that would weight the benchmarks by their number of tasks.

Report the individual benchmark scores alongside the overall score.

### Confidence intervals

Calculate 95% confidence intervals using bootstrap resampling over tasks.

Use at least 10,000 bootstrap iterations where computationally practical.

Keep each task's three attempts together when resampling, and calculate the overall macro-average by resampling within each benchmark.

Clearly describe the statistical method used.

Do not present a score without its confidence interval.

---

# PHASE 8 — Cost and operational economics

Calculate the inference cost if reliable pricing information is available.

Use the actual model's provider pricing or a configured infrastructure cost.

Capture:

- Input token cost.
- Cached input token cost.
- Output token cost.
- Total inference cost.
- Cost per task.
- Cost per successful task.
- Cost per benchmark.
- Cost per 1,000 tasks.
- Cost per 1 million input tokens.
- Cost per 1 million output tokens.

For a self-hosted model, calculate infrastructure cost separately using the actual GPU/server hourly cost, if known.

Do not assume that a self-hosted model has zero inference cost.

If the pricing information is unavailable, report the token consumption and mark the monetary cost as unavailable rather than inventing a value.

Keep inference costs separate from local CPU/RAM infrastructure costs.

---

# PHASE 9 — Data collection and artifact structure

Create a dedicated evaluation directory:

`./mue/evaluations/<timestamp>/`

Preserve all raw results.

The following files are mandatory:

### 1. summary.json

Machine-readable aggregate evaluation results.

### 2. trials.csv

One row per task attempt.

Include:

- Benchmark.
- Task identifier.
- Attempt number.
- Final status.
- Pass/fail.
- Infrastructure failure status.
- Execution duration.
- Input tokens.
- Output tokens.
- Reasoning tokens.
- Total tokens.
- Model calls.
- Tool calls.
- Average CPU.
- Peak CPU.
- Average RAM.
- Peak RAM.
- GPU statistics, if available.

### 3. model_calls.jsonl

One record for every model API call.

Include request timestamps, model identifier, token usage, latency, TTFT, generation time, throughput, response status and retry details.

Never include API credentials or sensitive request headers.

### 4. resource_metrics.csv

Timestamped system and process-level CPU/RAM measurements, with GPU metrics where available.

### 5. task_logs/

Preserve individual task execution logs and benchmark verifier outputs.

### 6. benchmark_results/

Preserve benchmark-specific results, raw Harbor outputs, trajectories and task-level records.

### 7. environment.json

Record:

- OS and version.
- Kernel version.
- CPU model.
- Number of CPU cores and threads.
- Total RAM.
- GPU model and VRAM.
- Python version.
- Harbor version.
- μe Git commit.
- μe version.
- Benchmark versions and commits.
- Evaluation timestamp.
- Concurrency configuration.
- Model identifier.
- Reasoning effort.
- Relevant sanitized model configuration.

### 8. plots/

Generate charts for:

- CPU utilization over time.
- RAM consumption over time.
- GPU utilization over time.
- Input and output token consumption.
- Tokens consumed per task.
- Task execution duration.
- Model TPS distribution.
- Token usage versus task success.
- CPU consumption versus task success.
- RAM consumption versus task success.
- Benchmark success rates.
- Attempt-level reliability.

### 9. report.md

The complete technical evaluation report.

### 10. report.html

An interactive evaluation dashboard containing the principal metrics, charts, benchmark results and resource usage timelines.

---

# PHASE 10 — Complete evaluation report

The final report must be comprehensive and suitable for engineering review and sharing with technical stakeholders.

Structure it as follows:

## Executive Summary

Present the overall μe evaluation score, benchmark performance, reliability, token consumption and resource requirements.

## 1. Evaluation Setup

Explain the architecture, benchmark versions, model configuration, execution methodology and hardware environment.

## 2. μe Architecture

Describe the harness components relevant to the evaluation, including model interactions, tool execution, context handling and orchestration.

## 3. Benchmark Results

Present separate results for:

- Terminal-Bench 2.1
- DeepSWE v1.1

Include task-level and aggregate statistics.

## 4. Overall Performance

Present the macro-average score, confidence interval and reliability statistics.

## 5. Token Consumption Analysis

Analyze input tokens, output tokens, reasoning tokens, cached tokens, API calls and token efficiency.

Identify tasks or execution patterns that result in unusually high token consumption.

## 6. Latency and Throughput

Analyze TTFT, generation time, model TPS, overall output throughput and task completion time.

## 7. CPU Profiling

Analyze average and peak CPU consumption, core-seconds, utilization trends and CPU-heavy operations.

## 8. RAM Profiling

Analyze average and peak memory usage, memory growth, process-level consumption, swap and potential memory leaks.

## 9. GPU Profiling

Include GPU consumption and utilization if available.

## 10. Operational Economics

Calculate inference cost and infrastructure cost wherever reliable information is available.

## 11. Failure Analysis

Analyze:

- Tasks that failed consistently.
- Tasks that passed intermittently.
- Model API failures.
- Tool execution failures.
- Timeouts.
- Context overflow.
- Token limit issues.
- Infrastructure failures.
- Unexpected runtime behaviour.

Identify the most common failure patterns.

## 12. Efficiency Analysis

Identify opportunities to improve:

- Token efficiency.
- Model call efficiency.
- Tool execution efficiency.
- CPU consumption.
- RAM consumption.
- Overall task completion time.

Do not recommend changes that compromise benchmark integrity.

## 13. Comparison With Harness Leaderboard

Where the exact same model, model weights, reasoning effort and compatible inference configuration exist on the public leaderboard, retrieve the corresponding reference results.

Present a side-by-side comparison.

If the model configuration or infrastructure differs, explicitly state the differences.

Never claim official leaderboard equivalence or assign an official rank to μe without an actual published evaluation.

## 14. Final Assessment

Provide:

- Overall score.
- Benchmark-specific scores.
- Reliability assessment.
- Token efficiency assessment.
- CPU efficiency assessment.
- Memory efficiency assessment.
- Performance bottlenecks.
- Most significant engineering findings.
- Recommended improvement priorities.

---

# PHASE 11 — Execution and quality controls

Before beginning the full evaluation:

1. Verify the model endpoint.
2. Verify the model identifier.
3. Verify μe can run headlessly.
4. Verify that tool calling works.
5. Verify that token usage is captured.
6. Verify that resource monitoring works.
7. Verify that the benchmark environment can launch.
8. Execute a smoke test with a small number of tasks.
9. Validate the generated logs and measurements.

After the smoke test succeeds, execute the complete evaluation.

Choose a safe, documented concurrency level based on available hardware and model-server capacity. Do not launch unlimited concurrent processes. Preserve task-level resource attribution.

Do not change concurrency halfway through a run without documenting and separating the affected results.

Do not stop after the first benchmark. Complete both benchmarks unless a genuine execution blocker prevents it.

Preserve all completed results if the evaluation is interrupted. Never discard valid completed trials.

At the end, validate:

- Every planned task has three recorded attempts or a documented infrastructure exception.
- Every scored task has a valid benchmark verdict.
- Every model interaction has a corresponding usage record or an explicit usage-unavailable marker.
- Resource measurements cover the evaluation period.
- Aggregate statistics reconcile with the raw data.
- No secrets appear in the artifacts.
- No hidden tests or reference solutions were accessed.

---

# FINAL INSTRUCTIONS

Do not merely write a proposed evaluation plan.

Actually inspect μe, set up the instrumentation, configure Harbor, execute the benchmarks, collect the metrics, analyze the results and generate the final report.

Make reasonable engineering decisions independently.

If a feature is unsupported by μe or the environment, document the limitation and continue with the remaining evaluation.

Do not fabricate missing metrics.

Do not silently omit failed executions.

Do not modify μe's underlying agent behaviour to improve benchmark scores.

**The objective is to obtain an honest, reproducible and statistically defensible performance profile of μe, using the model configured in `./mue/.env`.**

Final deliverables:

- Complete Markdown report.
- Interactive HTML report.
- Machine-readable JSON results.
- CSV task-level results.
- Per-call token accounting.
- Timestamped CPU/RAM/GPU monitoring data.
- Performance and resource utilization charts.
- Raw benchmark logs and trajectories.

The evaluation should be independently reproducible using the recorded configuration and instructions.