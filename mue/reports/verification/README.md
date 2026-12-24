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

## Milestone 6: μe 0.2.0 product and host interfaces

Executed on Windows x64:

- Formatting and warning-free Clippy: passed.
- Rust tests: **63 passed**.
- Release executable/C-library checks: **29 passed**.
- Two correct TLA+ models passed; all six planted defects produced their
  expected counterexamples.
- Detached startup, acknowledged pause/resume, interactive swarm toggling,
  conversation carry-over, and the pure C control API were exercised.
- Nine bounded native benchmark trials passed. See
  [the measured release report](../native-0.2.0/README.md).

The Windows detached launcher explicitly isolates inherited standard handles,
so capture pipes close when the launcher exits instead of waiting for the
background run. Live control/watch uses bounded authenticated loopback
connections. Transient text output does not force durable checkpoint writes.

Linux x64, macOS ARM64, and macOS x64 passed workspace/all-target cross checks,
including their C dependencies, with the local Zig 0.14.1 compiler. Those are
compilation checks; native execution here was Windows x64. Native three-OS
execution remains represented by the CI matrix, not by these local results.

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

## Version 0.3: recovery, completion and native verification

Executed on Windows x64:

- Formatting and warning-free Clippy passed.
- **77 Rust tests passed**, including persisted retry deadlines, overlong
  checkpoint repair, turn continuation without replaying writes, explicit
  budget increases on resume, finalization reservations, exact arithmetic,
  artifact repair, and quoted Windows commands.
- **32 release executable/C checks passed**, including the formerly broken
  `python -c` commands, custom parameter forwarding, reserved-field rejection,
  native calculation, and searching a single file.
- Both correct TLA+ models passed and all six planted defects were detected.
- Linux x64 and macOS ARM64/x64 workspace/all-target compilation checks passed.
  Native execution in this session was Windows.
- Executable SHA-256:
  `a2552329cab4ec336021a025836668423493a6fdf312df3d883c586c876de67f`.

The new engine/control/database formats are version 3, with version-1/2
migration. Engine/control C ABIs remain 1. See [recovery](../../docs/RECOVERY.md)
and [acceptance contracts](../../docs/ACCEPTANCE.md).

## Initial Agent Skills and MCP clients

Executed on Windows x64 on December 10, 2026, using Rust 1.97.1:

- Formatting and warning-free workspace/all-target Clippy passed.
- **90 Rust tests passed**, including progressive skill loading, scoped resource
  reads, project opt-outs, MCP discovery/dispatch, deadlines, output bounds, and
  source-binding compatibility.
- **42 release executable/C checks passed** against local scripted providers and
  stdio/HTTP MCP servers. Checks include credential handling, real interrupted-
  session recovery without repeating a completed MCP call, expired-session
  non-replay, cancellation, changed-manifest/workspace rejection, and the
  packaged stdio example's Windows path expansion.
- `cargo build --workspace --release --locked` passed, and that executable was
  used by `python scripts/verify.py`.
- Executable SHA-256:
  `672aec13883d194e517ae95d1554537b72b516b2b50dc0a17cd9a38064e1edba`.

This was native Windows execution, not a new native Linux/macOS evaluation or
a live-model quality benchmark. Engine/control C ABIs remain 1 and saved
engine/control/database formats remain 3. Extension scope and remaining work
are documented in [SKILLS_MCP.md](../../docs/SKILLS_MCP.md).

## Native Ollama and small models

Executed on Windows x64 on December 22, 2026, using Rust 1.97.1:

- `cargo fmt --all -- --check` and workspace/all-target Clippy with warnings
  denied passed. **117 Rust tests passed**. They include checks that the
  compact contract round-trips and that oversized tool receipts retain
  the status and bounded error details.
- `cargo build --workspace --release --locked` and the version smoke check
  passed: `mue 0.3.0 (native Rust, ABI 1)`.
- **56 executable/C integration checks passed** with `python scripts/verify.py`.
  Coverage includes streamed Ollama calls and interrupted responses, context
  recovery, restart with narrower saved permissions, read-only supervision and
  verification of the [invoice example](../../usage.md#check-a-local-models-work).
  The invoice tests reject a wrong total, a string in place of a number,
  extra fields and changed source bytes even when the provider reports success.
  When `task_check` is withheld, neither the initial contract nor the
  correction message asks the model to call it.
- **Nine offline evaluator tests passed** with `python scripts/test_slm_benchmark.py`.
  These check workload hashes, catalog permissions, tool order, exact
  calculator results, answer format, files and the final invoice receipt.
  They regrade the published 4K comparisons and the two supervised invoice
  reports using their saved evidence.
- TLC 1.8.0 accepted both abstract models and detected all six planted
  defects. [Model-check output](../slm-lfm3/model-check.json).
- The release passed all nine scripted-provider process measurements and a
  second set of nine after the live tests. The
  [local LFM3-1.7B evaluation](../slm-lfm3/README.md) separately records live
  scores, failed cases, timing, tool permissions and the original baseline.
- Release SHA-256: `mue.exe`
  `a6214ed3d31525000711a950acf467c0db4253959fd59f89cecea758d31c4d33`;
  `mue_ffi.dll`
  `3cb80839c5470d4c16a244c67ad9053ffb00f1a11b635173cf0308a6e9d23a8c`.

From the same Windows host, `cargo check --workspace --all-targets --locked
--offline` passed for `x86_64-unknown-linux-gnu`, `aarch64-apple-darwin` and
`x86_64-apple-darwin`, using Zig 0.14.1 for the C dependencies. These checks
cover cross-target compilation only. Native tests on those platforms run in
the [CI matrix](../../../.github/workflows/mue-desktop.yml).
The [migration notes](../../docs/MIGRATION.md#native-ollama-and-small-model-settings)
describe the additive settings and the unchanged snapshot and C ABI versions.

## Larger inputs, checked deliveries and required workflows

Executed December 23, 2026, on Windows x64 with Rust 1.97.1. `mue` and
`ce` report `mue 0.3.0 (native Rust, ABI 1)`. Use the file hashes to
distinguish this package from previous builds of 0.3.0.

| Windows build artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `mue.exe` | 19,041,792 | `cc19f1c88e9835852c9f76958c399f3624835bdec28a5f48c23e951ffde1586b` |
| `ce.exe` | 19,042,304 | `7e915d4aee9d3a8deac3c77f7ee14356963f3af27b88f638f81ef64301fede3b` |
| `mue_ffi.dll` | 1,931,264 | `d72eae3f2d66cb8c05745fe52dd8513d8f0efafc206dffba9706e39d0fe45c94` |
| `mue_ffi.dll.lib` | 4,936 | `40619b1fcea939267aa2e3a6afb6fb0f25288de9d44418f28bba4099b015b8eb` |

- Formatting, Clippy with warnings denied, **149 Rust tests**, the locked
  release build and **78 executable/C checks** passed. Scenarios include
  large stdin prompts, bounded retrieval and reopen, reply correction across
  restart, duplicate fields, numeric precision, pinned table calculations,
  mismatched sources, conflicting duplicates and required workflow controls.
  A scripted Ollama server also received the project guide exactly once in
  the system message. The benchmark retained a digest instead of the
  instructions and workspace path.
  The calculator reproduced all six reference results in the four
  formula examples, including source hashes and exact fractions. A separate
  check compared 32 subsets of signed decimal adjustments, each represented
  as both CSV and JSON. All 64 direct calls agreed with Python `Decimal`
  after filtering, deduplication and one final rounding step. These calls
  check the native tool with a supplied expression. The
  [model trials](../slm-wide/README.md#explicit-calculator-formulas) also
  require the agent to select and use it at the requested point.
  At both retrieval limits (4 MiB and 100,000 lines), the CLI preserved a
  multibyte match on the final line and followed its ID to the first line.
  One extra byte or line stopped the request before model dispatch.
  The [stricter ledger check](../../examples/slm/check-net.json) rejected
  the actual incomplete ID list from a live trial, even with the right
  net amount. A control using the original amount-only calculation and
  field names accepted that same file. Changing an excluded source row
  invalidated all three pinned views. With the new source explicitly
  pinned, an extra zero-value sale and an ID shared by a sale and a refund
  each failed the checks despite leaving the net unchanged.
  In a temporary Git repository, the candidate passed the pinned suite,
  a required approval then failed, and the native publication tool rejected
  the push. The local bare remote stayed at its original commit. The
  separate successful recovery test still published exactly one new commit.
- TLC 1.8.0 accepted three abstract models and detected all eight planted
  defects. [Output and counterexamples](../slm-wide/final-model-check.json).
  The third model covers one required reporting workflow, a separate
  artifact check and a potential replacement reporter. It checks delivery
  safety; it does not establish eventual progress or model accuracy.
- Workspace/all-target `cargo check --locked --offline` passed for Linux
  x64, macOS ARM64 and macOS x64 with Zig 0.14.1 for C dependencies.
  Native execution here was Windows x64. No native Linux or macOS result
  is inferred from cross-target compilation.
- **C callers on Windows x64.** Zig 0.14.1 `cc` diagnosed two incompatible
  pointers in the original `bridge.c` from the [C API fixtures](../../scripts/slm_tasks.py).
  It compiled the corrected reference, the legacy adapter and the ported
  reference using `-target x86_64-windows-msvc -std=c11 -ffreestanding
  -Wall -Werror -Iinclude -c`. We linked those objects with the release
  `mue_ffi.dll.lib` using `lld-link`. Calls through all four interfaces
  (engine, controller, legacy adapter and ported adapter) returned the same
  status and borrowed bytes as direct DLL calls for valid handles and
  invalid configurations. Snapshot operations on valid handles succeeded.
  Only the fixed reference sources were compiled. The model trials grade
  proposed files against those sources.
- The [capability report](../slm-wide/README.md) separates local LFM3
  quality from runtime correctness. **Nine original evaluator tests and
  52 extended evaluator tests passed.** The checks cover
  fixed inputs, completed calls, file contents, calculation results, usage
  counters, runner settings, source lines and independently graded answers.
  They also replay saved SQL on 128 additional inputs per schema, compare
  the schedule with all 720 permutations and check each page of a required
  readback against the bytes of the final file. The extended catalog has
  40 short-task reports (527 trials), 29 context reports (203), 55
  supervised reports (298), eight invoice reports (32) and 14 additional
  controls. Repeated configurations and overlapping suites remain separate.
- Four packaging tests exercised fresh output paths, both manifests,
  changed and unlisted files, private report fields, missing C declarations
  and broken links.
  Even with an updated outer digest, changed contents failed comparison
  with the checkout before the verifier ran any extracted code. See
  [packaging and verification](../../usage.md#package-a-native-build).

**Why there are two recent build IDs.** After the first six reserved tasks
on `b51cd8aa`, a [scripted provider](../slm-wide/release-flow-probe.json)
cancelled a required ledger program before activation. The run then
accepted an incorrect duplicate proposal. The
[same scenario on `cc19f1c8`](../slm-wide/final-flow-probe.json) rejected
cancellation and installation of a second reporter, permitted cancellation
of an optional timer and rejected the wrong proposal even after the file
passed its shape check. The patch also treats saved disabled or cancelled
required programs as failures and blocks native publication after a required
failure. [Migration notes](../../docs/MIGRATION.md#required-workflows).
Prior scores remain attributed to the binary that produced them.

The [scripted process measurements](../slm-wide/final-process.json) and
[repeat](../slm-wide/final-process-repeat.json) each use seven `--version`
launches and three repetitions each of solo, swarm and 64 two-second timers.
All nine trials passed twice with one, eleven and one local fixture requests
respectively.

| `cc19f1c8` | Median launch | Median solo | Median swarm | Median timers | Largest sampled working set |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 34.18 ms | 55.60 ms | 118.17 ms | 2.39 s | 12.98 MiB |
| Repeat | 17.55 ms | 36.51 ms | 53.53 ms | 2.21 s | 12.83 MiB |

The [pre-patch measurements](../slm-wide/release-process.json) and their
[repeat](../slm-wide/release-process-repeat.json) are separate. Load from
concurrent local inference can affect the timings. The 20 ms sampling
interval can miss brief peaks; CPU counters have limited resolution.

To repeat the offline work on a trusted checkout, run the
[development checks](../../README.md#development), followed by these
commands with fresh output paths:

```sh
python scripts/measure.py --output work/process.json
python scripts/package.py --output artifacts/local-check
python scripts/verify_package.py --output artifacts/local-check
```

The archive verifier checks the payload against the native build and
checkout before launching either executable. It resolves all 18 exported
C functions, checks the three ABI versions, validates four Flow examples
and reruns the two evaluator suites using the extracted files.

## File write permissions

The Windows x64 build **`e07b6d68`** adds the repeatable
[`--write-path` option](../../usage.md#limit-writes-to-named-files).
The [earlier build](#larger-inputs-checked-deliveries-and-required-workflows)
and its package were preserved. Its ZIP matched SHA-256
`70c82d5141d4ee250e3b5b652228b9c3973db9f1ebea15251aa1a4ac3392ffa2` and
all 256 payload files matched its manifest.

| Windows build artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `mue.exe` | 19,074,560 | `e07b6d6827be184f0918a9cf66ecf2d9b12bc8360edddaf82da8205626be278d` |
| `ce.exe` | 19,074,560 | `4ada3341bf70041df1bcb9797d23fbb9ad5f016832931ba9926f102136ae6eb9` |
| `mue_ffi.dll` | 1,931,264 | `d72eae3f2d66cb8c05745fe52dd8513d8f0efafc206dffba9706e39d0fe45c94` |
| `mue_ffi.dll.lib` | 4,936 | `40619b1fcea939267aa2e3a6afb6fb0f25288de9d44418f28bba4099b015b8eb` |

Both executables report `mue 0.3.0 (native Rust, ABI 1)`. The library and
import library matched the earlier package byte for byte.

- With Rust 1.97.1, formatting, Clippy with warnings denied, **154 Rust
  tests**, the locked release build and **85 executable/C checks** passed.
  The three native file writers accepted a permitted nested UTF-8 filename
  and refused other names. A scripted Ollama request tried two writes at
  once. The first was refused, the second succeeded and the source stayed
  intact. The saved session accepted the same list in a different order.
  Changing the folder, adding a file, removing a file or omitting the list
  failed before the next model request.
- An NDJSON worker rejected a parent junction created after startup. A
  supervised run refused a writable child, permitted one native Flow write,
  blocked another and failed the required assertion. A separate run kept
  the grant through a correction that hid all model tools. Resuming with
  the same grant kept the recorded result without another model request.
  These are native tool checks in private directories. Another process
  can change a path between inspection and replacement.
- The [ledger example](../../usage.md#check-a-ledger-with-a-required-workflow)
  rejected null and empty values during verification. A scripted provider
  submitted an empty ID, received the failed assertion and repaired it with
  the same file permission. The required program ran once, read the corrected
  hash, counted three paid copies of `0042` and reported 700 cents. A space,
  an ID paid once and a repeated void ID passed the additional assertion
  but failed the program. In the [32- and 128-row pairs](../slm-wide/README.md#larger-ledgers)
  swapping each pair's proposals kept the correct net but failed the count.
  A separate direct check of the native calculator reproduced the sales and
  refund subtotals on all eight inputs, with the expected source hashes.
- The [TLC repeat](../slm-wide/scoped-model-check.json) accepted the three
  existing abstract models and detected all eight planted defects. File
  permissions are covered by the executable and Rust tests.
- Cross-target `cargo check --workspace --all-targets --locked --offline`
  passed for `x86_64-unknown-linux-gnu`, `aarch64-apple-darwin` and
  `x86_64-apple-darwin`. The Zig 0.14.1 wrappers select `x86_64-linux-gnu`,
  `aarch64-macos` and `x86_64-macos` respectively. `CRATE_CC_NO_DEFAULTS=1`
  prevented the C build helper from adding a second incompatible target
  argument. Only Windows x64 ran natively here.

### Live results and offline checks on the Windows build

The [capability report](../slm-wide/README.md#checks-on-the-windows-build)
records the LFM3 trials on `e07b6d68`. All four native artifacts from the
locked release rebuild matched the preserved files in the table above.
We checked Ollama's runner allocation after live evaluation: 4,096 tokens.

- **Nine original and 79 extended evaluator tests passed.** The
  [extended catalog](../../scripts/slm_reports.py) contains 215 reports:
  48 short-task runs (636 trials), 35 context runs (245), 16 lookup runs
  (128), 89 supervised runs (406), ten invoice runs (40) and 17 additional
  controls. The 198 scored reports contain 1,455 trial records across
  builds. Of those, 66 reports and 395 trials used `e07b6d68`. Repeated
  prompts and overlapping suites have separate scores.
- In [26 supervised reports with file restrictions](../slm-wide/README.md#restricting-writes-on-the-same-build),
  80 trials were writable and two were read-only. We checked the grants on
  408 root requests in the writable trials, including five interrupted
  requests. All eight child requests lacked write access. The 83 successful
  writes and two edits used listed paths. The host refused all seven
  attempts to write public headers. No unrelated file changed. The four
  [restricted invoice trials](../slm-wide/scoped-invoice.json) separately
  recorded 18 requests, four writes to `invoice.json` and four verified files.
- The [lookup checks](../slm-wide/README.md#query-expansion-and-citations)
  cover 318 CLI invocations, 206 model requests and 124 excerpts. The
  evaluator reconstructs each request from the question, schema and
  generated terms. It checks the prompt hash and each excerpt against the
  pinned input. All 30 cited lines supplied the recorded crate number.
  Eight of those citations selected the wrong item or a record for an
  absent one. A valid source reference alone cannot establish relevance.

### Process measurements and package checks

Both [the first measurement](../slm-wide/scoped-process.json) and
[the repeat](../slm-wide/scoped-process-repeat.json) passed all nine
trials. Each used seven `--version` launches and three repetitions of
each workload. Observed and reported request counts agreed: one for solo,
eleven for swarm and one for the 64 two-second timers.

| `e07b6d68` | Median launch | Median solo | Median swarm | Median timers | Largest sampled working set |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 28.97 ms | 63.94 ms | 110.36 ms | 2.33 s | 13.03 MiB |
| Repeat | 19.69 ms | 34.88 ms | 54.47 ms | 2.22 s | 12.82 MiB |

Median sampled CPU time for solo, swarm and timers was 15.625, 78.125
and 187.5 ms in the first set and 15.625, 15.625 and 93.75 ms in the
repeat. In the timer runs the CPU counter advanced by 0–31.25 ms between
300 and 1,800 ms. These are CLI measurements with scripted providers.
They exclude Ollama and model weights. A 20 ms sampling interval can miss
short peaks, and the CPU counters have limited resolution.

**Four packaging tests passed.** The [Windows package check](../../usage.md#package-a-native-build)
compares all 328 payload files and both manifests with the trusted build
and checkout before running any extracted code. It scans the selected
model reports for private fields and local paths, checks internal links,
tests allowed and refused writes through both executables, resolves all
18 C functions, checks the three ABI versions and validates four Flow
programs. The two evaluator suites run again from the extracted archive.
The adjacent `manifest.json` records the ZIP's size and SHA-256.
