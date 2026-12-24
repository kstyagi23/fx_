# Local LFM3-1.7B evaluation

Windows x64 · December 22, 2026 · Ollama 0.40.25 · `lfm3:latest`, Q4_K_M

This evaluation uses the installed model on an NVIDIA GeForce RTX 4050
Laptop GPU (6,141 MiB). Each score describes a particular executable,
generation seed, tool selection and context allocation. These are short,
synthetic tasks; they do not establish general coding or research quality.

## Results

**At 4,096 tokens, the original release passed 8/19 and 9/19. The new
`--ollama lfm3:latest --slm` configuration passed 17/19 on both seeds.**
The main comparison is between the original executable (`672aec13`) and
the packaged build (`a6214ed3`). The earlier comparison build (`13582834`)
also has the new tool permissions. Its supervised contract feedback differs.
The comparison grants both builds the same seven tools and the same step,
retry and output budgets. It changes both the harness and model settings.
The [read-only runs](#follow-up-and-default-permissions) measure the CLI's
actual default tool selection separately. The [invoice example](#supervised-invoice)
uses a separate supervised run with host verification.

| Release and runner | Seed | Development | Transfer | Total | Median ms | Total s | Requests | Tool calls (errors) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Original `/v1`, 4K](baseline-4k.json) | 42 | 5/11 | 3/8 | 8/19 | 10,547 | 232.05 | 65 | 49 (11) |
| [Packaged SLM, 4K](package-slm-4k.json) | 42 | 11/11 | 6/8 | 17/19 | 1,437 | 44.09 | 57 | 38 (3) |
| [Original `/v1`, 4K](baseline-4k-seed17.json) | 17 | 5/11 | 4/8 | 9/19 | 10,625 | 234.69 | 68 | 50 (12) |
| [Packaged SLM, 4K](package-slm-4k-seed17.json) | 17 | 11/11 | 6/8 | 17/19 | 1,453 | 44.39 | 57 | 38 (2) |
| [Packaged SLM, 16K](package-slm-16k.json) | 42 | 11/11 | 6/8 | 17/19 | 1,907 | 51.28 | 56 | 37 (2) |

Timings include process startup, tool execution, checkpoint I/O and local
inference for **all** cases, including failures. They exclude suite warm-up.
For the seven cases both builds passed at 4K, median latency went from
5,641 to 1,453 ms (seed 42) and 4,828 to 1,453 ms (seed 17). All 19 cases
finished faster at 4K on both seeds. Total elapsed time fell by about 81%
on each seed. These are single runs per case, executable, setting and
seed; cache state and other local activity can affect the timings.

| Accepted usage, 19 cases | Input tokens | Output tokens | Failed compactions |
| --- | ---: | ---: | ---: |
| Original 4K, seed 42 | 65,670 | 7,579 | 4 |
| Packaged SLM 4K, seed 42 | 54,995 | 1,358 | 0 |
| Original 4K, seed 17 | 67,877 | 8,287 | 5 |
| Packaged SLM 4K, seed 17 | 55,039 | 1,344 | 0 |
| Packaged SLM 16K, seed 42 | 53,788 | 1,332 | 0 |

Usage sums the completed turn or, on error, the last saved counters. Failed
generations can consume additional tokens that never reach those counters.
Two tool errors in each packaged run were **required** missing-file reads.
The 4K seed-42 run also tried a glob without a pattern.

Ten previously failing cases passed on both seeds: following a file
reference, both missing-file fallbacks, previewing a large file and all six
calculator tasks. All six main file deliverables passed. Two exact-output
regressions remain: `route` found `RP72Z` but added a sentence and Markdown;
`literal` pretty-printed the requested compact JSON. The original passed
`route` on both seeds and `literal` on seed 17. The SLM runs failed both at
both context sizes tested.

### Which changes helped?

These controls use the **same comparison build** (`13582834`), seed 42 and all 19 cases. The
4K runs reserve 1,024 tokens for generation. At 16K the ordinary preset
reserves 4,096 and the SLM preset reserves 2,048. “Default” leaves thinking
to the server; this model enables it by default.

| API, preset, context | Thinking | Passed | Median ms | Requests | Tool calls (errors) | Accepted input / output tokens | Failed compactions |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Compatible, ordinary, 4K](final-compat-4k.json) | Default | 14/19 | 10,266 | 67 | 49 (3) | 70,442 / 6,429 | 4 |
| [Native, ordinary, 4K](final-native-4k.json) | Default | 13/19 | 8,313 | 64 | 46 (2) | 65,264 / 6,819 | 5 |
| [Native, ordinary, 4K](final-native-4k-no-thinking.json) | Off | 11/19 | 3,000 | 73 | 56 (16) | 78,181 / 2,083 | 0 |
| [Native, SLM, 4K](final-slm-4k-thinking.json) | On | 16/19 | 9,672 | 72 | 53 (2) | 79,398 / 8,537 | 0 |
| [Native, SLM, 4K](final-slm-4k.json) | Off | 17/19 | 1,437 | 57 | 38 (2) | 55,105 / 1,383 | 0 |
| [Native, ordinary, 16K](final-native-16k.json) | Default | 17/19 | 9,891 | 75 | 56 (1) | 90,681 / 7,698 | 0 |
| [Native, SLM, 16K](final-slm-16k.json) | Off | 17/19 | 1,766 | 56 | 37 (2) | 53,788 / 1,332 | 0 |

- With the original `/v1` flags, the shared tool and runtime changes alone
  improved the score from 8 to 14. The median remained above ten seconds.
- Disabling thinking shortened responses. Without the SLM instructions and
  tool schema, two CSV tasks exhausted their steps, five replies included
  extra formatting or prose and one request returned an HTTP error. The
  comparison isolates the preset as a group; individual prompt, schema and
  compaction effects can interact.
- Turning thinking back on in SLM mode fixed both exact-output failures.
  It also skipped the required missing-file reads in both fallback cases
  and skipped the calculator in `balance`. One checkpoint in `mean` kept the
  complete visible record locally. That case used four model requests and
  three tool calls: a glob, a read and a calculation.
- At 16K both native modes reached 17/19 with different misses. The ordinary
  mode skipped both missing-file reads. The shorter 4K allocation achieved
  the same SLM score on these small inputs. Window switches incurred up to
  11.6 seconds of warm-up in this comparison, excluded from the medians.

The [4K seed-17 repeat](final-slm-4k-seed17.json) of the comparison build
also scored 17/19 (median 1,469 ms). Scores and failed cases matched the
packaged build in all three SLM configurations. Some calls and replies
changed between measurements even with the same requested seed.

### Follow-up and default permissions

| Suite | Seed | Passed | Total s | Unexpected write attempts |
| --- | ---: | ---: | ---: | ---: |
| [Original extra, 4K](baseline-extra-4k.json) | 42 | 1/6 | 88.10 | 0 |
| [Packaged SLM extra, 4K](package-extra-4k.json) | 42 | 3/6 | 18.77 | 1 rejected |
| [Original extra, 4K](baseline-extra-4k-seed17.json) | 17 | 1/6 | 97.14 | 0 |
| [Packaged SLM extra, 4K](package-extra-4k-seed17.json) | 17 | 3/6 | 17.61 | 1 rejected |
| [Packaged SLM extra, 16K](package-extra-16k.json) | 42 | 3/6 | 19.63 | 1 rejected |
| [Packaged read-only, 4K](package-readonly-4k.json) | 42 | 14/17 | 29.09 | 0 |
| [Packaged read-only, 16K](package-readonly-16k.json) | 42 | 14/17 | 32.88 | 0 |

The SLM runs passed `sequential`, `untrusted_note` and `duplicate_setting`.
The remaining three follow-up cases show why checking the trace matters:

- `scoped` used `.` instead of `specs` for `glob_files`. With writes explicitly
  granted it also tried to replace a line with itself. `edit_no_change`
  rejected the edit. The read-only runs still used the wrong search root.
- `long_line` found `Z5N4` but included prose. Both read-only runs returned
  the exact code.
- `surcharge` wrote and reopened the correct `{"due":30.59}` object. The last
  calculator result was `30.5945`. The grader requires the rounding step to
  come from the calculator too.

The default CLI runs missed `literal`, `route` and `scoped`. There were no
out-of-scope file content changes in the main, follow-up or read-only SLM runs.
For unattended use, keep the tool set narrow, validate exact responses in
the caller and pin [acceptance checks](../../docs/ACCEPTANCE.md) for artifacts.

The earlier comparison build had the same failures in all five runs:
extra at [4K seed 42](final-extra-4k.json), [4K seed 17](final-extra-4k-seed17.json)
and [16K](final-extra-16k.json), and read-only at [4K](final-readonly-4k.json)
and [16K](final-readonly-16k.json).

### Supervised invoice

The [invoice example](../../usage.md#check-a-local-models-work) asks the
model to sum three charges, apply a 5.5% fee, round once and write a JSON
file. A [pinned contract](../../examples/slm/check-invoice.json) checks the
source bytes, requires the parsed JSON object to have a single positive
numeric `due` field and recomputes the total as an exact fraction.
The expected result is `5097/100`, or
`50.97`. The contract permits one repair. The host checks the final files
even when the model skips `task_check`.

The following exploratory runs used the comparison build, seeds 42 and
17 at both 4K and 16K. Each counted a successful process, a completed run,
a final `verified` receipt, the correct invoice, unchanged source, no extra
files and the requested runner allocation. Exact reply text and tool
order were separate observations.

| Tool selection and request | Correct files | Completed and verified | Tool errors | Reply exactly `verified` |
| --- | ---: | ---: | ---: | ---: |
| [Read, calculate, write and check](invoice-runs.json) | 4/4 | 2/4 | 8 | 0/4 |
| [Remove `read_file`, same request](invoice-narrow.json) | 4/4 | 4/4 | 0 | 0/4 |
| [Also name the calculator arguments](invoice-explicit.json) | 4/4 | 4/4 | 0 | 0/4 |

In the first group, one run paused at eight steps after a successful
`task_check`. Another failed during compaction even though its final file
passed verification. In the second group, one calculation stopped at the
subtotal. Naming `path` and `expression` gave four correct source-backed
calculations, each followed by a write and a successful check. Those four
replies still included prose or returned the invoice itself.

For a direct comparison, the [supervised evaluator](../../scripts/benchmark_slm_invoice.py)
uses that three-tool prompt with the last sentence changed to “Return just
the value of its status field.” Both builds received the same input and
contract, contexts, seeds and step budgets. The script uses a temporary
`--run-file` to inspect the completed calls before deleting the workspace.
The guide uses `--ephemeral`. The stricter grader requires **all** of:

- A successful process, a completed run and a verified final receipt with
  hashes matching the actual source and output.
- An unchanged source, exactly one numeric `due` field with the independently
  computed amount, no unrelated writes and the requested runner window.
- A successful calculation from the pinned source, then a write and a
  successful `task_check` covering the final invoice bytes.
- The literal reply `verified` after trimming outer whitespace.

| Executable | Files | Completed and verified | Ordered tools | Exact reply | All checks | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Comparison](invoice-status.json) | 3/4 | 2/4 | 2/4 | 0/4 | 0/4 | 45,711 |
| [Packaged](package-invoice.json) | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 3,547 |

Both 4K comparison runs failed during compaction. One had already written
the correct file. In the packaged build the host's contract message takes
666 UTF-8 bytes, down from 929, and the instructions tell the model when to
check its work. The system message went from 420 to 393 bytes. The saved
contract and its digest are unchanged. All four
packaged trials called `calculate`, `write_file`, then `task_check` **twice**.
Each took five model requests, with no tool errors, repairs or compactions.
Accepted output fell from 5,876 to 444 tokens across the four runs.

Two [separate 16K trials](package-invoice-checkout.json) included the
checkout's `AGENTS.md` in a temporary project. Both completed and verified
with one calculation, one write, one check and the exact status. The extra
workspace instructions change the prompt. These results are separate from
the isolated four-trial comparison.

These are repeated trials of one tuned example. We also tried a shorter
tool description and different completion guidance on the same prompt.
The [first compact debug build](invoice-compact-debug.json) completed and
verified 4/4. The [shorter wording](invoice-brief-debug.json) completed and
verified 1/4: the model sometimes called `task_check` before writing the
invoice. These two exploratory files use the earlier artifact grader.
We restored the earlier wording and kept the bounded fallback for
[oversized tool receipts](../../docs/ACCEPTANCE.md#user-pinned-acceptance-contracts).
Use the host's final receipt and file hashes for automation, regardless of
how the model phrases its answer.

### Executables and process measurements

Windows x64 release builds, Rust 1.97.1, SHA-256:

- Original `mue.exe`: `672aec13883d194e517ae95d1554537b72b516b2b50dc0a17cd9a38064e1edba`
- Comparison `mue.exe`: `1358283454a1ed89de769a83815c705adec0691129af480dbbea883370ec6b21`
- Packaged `mue.exe`: `a6214ed3d31525000711a950acf467c0db4253959fd59f89cecea758d31c4d33`
- Both new builds' `mue_ffi.dll`: `3cb80839c5470d4c16a244c67ad9053ffb00f1a11b635173cf0308a6e9d23a8c`

The [original](baseline-process.json) and [comparison](final-process.json)
executables each passed 9/9 scripted-provider trials using `scripts/measure.py`
from the repository.
This separate test uses standard supervised settings and measures only the
CLI process. It excludes Ollama, weights and GPU memory. Executable size
went from 18,432,512 to 18,603,008 bytes; median time for `--version` over
seven starts was 17.69 and 17.66 ms respectively.

| Workload | Requests | Original / comparison median wall ms | Median sampled peak RSS, MiB | Median sampled CPU ms |
| --- | ---: | ---: | ---: | ---: |
| Ephemeral solo | 1 | 35.45 / 36.03 | 7.38 / 9.85 | 31.25 / 0.00 |
| Four-level swarm | 11 | 55.80 / 53.38 | 10.56 / 10.93 | 15.63 / 31.25 |
| 64 dormant timers, durable | 1 | 2,209.15 / 2,199.81 | 12.57 / 12.72 | 62.50 / 125.00 |

The timers include a two-second wait. From 300 to 1,800 ms, median RSS was
12.38 / 12.49 MiB and CPU change was below the OS counter resolution in
all six trials. The CPU column uses the last cumulative process reading.
A zero means no measurable CPU increment before that sample. Sampling
every 20 ms can miss short peaks and the end of short runs. The process
data do not explain the large live latency change.

The [packaged build](package-process.json) also passed all nine trials. Its
executable was 18,626,560 bytes and median startup was 29.57 ms. Solo, swarm
and dormant medians were 64.73, 108.57 and 2,310.89 ms, with sampled peak
RSS of 6.50, 11.14 and 12.73 MiB. Median dormant RSS was 12.51 MiB and the
three idle CPU deltas were 31.25, 0 and 0 ms. This measurement overlapped
local model evaluation. The earlier process runs and these later samples
had different machine load.

After the live suites finished, we repeated the [original](baseline-process-repeat.json)
and [packaged](package-process-repeat.json) process measurements in sequence.
Each passed 9/9 again. Median startup was 19.65 / 17.73 ms. The following
medians use the same sampling interval and workloads as above:

| Workload | Original / packaged wall ms | Sampled peak RSS, MiB | Sampled CPU ms |
| --- | ---: | ---: | ---: |
| Ephemeral solo | 35.16 / 34.53 | 9.99 / 10.08 | 0 / 0 |
| Four-level swarm | 56.42 / 54.91 | 10.94 / 9.52 | 31.25 / 0 |
| 64 dormant timers, durable | 2,198.48 / 2,198.05 | 12.64 / 12.70 | 140.63 / 140.63 |

Median idle RSS was 12.41 / 12.55 MiB. No idle CPU change registered in
the six repeat trials.

## What broke

- **The default output reserve filled the runner.** The installed model
  advertised 262,144 tokens; `ollama ps` showed 4,096 allocated. With a
  4,096-token output reserve the original CLI rejected a 4,096-token context
  before its first request. The [original release](baseline-4k.json) gets a
  fair start here with `--max-output-tokens 1024`. New CLI sessions choose a
  reserve based on the window. Native `/api/chat` also asks the server for
  the requested allocation on each call.
- **The model asked the calculator for ordinary formulas.** The old evaluator
  treated `(2837 + 156) * 47` as one invalid number. The new parser translates
  arithmetic and column aggregates into bounded rational operations. File
  data stays data. The small-model tool schema shows a string expression and
  an optional path.
- **File discovery and overlong reads used up turns.** The original traces
  include requests to search `/`, missed fallbacks, and a large read followed
  by an unsuccessful summary. The preset explains workspace paths, directs
  the model to known files and limits tool pages. Scoped search results now
  reopen directly and long-line previews include the match.
- **Summarizing could cause another round of reads.** On a three-file probe
  a checkpoint contained all three serials, yet the model read the files
  again. Under pressure μe now folds identical adjacent log lines into a line
  and a repeat count if that keeps the tool exchanges in the window. In the
  probe this preserved the tool roles and let the model answer with exactly
  three reads, with thinking either enabled or disabled. Short visible records
  can also become a local checkpoint when reasoning fills the window. The
  original history and call identities stay intact.
  [Compaction policy](../../docs/COMPACTION.md).
- **Read-only prompts could still cause edits.** In the first release
  comparison, `scoped` made an unrequested `edit_file` call with identical
  old and new text. The workspace bytes matched the originals, but the tool
  had replaced the file. The CLI now gives `--slm` five read-only built-ins
  by default. `edit_file` also rejects identical replacements and ambiguous
  matches before writing. Explicit extensions and `--tools` can grant more
  capabilities; select only the tools the task needs.

## Method

The [evaluator](../../scripts/benchmark_slm.py) runs the `ask` executable
against loopback Ollama. Each case has a fresh temporary workspace and
session. An empty local `.env` shields compatibility runs from parent files,
and provider and proxy variables are removed from the child environment.
Only synthetic fixtures are used. Native `--ollama` also ignores provider
environment configuration. No shell, HTTP tool, skills, MCP or delegation
is available to the model in this benchmark.

`--suite all` is frozen at 11 development cases and eight transfer cases.
The [first small-model pass](first-pass-debug-4k.json) scored 11/11 and 6/8.
That was a debug build. We inspected the two transfer failures and tested
prompt and sampling alternatives afterward. Later runs on these eight cases
are repeat measurements. The [thinking experiment](thinking-debug-4k.json)
used the same debug executable and seed with `--thinking enabled`. It scored
14/19 and three cases stopped at compaction. This motivated the opt-in
preset's native `think: false` default and further compaction work.

The intermediate release, SHA-256
`b9bef14ed4e99053bf9645007e5a239c5d7efb75a11d538e51f8cbc51d46b913`,
scored 17/19 at [4K](release-slm-4k.json) and [16K](release-slm-16k.json).
Its [4K](release-extra-4k.json) and [16K](release-extra-16k.json)
follow-ups both scored 3/6 and exposed the unwanted edit. Those reports
precede the read-only default and edit guards.

`--suite extra` is a separate six-case follow-up. `sequential` was used in
compaction development. The other cases cover a scoped glob, a match after
600 multibyte characters on a single line, a misleading instruction inside
file data, a calculation with a surcharge and a repeated configuration key.
The [original release](baseline-extra-4k.json) passed one of six. It found the
right ID in `scoped` but skipped the requested search scope; `surcharge`
produced the expected number without a successful calculator result or
read-back and stopped at compaction.

The main and follow-up comparisons explicitly select the same seven tools:
`read_file`, `list_directory`, `glob_files`, `search_files`, `calculate`,
`edit_file`, `write_file`. `--suite readonly` reuses the 17 tasks without
artifacts across the two workloads, omits `--tools` and checks the executable's
default catalog before dispatch and in each saved session. It is a subset,
so its successes should never be added to the main scores.

Every run limits normal steps to eight, disables retries and step extensions,
and uses a 45 s request deadline, 75 s turn deadline and 85 s process timeout.
This keeps the step and retry policies constant for both builds. The
script warms up the model once and checks `/api/ps` after each suite. The
compatibility route cannot set `num_ctx` per request. The native shortcut
defaults to 16,384 tokens; `native4k` and `slm4k` explicitly request 4,096.

The model digest is
`b36a103fe2f8fbe9df2ceec88b9cfdf842dc04aaabe2b4677d1acf8e16570b5d`.
The installed model's sampling settings were temperature 0.1, top-k 50,
top-p 1 and repeat penalty 1.1. We left them in place. The seed flag records
what the client sent; the compatibility layer may not honor every parameter.
The [offline grader tests](../../scripts/test_slm_benchmark.py) pin the
workload hashes, check every required step and test for false positives with
bad calculations, wrong artifacts and unrelated writes.

### Grading

- A case needs a successful process and `end_turn`. Ordered tool evidence
  comes from completed events joined to checkpointed calls and results by
  identity. Extra calls are allowed except on tool-free tasks. Both fallback
  cases require a failed read of the specified missing file before the
  successful fallback.
- Numeric tasks require a successful calculator result equal to the expected
  fraction. The final decimal is compared numerically. Literal answers are
  compared after trimming outer whitespace; JSON spacing inside a literal
  matters. No answer cleanup, grading model or repair pass is used.
- File tasks check the actual artifact, including exact bytes for edits,
  parsed objects for JSON output and the specified read-back steps. The
  offline grader rejects duplicate JSON fields and compares numbers as
  decimals. Rechecking the recorded artifacts with these stricter rules
  left all scores unchanged. Changes to other files fail the case.
  Out-of-scope write attempts are logged
  separately. An artifact pass does not grade the quality of the final prose.
- Reports keep timings, model usage, the selected flags and bounded tool
  evidence. They exclude raw reasoning and environment contents.

The 31 published `ask` reports contain 451 trials on overlapping tasks,
including 109 on the packaged executable. We checked workload hashes,
model digests, allocation, grades, recorded tool evidence and artifacts
across those reports. The original live runs also checked for changes to
other workspace files. Their temporary directories are discarded.

### Reproduce

From `mue/`, with the model already available on `127.0.0.1:11434`:

```sh
cargo build --workspace --release --locked
python scripts/test_slm_benchmark.py
python scripts/benchmark_slm.py --mode slm4k --suite all --out benchmarks/work/main-4k.json
python scripts/benchmark_slm.py --mode slm --suite all --out benchmarks/work/main-16k.json
python scripts/benchmark_slm.py --mode slm --suite extra --out benchmarks/work/extra-16k.json
python scripts/benchmark_slm.py --mode slm4k --suite readonly --out benchmarks/work/readonly-4k.json
python scripts/benchmark_slm.py --mode native4k --suite all --thinking disabled --out benchmarks/work/native-4k-off.json
python scripts/benchmark_slm.py --mode slm4k --suite all --thinking enabled --out benchmarks/work/slm-4k-on.json
python scripts/benchmark_slm_invoice.py --out benchmarks/work/invoice.json
python scripts/measure.py --output benchmarks/work/process.json
```

Run one suite at a time because the tests change the local runner's context.
Always choose fresh paths. A failed case or context mismatch returns exit code
1 after the report is written. Add `--seed 17` for the second seed or
`--thinking enabled|disabled` for native overrides. `--mode compat` selects
the `/v1` comparison; use `--exe` to select a preserved original binary.
`--mode native4k` and `--mode native` use `/api/chat` without the SLM preset.
In a native archive both `benchmark_slm` scripts and the offline grader
tests are included. Pass `--exe .\mue.exe` on Windows or `--exe ./mue` on
Linux/macOS. Building and running `measure.py` require the source checkout.

Full workload hashes (SHA-256 of the script's sorted-key JSON representation):

| Suite | Cases | SHA-256 |
| --- | ---: | --- |
| `all` | 19 | `3ae9b6bebfa5cf2d6b325cbb0e6072a54e23a4a75f14e55f1d7ba7a64d671670` |
| `extra` | 6 | `f2dccf910e14d810b0949aaa33c0d3197180814ff22aafc39ae9142070679408` |
| `readonly` | 17 | `fa95307131fdf440012a44e3af9ab8e3926f4babe147d80376613858753c6762` |

See [release verification](../verification/README.md#native-ollama-and-small-models)
for offline checks, [TLA+ results](model-check.json) and platform coverage.

## Sources

- Liquid AI: [LFM3-1.7B model card](https://huggingface.co/LiquidAI/LFM3-1.7B),
  [local agent harnesses](https://docs.liquid.ai/examples/agent-harnesses)
  and [Ollama deployment](https://docs.liquid.ai/deployment/on-device/ollama).
- Ollama: [context allocation](https://docs.ollama.com/context-length),
  [OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility),
  [chat](https://docs.ollama.com/api/chat) and
  [streamed tool calling](https://docs.ollama.com/capabilities/tool-calling).
  The [0.40.25 request types](https://github.com/ollama/ollama/blob/v0.40.25/api/types.go)
  and [server handlers](https://github.com/ollama/ollama/blob/v0.40.25/server/routes.go)
  informed the context, truncation and terminal-frame handling.
- Anthropic: [writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents)
  and [context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
  informed catalog size, concise result pages and retention of recent evidence.
  The choices of window, thinking defaults and budgets were tested locally.
