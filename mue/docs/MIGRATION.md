# Migration to μe

- The primary executable is `mue`; `ce` remains a compatibility entry point.
- Rust packages are `mue-core`, `mue-runtime`, `mue-cli`, and `mue-ffi`.
- The native library is `mue_ffi.dll`, `libmue_ffi.so`, or `libmue_ffi.dylib`.
  It retains ABI-1 `ce_*` exports and adds matching `mue_*` exports.
- New hosts include `mue.h`; `ce.h` remains available for existing hosts.
- `MUE_*` configuration has priority over corresponding `CE_*` aliases.
  Explicit CLI arguments have priority over both.
- New sessions use the platform state directory under `mue/sessions`.
  Open an old checkpoint using `--session-file`, or select its old directory
  using `--state-dir`. Files are not moved or rewritten just by the rename.
- Agent snapshot versions 1, 2, and 3 are readable. The C engine ABI remains 1.

The supervisor's run storage and Flow programs have their own version numbers.
An unsupported future format is rejected without overwriting it.

Version 0.2 uses control state/database version 2 and Flow language version 1.
Version-1 run state migrates on reopen. Missing old effect dispatch markers are
interpreted conservatively. Agent snapshot versions remain 1/2.

Version 0.3 writes engine snapshot **3**, control state/database **3**, and Flow
language **1**. Versions 1/2 migrate without discarding messages, completed
effects, ownership, or global usage. Older writers reject the new database
version. Engine/control C ABIs remain 1, with additive JSON operations.

Retry counts/deadlines, soft step extensions, configured provider parameters,
swarm finishing policy, and acceptance contracts are now durable. Legacy
supervisor retry bookkeeping is imported into the engine on reopen. Tool
documentation and optional argument additions are compatible; required
arguments, write flags, and replay semantics must still match.

Read [recovery](RECOVERY.md) for configurable delays and budget-preserving
resume, and [acceptance](ACCEPTANCE.md) for the new native tools and result gates.
