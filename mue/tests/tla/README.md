# Recovery and supervision models

`EffectRecovery.tla` models one accepted non-idempotent tool call. It checks
that the host saves the pending action before executing it, automatic recovery
does not repeat an ambiguous write, and a durably recorded result survives.

It is an abstract policy check, not a proof of filesystem or OS behavior.
The Rust core tests exercise the same transitions, and `scripts/verify.py`
drives actual process termination, checkpoint loading, and transport recovery.

```sh
python tests/tla/check.py --download
```

The first run downloads the official TLC 1.8.0 jar and verifies its pinned
SHA-256. Later runs use the cached development artifact.

The correct model must pass. Two planted defects must produce their named
counterexamples:

- Automatically replay an ambiguous write: `NoAutomaticWriteReplay`.
- Execute before saving the pending action: `NoEffectBeforeBarrier`.

`Supervision.tla` adds a finite abstract model for direct/deferred delegation,
duplicate event delivery, revision-bound publication, and quiescent task
ownership transfer. Its correct model passes; four additional planted defects
must violate `MaxDepth`, `OneActivation`, `VerifiedPublication`, and `OneWriter`.

`Delivery.tla` models one required reporting workflow and a separate artifact
receipt. It includes older run states with a disabled or cancelled check.
`RequiredCompletion` rejects success without a completed required check,
even after file verification. `RequiredReport` rejects an agent-installed
reporter taking over a completed program's report. The two planted defects
waive cancelled work or allow a second reporter. This model covers delivery
safety with one required reporter. It makes no claim that a blocked workflow
will eventually activate or that an arbitrary calculation is correct.
The combined checker runs three correct cases and eight mutants.

Transition mapping:

| Model | Implementation |
| --- | --- |
| Prepare | `Engine::next_action`, then `SessionStore::save` in `run_turn` |
| Execute | `ToolRegistry::execute` |
| Record | `Engine::accept_tool`, then `SessionStore::save` |
| CrashAndRecover | `SessionStore::load`, then `Engine::recover` |
| Finish | subsequent model completion and the saved terminal state |
| Activate / CompleteCheck | `FlowBook::observe`, `advance`, `accept` and `fail` |
| Install / Finalize | `ManagedRun::flow_control`, `FlowBook::failed_required`, run completion and report selection |
