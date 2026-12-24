# Methodology

This is one new, unmodified attempt per cell of the frozen
[`domains-v1`](../../benchmarks/domains-v1/README.md) suite. The previous
[μe 0.3.0 evaluation](../domains-0.3.0/) remains intact. Connectivity and the
native calculator were checked separately before the scored runs. No scored
attempt was retried, resumed, repaired, or replaced.

## Configuration

- **Executable:** the same native μe 0.3.0 executable as the previous evaluation,
  SHA-256 `a2552329cab4ec336021a025836668423493a6fdf312df3d883c586c876de67f`.
  Its historical source provenance is commit `92a96c9`. The executable was
  verified against the earlier report's recorded hash; the current checkout is
  not presented as its source.
- **Model:** the configured `electron` alias from `mue/.env`; the underlying
  model identity is not independently established. The preceding report used
  `deepseek-v4.1-flash-1017` at a different provider endpoint. Credentials
  are excluded from the report.
- **Context:** the environment file specifies a 1,100,000-token context, but
  the effective benchmark cap was deliberately set to **32,768** to match the
  prior evaluation. This cap is not a claim about provider capacity.
- **Common limits:** 420-second native deadline, 64 model requests, 600,000
  admission tokens, 8,192 output tokens, 32 initial steps with 0.3's extensions,
  six agents and concurrency three. The observer has a separate 450-second
  safety timeout. The native `calculate` and `task_check` tools and the same
  pinned acceptance contracts were enabled.
- **Order:** software standalone/swarm; analytics swarm/standalone; finance
  standalone/swarm; logistics swarm/standalone; research standalone/swarm.
  Scored tasks ran sequentially. Read-only review and additional probes were
  performed after the affected task's measurement window.
- **Changed environment:** the Python platform identifier changed from
  `Windows-10-10.0.26300-SP0` to `Windows-11-10.0.26300-SP0`; Python changed
  3.11.9 → 3.13.9 and psutil 7.2.2 → 7.0.0. The recorded processor, logical and
  physical core counts, and host RAM match. These differences and provider
  conditions preclude a model-only causal attribution.

Each task's `configuration.json` contains the normalized command, prompt, mode
instructions, input hashes, and acceptance contract. The
[comparison](comparison.json) checks identities against the previous report;
the [audit](audit.json) verifies the binary, suite, artifacts and measurements.

## Outcomes and scoring

Native status, primary check success, and mode compliance are distinct. A
standalone run is mode-valid if exactly one agent ran. A requested swarm is
mode-valid only when at least two actual child agents completed; **strict
completion** additionally requires the root's native status to be
`completed`. Root completion and correct preserved artifacts do not make an
unfinished swarm compliant.

The primary independent checks are the frozen suite's submitted-output and
changed-input checks, authored unit tests for software, and the research field,
length, and citation checks. A native `verified` receipt covers only its
declared artifacts and assertions, not every substantive claim in a memo.
The two paused roots have native verification pending despite passing their
offline artifact checks.

GPT-6.1 Terra directly reviewed every deliverable and trace using the original
10-point rubric: correctness 4, completeness 2, evidence/verification 2, and
clarity/judgment 2. Scores are judgments, not model self-scores. The previous
report was reviewed by GPT-6 Astra and its original scores are preserved; the
different reviewer and subsequently expanded probes limit score comparisons.

The [supplemental probes](review-probes.json) were executed after measurement on
copies of the current and previous artifacts. They cover tuple rejection,
customer-label ties, vehicle input order, depot/matrix permutation, sales
multipliers above 100%, and extra FX dates; unavailable artifacts are recorded
as unknown. Independent exact-rational finance sensitivities are also recorded
there. These probes do not change the original task artifacts or primary
check counts, and the earlier reviews were not retroactively rescored.

## Resource accounting

The external Windows observer assigns the native process to a Job Object before
it executes. CPU is cumulative local user + kernel time, including descendants
that exit between samples. Host CPU percentage is CPU seconds / wall seconds /
20 logical CPUs × 100; the measurements also show one-core percentage. Peak
interval CPU is an interval maximum, not an instantaneous hardware peak.

RAM is the sum of sampled process resident working sets in MiB. The average is
time-weighted by actual sample timestamps, extending endpoint values to the
measurement boundaries. The lower and upper values are positive **sampled**
extrema including startup, not guaranteed lifetime extremes; shared pages can
be counted more than once and brief peaks can be missed. OS root peak working
set and family peak private commit are separately labeled. Sampling targeted
100 ms; raw timestamps and observed intervals are retained. Local observer
overhead and remote inference hardware are excluded.

Provider token counts include repeated context. Aggregates sum available usage
records and may omit failed or unfinished model effects; coverage is listed in
`comparison.json`. `null` cache-read usage means **not reported**, not zero.
Admission tokens are neither costs nor a monetary bill.

## Reproduction and preservation

From `mue/`, with a separately verified copy of the historical executable and
an authorized environment file, a **new** live run can be started with:

```powershell
python scripts/benchmark_domains.py --binary benchmarks/work/reference-binaries/a2552329cab4ec336021a025836668423493a6fdf312df3d883c586c876de67f/mue.exe --binary-source-commit 92a96c9 --env-file .env --output reports/NEW-OUTPUT-DIRECTORY --context-window 32768 --acceptance
```

This incurs live provider requests and will produce new observations, not
recreate these outputs. The runner refuses to overwrite an existing scored
task. Regenerate the views from the saved results without live inference:

```powershell
python scripts/review_domain_probes.py reports/domains-electron-2026-12-24 --baseline reports/domains-0.3.0
python scripts/report_domains.py reports/domains-electron-2026-12-24
python scripts/audit_domain_report.py reports/domains-electron-2026-12-24 --binary benchmarks/work/reference-binaries/a2552329cab4ec336021a025836668423493a6fdf312df3d883c586c876de67f/mue.exe
```

The committed `comparison.json` contains aggregate instruction-prefix counts
from both local checkpoint directories. To reproduce those counts, both
directories must be present before running the comparison command below.
Otherwise it would overwrite the archived counts with empty or partial
evidence; use the committed comparison instead.

```powershell
python scripts/compare_domain_reports.py reports/domains-0.3.0 reports/domains-electron-2026-12-24
```

The committed report preserves task outputs, contracts, traces, agent statuses,
usage records, resources and raw sampled timelines. Full durable SQLite
checkpoints and the reference executable remain locally in the ignored
`benchmarks/work/` directory; they are not included in the report commit.
One supporting analytics artifact originally named `aux.py` is stored as
`tasks/analytics-standalone/artifacts/artifact-aux.py`, because Git for Windows
cannot index the reserved basename. Its bytes and recorded SHA-256 are
unchanged; `artifact-paths.json` maps the original name, and the audit checks
the archived copy. Original task records and tool traces still use `aux.py`.
