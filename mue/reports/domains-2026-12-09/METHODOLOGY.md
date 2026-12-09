# Evaluation method

## Design

The evaluation contains **five domains and ten scored live executions**:
one standalone and one swarm execution of the same scenario in each domain.
The fixture specifications and review rubric were committed as `e972abc`
before the first scored execution. Inputs are synthetic and self-contained.

The model is the existing configured deployment, `deepseek-v4.1-flash-1017`,
accessed through the native harness's Chat Completions transport. Provider
defaults are retained for reasoning and temperature. The effective context
admission cap is 32,768 tokens, with 8,192 maximum output tokens per response.
Each task has a 420-second deadline, 32 model steps per turn, 64 model requests
and 600,000 admitted tokens across the run. Those are limits, not reported usage.

Both modes use the same native executable, tools, durable storage, and input
files. Standalone has one agent. Swarm requires a root and at least two
read-only specialists; the root implements and integrates their work. This
tests analytical/review delegation, rather than multiple simultaneous writers.
All in-process agents are included in the harness process's measurements.

Runs execute sequentially. Pair order alternates by domain. There are no
manual fixes, continuation prompts, or replacement attempts for scored tasks.
The resource clock stops before independent verification or personal review.
Source, instruction, executable, and artifact hashes are retained.

A separate connectivity preflight returned `READY` successfully. It is
excluded from the ten scored tasks and from their resource figures.

## CPU and RAM

- **Harness**: the native `mue.exe` process, including its supervisor, model
  transports, in-process agents, and SQLite work.
- **Workload**: the harness plus all descendant tool processes, such as
  `cmd.exe` and Python programs created by the task.
- The Python observer and remote inference server are outside that family.
  These local resource figures do not include model-serving hardware.

The observer starts the harness suspended, assigns it to a Windows Job Object,
then resumes it. Thus descendants cannot start before accounting is attached.
Job accounting includes CPU consumed by short-lived children even when a
memory sample misses them. The root's retained process handle supplies its
final user + kernel CPU time after exit.

Samples target 100 ms; `resources.csv` records actual elapsed timestamps and
cumulative CPU counters. Windows timer resolution and observation overhead
can make actual intervals longer. Each task records median and maximum
actual intervals. RAM means use time-weighted trapezoidal integration, holding
the first and last positive measurements to the execution boundaries.

| Metric | Definition |
| --- | --- |
| CPU seconds | Cumulative user + kernel CPU time |
| Average CPU, one core | `100 * CPU seconds / wall seconds` |
| Average CPU, host | One-core percentage divided by 20 logical CPUs |
| Peak interval CPU | Maximum counter delta / actual sample interval |
| Average RAM | Time-weighted resident working set, in MiB |
| Lower / upper RAM | Smallest / largest observed positive working set |
| OS root peak | Windows-recorded peak working set of the harness |
| OS family peak commit | Job peak private committed memory; **not RSS** |

One MiB is 1,048,576 bytes. Family RAM is the sum of member working sets, so
shared pages can be counted more than once. Lower RAM includes startup and is
not a steady-state requirement. Sampled upper RAM can miss brief peaks; the
separate OS counters are retained without relabeling private commit as RSS.
Windows CPU counters also quantize short intervals. The CPU percentages do
not represent energy usage or percentage of a remote model's compute.

The observer was calibrated with a parent allocating 24 MiB and a child
allocating 48 MiB while consuming at least 0.30 CPU seconds. The checks confirm
that child CPU and memory are attributed to the family, not to the root. An
additional deterministic native four-level swarm verifies extraction of real
agent and model-usage evidence from a durable run.

## Correctness and personal scoring

Automated verification runs outside the measured workload:

- **Software:** 87 valid invoice cases, 34 invalid-input cases, exact output
  keys, input preservation, and rerunning the model-authored tests.
- **Analytics:** independent event reconciliation; rerun the delivered CLI on
  both the original data and an unseen duplicated, timezone-shifted sale.
- **Finance:** independent exact cash/revolver calculations; rerun on original
  and altered opening debt, cash, capex, sales, and stress assumptions.
- **Logistics:** independent enumeration of feasible complementary route
  subsets; check the submitted optimum and rerun on original/altered inputs.
- **Research:** numerical extraction, source independence, noninferiority
  interpretation, source-ID coverage, and report length. Causal interpretation,
  source fidelity, and recommendation quality require personal review.
  The frozen word-limit check counts whitespace-separated tokens, including
  Markdown tokens; it is a deliberately explicit counting convention.

The reviewing assistant reads the delivered artifacts, relevant tool results,
and specialist reports, then assigns **4 points correctness, 2 completeness,
2 evidence/verification, and 2 clarity/judgment**. Half-points are allowed.
The model's own claims and automated pass counts are not substituted for
review. Resource efficiency is assessed separately from quality.

### Grading correction

The first research checker unnecessarily required source-ID array order and
required the newsletter S5 in the duplicate/follow-up field. The specification
does not fix that ordering, and S5 can reasonably be classified as secondary
coverage in the prose rather than as a duplicate cohort. Offline grading was
corrected to require overlapping follow-up S6, accept optional S5, reject
repeated/primary IDs, and ignore source-list order. Initial checks are preserved
as `checks.initial.json`; `grading-amendment.json` records the correction.
No model output, workload configuration, resource sample, or native run status
was changed. Scores do not penalize these defensible classification choices.

## Scope of conclusions

This is one execution per domain/mode on one Windows machine, with one model
deployment. It is a useful cross-domain functional evaluation and local
resource snapshot. It does not estimate variance, establish a statistically
significant mode advantage, or qualify Linux/macOS or other model deployments.
Network/provider latency contributes to wall time and lowers wall-averaged
local CPU utilization. The tasks exercise bounded local tools and analytical
swarming; they are not stress tests of maximum swarm size or long-running
recovery.

## Evidence map

- `metadata.json`: environment, model, limits, executable and suite hashes.
- `summary.csv`: per-task CPU, RAM, duration, usage, and review score.
- `results.json`: complete machine-readable task summaries.
- `reviews.json`: personal scores and reasons.
- `tasks/<domain>-<mode>/resources.csv`: raw resource timeline.
- `tasks/<domain>-<mode>/resources.json`: derived resource measurements.
- `tasks/<domain>-<mode>/artifacts/`: delivered code, data products, and reports.
- `tasks/<domain>-<mode>/instructions.txt`: exact instruction-file bytes used
  by the CLI, alongside their normalized text in `configuration.json`.
- `checks.json`, `verification-log.json`, and `reference.json` where applicable:
  independent checking evidence.
- `agents.json`, `tool-trace.json`, `events.json`, and `model-usage.json`:
  actual execution/delegation evidence, without model credentials.

Native durable checkpoints and original process output remain in the ignored
`mue/benchmarks/work/` tree. Committed artifacts are sufficient to inspect the
work and recompute quality checks and resource summaries.
Task evidence has a scoped Git attribute preserving its original bytes, so
Windows line endings do not invalidate the captured artifact/instruction hashes.
