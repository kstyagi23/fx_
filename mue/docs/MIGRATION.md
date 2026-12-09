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
- Agent snapshot versions 1 and 2 remain readable. The C engine ABI remains 1.

The supervisor's run storage and Flow programs have their own version numbers.
An unsupported future format is rejected without overwriting it.

Version 0.2 uses control state/database version 2 and Flow language version 1.
Version-1 run state migrates on reopen. Missing old effect dispatch markers are
interpreted conservatively. Agent snapshot versions remain 1/2.
