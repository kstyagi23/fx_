# Working on μe

Read `docs/BASELINE.md`, `docs/HOST_API.md`, and `reports/verification/README.md`
before changing public behavior.

## Ownership

- `mue-core` owns the pure agent state machine, contracts, budgets, and recovery
  decisions. It performs no I/O and owns no credentials or worker threads.
- `mue-runtime` owns transport, tools, process lifetime, storage, and toolkit
  adapters. Save pending effects before dispatch and completed results afterward.
- `mue-control` owns pure supervision, task ownership, budgets, and Flow programs.
- `mue-cli` owns argument parsing and terminal/NDJSON presentation.
- `mue-ffi` owns the C boundary. Keep its handles opaque and its buffer ownership
  documented. Public hosts share the same core.

## Contracts

- Validate outside data and bound queues, frames, output, and stored history.
- Preserve recorded results. Replay ambiguous calls only under an explicit
  idempotency contract.
- Keep session formats and the C ABI versioned. Add tests and migration
  documentation when a public contract changes.
- Keep model credentials out of configuration snapshots and diagnostics.
- Treat existing source and reports as user work; investigate before replacing them.

## Verification

Run `cargo fmt --all -- --check`,
`cargo clippy --workspace --all-targets --locked -- -D warnings`, and the tests
appropriate to the changed path. Build with
`cargo build --workspace --release --locked`, then exercise that binary.
`python scripts/verify.py` tests the executable and C library against a local
provider. `python tests/tla/check.py` checks the recovery model and its mutants.

Use deterministic fixtures for tests. Live model evaluations belong in the
benchmark workflow, with explicit credentials and bounded workloads.
Keep the measured executable's hash and workload configuration in reports.
Distinguish cross-target compilation from native execution on that platform.
The native three-OS CI workflow lives at `../.github/workflows/mue-desktop.yml`.
