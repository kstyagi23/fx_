# 0.3.0 recovery evaluation

This reruns the same five paired scenarios from
`benchmarks/domains-v1` with the same configured model, inputs, task prompts,
32,768-token context cap, 8,192-token output limit, 64-request/600,000-token
run ceilings, six-agent maximum, and 420-second task deadline.

The executable is μe 0.3.0, SHA-256
`a2552329cab4ec336021a025836668423493a6fdf312df3d883c586c876de67f`,
built from the implementation committed in `92a96c9`.

The enabled product changes are recorded rather than treated as an identical
configuration:

- The native `calculate` and `task_check` tools are added to the allowlist.
- Native artifact/invariant contracts require the requested deliverables,
  preserve immutable input hashes, check relevant arithmetic identities, and
  enforce the research report's 900-token whitespace-count limit.
- Contracts contain requirements and accounting identities, not the evaluator's
  golden answers. Independent numerical and changed-input checks remain offline.
- Default 0.3 recovery, closing reserves, child allowances, progress guidance,
  report excerpts, and tool fixes apply. Turn limits are now soft, with up to
  five five-step extensions; global request/token ceilings remain hard.
- No scored output is manually repaired or substituted.

This is a functional before/after evaluation of the updated workflow. One
execution per cell does not isolate causal contributions of each change or
estimate repeat-run variance. Source-preserving raw artifacts and native run
status are retained alongside the review scores.

## Measurement and review

The observer uses the same Windows Job Object CPU accounting and 100 ms target
RAM sampling as the [0.2 evaluation](../domains-2026-12-09/METHODOLOGY.md).
Actual timestamps are retained. CPU percentages are normalized to 20 logical
CPUs; one-core equivalents and CPU seconds are also recorded. RAM is resident
working set in MiB, with time-weighted average and sampled positive extrema
including startup. The process-family figure includes tool processes; model
weights/remote inference and the observer are outside that family.

Review uses the same 10-point rubric: correctness 4, completeness 2,
evidence/verification 2, and clarity/judgment 2. Native `verified` status means
the declared checks passed for their recorded hashes; prose interpretation is
also reviewed directly.

Run:

```text
python scripts/benchmark_domains.py --env-file ../.env --output reports/new-0.3-run --context-window 32768 --acceptance
```

Each task's `configuration.json` records its effective command and contract;
`acceptance.json` preserves the contract file. `resources.csv` contains raw
samples. `result.json`, `agents.json`, `tool-trace.json`, and `events.json`
record completion, delegation, recovery and verification behavior.

## Outcome interpretation

Native completion, artifact-check success, and mode compliance are recorded
separately. A requested swarm satisfies the evaluation protocol only if at least
two actual descendants complete. Root completion with failed reviewers, or a
single-agent run under the swarm flag, is not a compliant swarm result.

The direct reviewer added tuple-input and reversed-node-order tie probes after
finding gaps in the original automated checks. They were applied to both
versions' preserved artifacts and are recorded separately in `review-probes.json`.
They do not alter original outputs or primary pass counts.
