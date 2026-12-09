# Durable runs

The supervisor and single-agent engine have separate state. `mue-control`
contains deterministic decisions; `mue-runtime::RunStore` owns persistence.

`RunStore::open` acquires an OS-backed exclusive writer lock and starts one
bounded database worker. SQLite is bundled into the native library. Each commit
atomically saves the control checkpoint, changed agent snapshots, durable
events, effect records, and extension state. The expected checkpoint revision
rejects stale writers. Event sequence numbers must be contiguous.

An effect's identity, owner, generation, request and replay contract are
immutable. Once its result is recorded it cannot be replaced. Uncertain
external effects remain distinct from completed effects.

`RunStore::inspect` takes a consistent read-only transaction while a supervisor
is active. Snapshots retain the existing engine format and remain
credential-free. The database format is version 3; version-1/2 state migrates and unknown future versions
are rejected.

Dispatch markers distinguish queued work from potentially dispatched work.
Legacy effects default to potentially dispatched. Changed engine checkpoints
are saved by local revision; identical control snapshots and transient text
deltas do not force database writes.

The aggregate persisted agent-history limit is 64 MiB. Records are bounded to
16 MiB and the database worker queue to 16 requests. Control events and model
reservations have independent run-wide limits.
