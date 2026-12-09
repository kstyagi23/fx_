# Cross-domain live evaluation v1

Five paired scenarios, each executed once as a standalone supervised agent and
once with a real swarm. Inputs and deliverable requirements are identical within
each pair. The mode instructions are the only prompt difference.

| ID | Domain | Work |
| --- | --- | --- |
| software | Software engineering | Repair integer-exact invoice allocation and test edge cases |
| analytics | Data analytics | Reconcile event revenue across currencies and UTC dates |
| finance | Financial planning | Forecast cash, revolving credit, interest, and reserve breaches |
| logistics | Operations research | Optimize two capacitated, time-window delivery routes |
| research | Research synthesis | Audit a conflicting evidence packet and recommend a pilot |

All organizations, operational records, and studies are synthetic fixtures.
Live inference uses the explicitly selected provider configuration. The
benchmark observer uses Python; the measured harness remains the native Rust
executable. No external browsing or package installation is needed.

## Frozen protocol

- Fresh workspace and durable SQLite run for each task.
- One task at a time. Alternating pair order reduces a systematic first-run
  advantage: solo/swarm, swarm/solo, solo/swarm, swarm/solo, solo/swarm.
- Same executable, model, tools, context/output limits, wall deadline, and
  run-wide request/token budgets for both modes.
- Standalone: exactly one agent. Swarm: root plus at least two read-only
  specialists. The root owns integration, file changes, and command execution.
  The underlying four-level delegation boundary remains in force.
- The model sees the fixture specification but not the evaluator's answers.
- No retry or manual repair of a scored task. Failures and partial outputs are
  retained. Provider/configuration preflight is reported separately.
- Correctness checks and independent review happen after the measurement stops.

## Review rubric (10 points per task)

The reviewing assistant reads the actual artifacts and execution evidence.
Automated checks are evidence, not the final score.

| Dimension | Points | Meaning |
| --- | ---: | --- |
| Correctness | 4 | Accurate computations, implementation, constraints, or interpretation |
| Completeness | 2 | All requested deliverables, edge cases, and recommendations |
| Evidence and verification | 2 | Reproducible work, real checks, traceable source support |
| Clarity and judgment | 2 | Useful explanation, calibrated claims, explicit limitations |

Half-points are allowed. Resource efficiency is reported independently from
output quality. A valid swarm must actually create and finish its specialists;
merely passing `--swarm` is insufficient.

## Resource definitions

The observer samples at a target 100 ms interval and retains actual timestamps.
RAM is process resident working set (RSS), in MiB (1,048,576 bytes), with
time-weighted mean and sampled positive minimum/maximum, including startup.
Both the root harness process and its entire tool-process family are measured.
Family RSS sums working sets; shared pages can be counted more than once.

CPU time is cumulative user + kernel time. Average CPU is CPU seconds divided
by elapsed wall seconds. `100%` in the one-core column means one fully occupied
logical CPU; the host-normalized column divides that value by the host's logical
CPU count. Peak CPU is the largest sampled-interval utilization, not an
instantaneous hardware peak.

On Windows, a Job Object accounts for CPU in descendants, including children
that finish between samples. Final root CPU comes from its retained process
handle. Sampled RAM can miss short-lived peaks; OS-recorded root peak working
set and job peak private commit are additional, separately named measurements.
The observer and remote model server are outside the measured process family.
Model tokens and requests are logged separately from local CPU/RAM.

One run per cell is an exploratory evaluation, not a statistically repeatable
benchmark or evidence of performance with other models.

## Run

```powershell
python scripts/benchmark_domains.py --env-file ../.env `
  --output reports/domains-YYYY-MM-DD --context-window 32768
```

The context value is a conservative benchmark admission cap, not a claim about
the provider's maximum capacity. Select a value within the deployed model's
documented capacity. The runner requires a fresh task directory and records the
executable, suite, input, instruction, and output hashes.
