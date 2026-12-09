# μe verification

The pre-migration engine passed 41 Rust tests on this Windows x64 device on
December 9, 2026. The baseline is preserved in Git commit `268d642`.

## Milestone 1: native μe identity

Executed on Windows x64 on December 9, 2026:

- Formatting and Clippy with warnings denied: passed.
- Rust tests: 42 passed.
- Release build and `mue --version`: passed.
- Executable/C integration checks: 22 passed.
- TLA+ recovery model: correct case passed and both defects detected.
- Release executable SHA-256:
  `2a92b06bf50722370abcbb0a0f5582e3382ac7232dd18ac3af7b6c059905c91d`.

## Milestone 2: durable coordination substrate

Formatting, warning-free Clippy, 46 Rust tests, release build, and executable
version smoke check passed on Windows x64. New tests cover exclusive ownership,
atomic rollback, revision conflicts, preservation of recorded effects, reopening
pending work, and conservative model-budget accounting.

## Milestone 3: four-level supervised execution

Formatting, warning-free Clippy, 50 Rust tests, release build, and 24
executable/C checks passed on Windows x64. The actual release executable
completed a root/child/grandchild/great-grandchild task with one model slot,
rejected level five, and recovered its accepted input after hard termination.
Runtime checks also cover parked joins, task-transfer depth preservation, and
conservative accounting across pause/resume.

## Milestone 4: native Flow interpreter

Formatting, warning-free Clippy, 54 Rust tests, release build, and 25
executable/C checks passed on Windows x64. Flow checks cover event deduplication,
already-satisfied state conditions, persisted timers/instruction pointers,
syntax/fuel bounds, reserved event namespaces, and frozen delegation scope.
The release executable ran a native file check and invoked a deferred finisher
with exactly two model requests total (root plus finisher).

## Milestone 5: verified Git workflows

Formatting, warning-free Clippy, 57 Rust tests, release build, and 26
executable/C checks passed on Windows x64. Native Git tests exercise actual
worktrees and local bare remotes, stale snapshots/evidence, failed checks,
idempotent commits, and a lost push acknowledgment.

The executable scenario parks a worker at a milestone, invokes a commit
reviewer, commits, verifies the exact candidate, and invokes a deferred
finisher. A hard termination during that finisher recovers and publishes one
new commit. The remote stays unchanged until verification/finalization.

Release validation uses:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --workspace --release --locked
python scripts/verify.py
python tests/tla/check.py --download
```

The executable/C integration suite uses local scripted providers and checks
streaming, reasoning replay, file effects, exclusive ownership, process
cleanup, recovery, and context compaction.

The abstract recovery model and its planted defects are covered by the TLA+
checker. These checks establish recovery-policy behavior, not model quality.

Native platform execution is distinguished from target compilation. The CI
matrix is at `../../../.github/workflows/mue-desktop.yml`.
