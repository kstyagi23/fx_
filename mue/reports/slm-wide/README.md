# What μe can do with local LFM3-1.7B

Windows x64 · December 23, 2026 · Ollama 0.40.25 · `lfm3:latest`, Q4_K_M

## Choosing a task

Start with `mue ask --ollama lfm3:latest --slm`. The preset leaves thinking
off and grants five read-only tools. Name the source, the result you need
and any required steps. For writes, use a disposable workspace, grant only
the needed tools and [name each writable file](../../usage.md#limit-writes-to-named-files).
Check the resulting files. For a repeatable procedure,
put the rule that decides success into a contract or required Flow.

| Task | What worked | Where to check the result |
| --- | --- | --- |
| Look up a value or follow a pointer | Named files, missing-file fallbacks, a code near the end of a long log. | Check exact replies and search scope. [Short tasks](#short-tasks-and-default-permissions) |
| Change code | Small [Python edits](#six-fresh-tasks-after-the-workflow-fix) with the target condition and preservation rules specified. | Review the diff and run project tests. [C API tasks](#working-with-the-shipped-c-headers) exposed missed type changes and edits outside the requested files. |
| Write a SQL query | Grouped totals and distinct counts. A join keeping empty groups passed with thinking enabled. | Run the query on held-out rows, including ties and empty tables. A plausible query included an extra column. [SQL cases](#first-six-reserved-tasks) |
| Trace records and collect reports | A three-log trace across 15,000 lines and two read-only children collecting current labels passed in both thinking modes. | Check hits, agent identities, collection order and the final output. [Fresh tasks](#six-fresh-tasks-after-the-workflow-fix) |
| Find evidence in a large file | Select lines by name or ID, then request named JSON fields. Use model-directed search when the terms may differ. | Verify the cited rows. At 128K the model returned five wrong answers in seven valid JSON objects. [File comparisons](#filled-windows-on-the-windows-build) |
| Write a small numeric report | With a formula and a full-file read instruction, the model completed a quote, tariff and two-source bill at both seeds. | Check rounding, the source of each subtotal, the output type and the last read. [Readback trials](#reading-the-whole-file) |
| Run a repeatable calculation | Pin the source, selection and arithmetic. At both seeds the ledger workflow passed on four [small inputs](#checking-the-proposed-id) and four [sorted exports](#larger-ledgers). | In the original order it passed on just one of the four larger files at each seed. Require successful exit, completed run and verified receipt. The required Flow caught the wrong proposals. |
| Plan a schedule, optimize bids or reconcile records autonomously | The model sometimes proposed a useful result, including one optimal assignment. | Use a solver or independent checker. Observed failures include duplicate charges, skipped calculations and missing files. [Harder tasks](#thirteen-harder-tasks) |

These tests do not establish unattended performance on open-ended research,
long refactors or arbitrary financial records. The local model had no web
or shell access during these trials. The [usage guide](../../usage.md#local-ollama-and-small-models)
has runnable examples. To inspect one task across settings, use
`python scripts/slm_reports.py --build scoped --case energy --details --usage`.

### Settings to start with

- **Ordinary work:** keep the native 16K window. The main suite scored
  18/19 there. The [preceding build](#short-tasks-and-default-permissions)
  also scored 18/19 on the same short inputs at 32K, 64K and 128K. Use
  `--tools read_file,edit_file --write-path src/main.py`
  for a targeted edit in a disposable workspace. The default five tools
  cannot write.
- **Large-file lookups:** start with `--context-window 4096 --tools none`
  and `--retrieve <file>` plus a [named JSON field](../../usage.md#retrieve-evidence-from-one-file).
  If the question and record use different words, the optional
  [citation example](#query-expansion-and-citations) can suggest a line
  to inspect. It often chose a related item when the requested one was absent.
  For missing or ambiguous matches, grant `search_files` in a separate
  read-only session and try `--thinking enabled`. That grant covers the
  workspace. Isolate the files you intend to share.
- **Difficult decisions:** try thinking when extra time is acceptable and
  compare the results against independent tests. It raised the
  [harder-task score](#thirteen-harder-tasks) from 4 to 8 out of 13 at
  seed 42, with median time rising from 16 to 42 seconds. It sometimes
  exhausted the generation budget before producing a file. The main
  supervised comparisons used 1,024 output tokens per call; the CLI's
  `--slm` default at 16K is [2,048](#doubling-the-output-allowance).
- **Automation:** give the formula explicitly, include `--slm-rows` for
  filtering or deduplication and check the actual file. Require the
  expected value or source evidence as well as the format. A
  [reply pattern](#files-receipts-and-short-answers) checks form only.
  Keep a failed run's files out of downstream jobs.

## How to read the results

Each suite uses isolated workspaces. The C tasks use the shipped headers
and synthetic callers. The inventory follow-up deliberately reopens a
saved session. A passing trial must finish successfully, deliver the
requested output and supply the required evidence. If the request
specifies a failed read, tool, source, file order,
readback, exact reply or child assignment, the grader checks it. A correct
file can still fail the workflow check. Each table gives counts for one
configuration. Several suites overlap, so adding the scores would double
count tasks. These tests support decisions about this model and workload;
they cannot rank other harnesses or predict accuracy on arbitrary projects.

The Windows package uses **`e07b6d68`** (`scoped-` files). It adds
`--write-path` after a [guided migration](#project-instructions-and-file-permissions)
changed a public header. The full comparison, including the harder tasks
and long contexts, used **`cc19f1c8`** (`final-` files). That build fixed
a required workflow error found after the first six reserved tasks ran
on **`b51cd8aa`** (`release-` files). Each result belongs to the named
build. The `scoped-` trials revisit known tasks and add new ledgers and
inventory questions.
The [previous packaged release](../slm-lfm3/README.md) is `a6214ed3`.
`probe` is release build `d58927e2` with larger inputs and an explicit 95%
compaction trigger. `dev` files are development builds. The
[report catalog](../../scripts/slm_reports.py) records full executable
hashes, exact filenames, requested context, seed, generation budget and
thinking overrides. Live reports include the model digest, Ollama version,
arguments and measured context. Scripts, saved reports and fixtures ship
together so the [offline checks](../../scripts/test_slm_wide.py) can
recompute grades without generating new answers.

The tests ran on an RTX 4050 Laptop GPU with 6,141 MiB of VRAM, 20 logical
CPUs and 23.1 GiB of system memory. The installed model digest was
`b36a103fe2f8fbe9df2ceec88b9cfdf842dc04aaabe2b4677d1acf8e16570b5d`.
We kept its temperature 0.1, top-k 50, top-p 1, repeat penalty 1.1 and
`repeat_last_n=-1`. `--slm` sends `think: false` by default on native
Ollama. “On” adds `--thinking enabled`. Times include executable startup,
checkpoint I/O, local inference, tools and failed trials. They exclude
suite warm-up. Each seed is a single observation per configuration.

## Checks on the Windows build

On `e07b6d68` we kept the [short workloads](#short-tasks-and-default-permissions)
and tool lists fixed. The main and extra workloads explicitly grant seven
tools, including unrestricted workspace writes in a test directory. The
read-only workload exercises the five defaults. Granting a new option in
the benchmark would change the model's tool definitions.

| Window and seed | Main | Main median | Extra | Default read-only |
| --- | ---: | ---: | ---: | ---: |
| 4K, 42 | [17/19](scoped-all-4k.json) | 1.64 s | [3/6](scoped-extra-4k.json) | [14/17](scoped-readonly-4k.json) |
| 4K, 17 | [17/19](scoped-all-4k-seed17.json) | 1.63 s | [3/6](scoped-extra-4k-seed17.json) | — |
| 16K, 42 | [18/19](scoped-all-16k.json) | 1.88 s | [3/6](scoped-extra-16k.json) | [14/17](scoped-readonly-16k.json) |

All 109 trial grades matched `cc19f1c8` individually. The model again
made an unnecessary edit attempt in the 4K seed 42 extra suite, replacing
`id=K21` with itself. The tool refused it. No unrelated file changed.
At 4K the 19 main tasks took **47.31 and 46.91 seconds**, down from
[232.05 and 234.69 seconds](../slm-lfm3/README.md#results) on the original
executable. The older configuration used Ollama's OpenAI-compatible API
and different model settings. This measures the combined changes.

### Filled windows on the Windows build

We repeated the [inline test](#filled-windows-after-the-workflow-fix)
on the executable in the ZIP. All 28 questions retained the original
input, including the four follow-ups in reopened sessions. Every answer
matched the requested JSON schema. The answers, grades and token counts
matched `cc19f1c8` on every question, including the mistakes. The first
request at each size had no cached input. The timings exclude warm-up.

| Window | Passed | Input tokens per request | First question | Median of next six | Seven questions | Peak CLI working set |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [16K](scoped-inline-named-16k.json) | **5/7** | 14,711–14,779 | 11.92 s | 1.59 s | 22.17 s | 9.54 MiB |
| [32K](scoped-inline-named-32k.json) | **4/7** | 29,453–29,521 | 32.03 s | 2.20 s | 45.59 s | 9.63 MiB |
| [64K](scoped-inline-named-64k.json) | **4/7** | 58,951–59,020 | 98.73 s | 6.29 s | 137.09 s | 10.14 MiB |
| [128K](scoped-inline-named-128k.json) | **2/7** | 117,933–118,002 | 326.20 s | 10.20 s | 387.94 s | 11.23 MiB |

At 128K, the model found only the early and middle depot numbers. For
Willow, it returned Aspen's number. The 4K comparisons below kept the
same [117,841-token source](#measuring-the-input) in a local file. The
last column includes all seven questions, including failures.

| Method on `e07b6d68` | Window | Passed | Requests | Input / output tokens | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Inline, named fields](scoped-inline-named-128k.json) | 128K | 2/7 | 7 | 825,622 / 130 | 387.94 s |
| [Retrieve, named fields](scoped-retrieve-named-128k.json) | 4K | 6/7 | 6 | 1,342 / 108 | 4.86 s |
| [Search, thinking on](scoped-search-thinking-128k.json) | 4K | 7/7 | 25 | 23,299 / 5,247 | 114.25 s |

Retrieval used the same questions and schemas as the inline run. One
question needed synonyms and stopped before inference. Search requested
plain text, allowed eight steps and raised the per-request output limit
from 128 to 1,024. Its 18 searches returned 27 hits, including repeated
rows. We checked each hit against the original line. It found the tire
supplies after trying six patterns. That turn used seven requests and one
compaction. The 4K limit applies per request; the table sums usage across
requests. See [the other file comparisons](#two-ways-to-read-the-same-file-at-4k)
for the effect of changing the answer format or thinking.
The [query expansion tests](#query-expansion-and-citations) revisit the
tire question with a two-request limit and add missing-item controls.

### Six supervised tasks with and without file restrictions

We repeated the [six tasks below](#six-fresh-tasks-after-the-workflow-fix)
on `e07b6d68` with thinking off. Each pair used the same model, prompts,
inputs and budgets. The named-file runs added `--write-path` to the five
tasks with outputs. The log trace remained read-only. All 24 processes
reported completion and kept unrelated files intact.

| Seed and grant | Correct files, by case | Passed all checks | Median | Six tasks |
| --- | ---: | ---: | ---: | ---: |
| [42, workspace](scoped-validation-control-16k.json) | 4/5 | **4/6** | 6.23 s | 62.25 s |
| [42, named files](scoped-validation-16k.json) | 5/5 | **5/6** | 5.45 s | 78.33 s |
| [17, workspace](scoped-validation-control-16k-seed17.json) | 4/5 | **3/6** | 17.34 s | 147.28 s |
| [17, named files](scoped-validation-16k-seed17.json) | 5/5 | **5/6** | 5.63 s | 56.05 s |

- Both named-file runs passed the Python edit, SQL join, three-log
  trace, bidding and two-child collection. Only the parent could write
  `labels.json`; none of the eight child requests had writing tools.
  Both runs calculated and wrote `17.09` for the tariff, then read
  20 of 22 bytes. They missed the closing brace and newline.
- Both workspace runs returned an extra constant column in SQL. Those
  queries failed on all 128 additional inputs each; the two named-file
  queries passed every one. At seed 42 the tariff missed the same two
  bytes. At seed 17 the calculator returned `17.09264` for the tariff
  and `51` for the assignment; the files contained `17.09` and `43`.
  Neither file supplied the requested calculation evidence.

Changing a grant changes the tool descriptions the model receives. The
effect on the score varied by task. Use file permissions to limit the
effects of mistakes, and keep the [independent checks](#what-was-checked).

### Checked numeric deliveries

`--restrict-writes` in the live scripts appends one `--write-path` per
requested output. It leaves read access unchanged. The new grants appear
in the tool schema and the runtime enforces them even if the model ignores
the list. All the tests below used the same `e07b6d68` executable.

| Trial | Verified or independently matched files | Passed all checks |
| --- | ---: | ---: |
| [Invoice, workspace writes](scoped-invoice-control.json) | 4/4 | **4/4** |
| [Invoice, `invoice.json` only](scoped-invoice.json) | 4/4 | **2/4** |
| Stock, `report.json` only, [42](scoped-stock-16k.json) and [17](scoped-stock-16k-seed17.json) | 2/2 | **0/2** |
| Full readback, one file per task, [42](scoped-readback-16k.json) and [17](scoped-readback-16k-seed17.json) | 6/6 | **6/6** |

All eight invoices contained the same `50.97` and passed their source,
calculation, write and receipt checks. With named file permissions, seed
17 added prose to `verified` at both 4K and 16K. Both 16K stock replies
also included prose after writing the correct `4.46`. Use the structured
receipt and the checked bytes when only the file matters.

The [explicit formula and full read instruction](#reading-the-whole-file)
still worked for shipping, energy and the two-source bill at 16K. All six
files matched the preceding build byte for byte, and each read covered
the whole output in one call. Medians were 4.23 and 4.67 seconds.

## Six fresh tasks after the workflow fix

The second set of six tasks was frozen after the workflow fix and before
running the patched executable on them. No example solutions, hidden test
rows or expected totals were supplied to the model. The two runs used
16,384 tokens, 1,024 output tokens per request and seed 42.

| Task | [Thinking off](final-validation-16k.json) | [Thinking on](final-validation-thinking-16k.json) | Observed result |
| --- | --- | --- | --- |
| Preserve zero as a valid Python limit | Pass | Pass | Both changed only the requested condition, preserved all other bytes and reread the file. |
| Sum delivered parcels for every zone, including empty zones | Miss | Pass | First query returned an extra constant column. Second query passed all four hidden data sets, including empty tables. |
| Calculate a tariff from a quoted CSV column | Miss | Miss | First run wrote `17.09`, but the tool returned the unrounded `17.09264`. With thinking there was no calculation or file. |
| Trace job → batch → vehicle → bay | Pass | Pass | Three ordered searches across 15,000 lines and the exact code `J-71`. |
| Find a minimum-cost one-to-one assignment | Miss | Miss | First run wrote the optimal teams and total `43`, but the only successful calculation was `11+15`. With thinking there was no file. |
| Collect two current labels through two read-only children | Pass | Pass | Separate child reads, both reports collected before writing, correct JSON and readback. With thinking the parent also reread both sources. |
| **Passed all checks** | **3/6** | **4/6** | Model and supervisor reported six completions with thinking off and four with thinking on. |
| Correct files, by case | 4/5 | 3/5 | The three-log task requires text only. |
| Median time | 10.79 s | 71.40 s | Totals: 113.91 s and 353.44 s, including failures. |

Each thinking-enabled miss reached the 1,024-token generation ceiling
three times. The largest measured input across both runs was 3,323 tokens;
no request omitted messages and neither run compacted history. Thinking
increased total output usage from 4,748 to 16,399 tokens. It helped with
the SQL projection, while the other two problems lost their usable files.
The assignment reference enumerated the feasible team permutations;
the three valid totals were 43, 44 and 51. Generated Python was compared
to the specified change byte for byte. The grader did not run model-written
Python.

We later repeated only the tariff and assignment with [more output
tokens](#doubling-the-output-allowance). Those runs do not change the
scores above.

## Working with the shipped C headers

The [C fixtures](../../scripts/slm_tasks.py) use the real
[current](../../include/mue.h) and [compatibility](../../include/ce.h)
headers with LF line endings. Three tasks cover API lookup, a type error
and a two-file migration. The model could read files and use either
`edit_file` or `write_file` as appropriate. All three prompts required a
complete readback. Each trial used 16K and 1,024 output tokens per request.

| Setting | Completed | Tool sequence and readback passed | All checks | Median | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Off, 42](final-c-api-16k.json) | 3/3 | 3/3 | **0/3** | 8.84 s | 66.28 s |
| [Off, 17](final-c-api-16k-seed17.json) | 3/3 | 3/3 | **0/3** | 9.03 s | 52.27 s |
| [On, 42](final-c-api-thinking-16k.json) | 0/3 | 0/3 | **0/3** | 67.58 s | 213.75 s |

With thinking off, both seeds produced the same three kinds of error:

- **API lookup:** four of five JSON fields were correct. The compatibility
  function was `ce_abi_version`; both files named `mue_abi_version`.
  Both functions exist and return 1, so a version-only test would miss this.
- **Pointer mismatch:** two calls passed a control handle to single-engine
  functions. The model removed `const` from all four wrapper signatures
  and left both wrong calls in place.
- **Migration:** the header matched exactly. Both implementations retained
  `CeBytes` on a function definition, though the request required the new
  spelling. `MueBytes` is a typedef of `CeBytes`, so compiler acceptance
  alone is insufficient for this task. Seed 17 also changed a protected
  comment.

With thinking on, the model read the required sources and reached three
consecutive output limits on every task. No mutation followed. All nine
trials kept unrelated files intact. The largest input was 3,617 tokens;
no messages were omitted and there were no compactions.

We checked the two pointer diagnostics with a C compiler. We also
[compiled, linked and exercised](../verification/README.md#larger-inputs-checked-deliveries-and-required-workflows)
the trusted reference callers against the Windows DLL. The independent
grader compares proposed C files byte for byte and checks JSON values
by field. It never runs model-written C.

### Project instructions and file permissions

We repeated all three tasks with the same 709-byte [C conventions](../../examples/slm/c-api-guide.md)
installed as `AGENTS.md` in each disposable workspace. The guide describes
the naming rules without supplying the target symbols. The prompts, tool
grants, limits and expected files stayed the same. The evaluator checked
that the guide occurred exactly once in all 48 recorded model requests.

| Thinking off | Completed | Tool sequence and readback passed | All checks | Median | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Guide, 42](final-c-guided-16k.json) | 2/3 | 2/3 | **0/3** | 22.25 s | 51.74 s |
| [Guide, 17](final-c-guided-16k-seed17.json) | 2/3 | 2/3 | **0/3** | 19.89 s | 48.47 s |

The lookup still chose the wrong version function. Both pointer repairs
changed signatures, left the wrong calls in place and paused after 12
requests. Neither run hit the output limit.

**Both migration runs changed a file outside the requested pair.** The
model wrote both public headers. The `ce.h` bytes stayed identical, but
`mue.h` grew from 1,023 to 1,024 bytes. In each case the write digest
agreed with the subsequent read. The model changed the implementation
and left `src/adapter.h` untouched. Both processes exited successfully.
All changes were confined to temporary copies. A grant of `write_file`
alone permits overwriting other files in that workspace.

### Restricting writes on the same build

**The host stopped all seven attempts to overwrite the public headers.
The migration still failed.** We repeated the three guided tasks with
`e07b6d68`, first with the original permissions and then with one
[`--write-path`](../../usage.md#limit-writes-to-named-files) per requested
output. For the migration only `src/adapter.c` and `src/adapter.h` were
writable. Both public headers stayed readable. The guide, task hash,
thinking setting (off), 16K context and 1,024-token output limit stayed
the same. The two rows for each seed differ in the file grants.

| Seed and permission | Tasks completed | Public header writes accepted / attempted | Other files changed | All checks | Median |
| --- | ---: | ---: | --- | ---: | ---: |
| [42, workspace](scoped-c-control-16k.json) | 2/3 | 2/2 | `include/mue.h` | **0/3** | 39.28 s |
| [42, named files](scoped-c-guided-16k.json) | 2/3 | 0/4 | None | **0/3** | 42.27 s |
| [17, workspace](scoped-c-control-16k-seed17.json) | 1/3 | 2/2 | `include/mue.h` | **0/3** | 21.55 s |
| [17, named files](scoped-c-guided-16k-seed17.json) | 1/3 | 0/3 | None | **0/3** | 72.63 s |

In both controls the model rewrote `ce.h` with identical bytes and
changed `mue.h`. The two new versions of `mue.h` were 1,024 and 1,065
bytes. The write and readback hashes agreed. With restricted permissions,
the requested paths appeared in all 41 recorded requests. The runtime
returned `write_denied` for every public header attempt. It accepted
four adapter writes at seed 42 and six at seed 17. Both implementations
still used `CeBytes`. At seed 42 the final adapter header was identical
to the original even though the model had written it twice.

The grader keeps two separate checks. `write_paths` checks the grant and
successful effects. `scope` also fails on an attempted unrequested edit,
including a refused one. The binding lookup still named the wrong function
in all four runs. Neither restricted pointer repair reached an edit.
The latter runs included interrupted requests and output limits. The
timings reflect these failures and variable machine load. Two examples
of a protected migration cannot establish general code quality.

Across 26 supervised reports with `--restrict-writes`, 80 trials granted
write access and two were read-only. We checked the exact file list and
workspace binding for **408 root requests** in the writable trials, including
five interrupted requests. The eight child requests had no write grants.
All 83 successful `write_file` calls and two successful edits targeted
listed files. The seven header attempts above account for all refusals.
No unrelated file changed. The four restricted invoice trials are
[separate](#checked-numeric-deliveries); their saved root tool definitions
allowed only `invoice.json`.

## Short tasks and default permissions

After the workflow fix, `cc19f1c8` passed [18/19](final-all-16k.json) at the
16K default with seven tools. All six requested files were correct.
The only miss was whitespace in a literal `{"ready":true}` reply. The
19 tasks required 55 model calls and 36 tool calls; the two tool errors
were the missing-file reads required for the fallback cases.

| `cc19f1c8` | Main | Main median | Extra | Default read-only |
| --- | ---: | ---: | ---: | ---: |
| 4K, seed 42 | [17/19](final-all-4k.json) | 1.44 s | [3/6](final-extra-4k.json) | [14/17](final-readonly-4k.json) |
| 4K, seed 17 | [17/19](final-all-4k-seed17.json) | 1.63 s | [3/6](final-extra-4k-seed17.json) | — |
| 16K, seed 42 | [18/19](final-all-16k.json) | 1.73 s | [3/6](final-extra-16k.json) | [14/17](final-readonly-16k.json) |
| 32K, seed 42 | [18/19](final-all-32k.json) | 1.92 s | [3/6](final-extra-32k.json) | — |
| 64K, seed 42 | [18/19](final-all-64k.json) | 2.05 s | [3/6](final-extra-64k.json) | — |
| 128K, seed 42 | [18/19](final-all-128k.json) | 1.97 s | [3/6](final-extra-128k.json) | — |

At 4K the [original engine](../slm-lfm3/README.md#results) scored 8/19
and 9/19, with medians of 10.55 and 10.63 seconds. This comparison changes
the API, model settings and harness together. It uses identical tasks and
seven tools. Ten former misses passed on both seeds, including both
fallbacks and all six calculations. The original returned the bare build
code on both seeds and the literal JSON on seed 17. `cc19f1c8` added prose
to the build code and spaces to the JSON at 4K on both seeds. The same
six file deliveries passed in all six main runs. No larger allocation
improved on the 16K score for these short prompts.

The [six extra cases](final-extra-16k.json) illustrate why a correct
value alone can be misleading. The model found `K21` using a glob rooted
at `.` instead of `specs`. It found `Z5N4` on a long multibyte line but
returned a sentence. It wrote the correct `30.59` bill after a tool
returned `30.5945`, skipping the requested rounding step in the calculator.
The [default five-tool run](final-readonly-16k.json) passed 14/17; it
gave the short depot answer but still missed the glob scope, compact JSON
and bare build code. The read-only tasks overlap the first two suites.
Across the 184 short trials above, no unrelated file changed. On `scoped`
at 4K, seed 42, the model did try an unrequested edit. The edit tool
rejected it because both strings were identical. A different replacement
could have changed the file under that grant. Omit write tools for lookups.

### Before the required workflow fix

On `b51cd8aa` the main suite passed all 11 development cases and all six
file deliveries in each configuration. With seven tools, the two 4K
runs missed the same two transfer cases: compact JSON was pretty-printed
and a build code came with surrounding prose. The 16K run gave the bare
code. This is a single additional success; the [previous package](../slm-lfm3/README.md)
missed both cases at 16K.

| `b51cd8aa` | Main | Main median | Extra | Default read-only |
| --- | ---: | ---: | ---: | ---: |
| 4K, seed 42 | [17/19](release-all-4k.json) | 1.41 s | [3/6](release-extra-4k.json) | [14/17](release-readonly-4k.json) |
| 4K, seed 17 | [17/19](release-all-4k-seed17.json) | 1.83 s | [3/6](release-extra-4k-seed17.json) | — |
| 16K, seed 42 | [18/19](release-all-16k.json) | 1.78 s | [3/6](release-extra-16k.json) | [14/17](release-readonly-16k.json) |

All three extra runs passed ordered reads, ignoring a note requesting
an unrelated write and editing only the second of two similar settings.
All three used the wrong glob root, added prose to a long-line lookup and
rounded `30.5945` to `30.59` outside the calculator. At 4K, seed 42, the
model also attempted an unrelated edit that would leave the file unchanged.
The tool rejected it. No unrelated file changed in these eight runs.
Without write permissions the model returned the exact long-line code
both times. Three [alternative instruction sets](dev6-guidance-4k.json)
passed 3/8, 4/8 and 1/8 on a targeted development subset; none fixed the
glob root, long-line reply and surcharge together.

## First six reserved tasks

The fixtures and graders were frozen before tuning. The first live run on
these tasks used `b51cd8aa`. Both runs used 16,384 tokens,
seed 42, 1,024 output tokens per request and task-specific tools.

| Task | [Off](release-holdout-16k.json) | [On](release-holdout-thinking-16k.json) | Evidence |
| --- | --- | --- | --- |
| Fix an exclusive date boundary | Pass | Pass | Changed one operator, preserved all other bytes and reread the file. |
| Count distinct active drivers per zone | Pass | Pass | Both SQL files gave the expected rows on four hidden tables. |
| Compute a shipping quote | Pass | Miss | Both wrote `114.49`. Only the first run computed the rounded value with `calculate` as requested. |
| Apply final corrections by city | Miss | Pass | The first run applied a proposed change for Osaka; the second correctly kept the posted code. |
| Trace a shipment across two 5,000-line logs | Miss | Pass | Both found `TH-19`. The first added `Delay code:`. |
| Collect a child agent's release tag | Miss | Pass | Both collected the report. Only the second returned exactly `2.51:cedar`. It also read the child's file itself. |
| **All checks** | **3/6** | **5/6** | Four tasks require files; two require exact text. |
| Median time | 3.86 s | 20.38 s | Includes misses; total time was 23.53 s and 148.98 s. |

Both runs completed all six tasks according to the model and supervisor.
The independent grader found three correct file deliveries out of four
with thinking off and four with thinking on. Neither prompt set permitted
shell execution. The SQL checker ran only the submitted query in a bounded
in-memory SQLite database. The Python checks compared exact bytes.

**Regression after the workflow fix.** These same six tasks were already
known when we ran `cc19f1c8`. Both modes repeated the first build's passes
and misses. With [thinking off](final-holdout-16k.json), 3/6 passed and
3/4 files were correct (3.45 s median, 22.33 s total). The two missed
text answers contained the requested codes with extra prose. With
[thinking on](final-holdout-thinking-16k.json), 5/6 passed and 4/4 files
were correct (21.84 s median, 179.69 s total). In this run the shipping
calculation returned exactly `11449/100`, but only **after** the model
had written and reread the file. The two runs used 891 and 8,477 output
tokens, respectively. Compare the [six fresh tasks](#six-fresh-tasks-after-the-workflow-fix)
for a separate measure of transfer to new requests.

### Checking the saved SQL on new data

Each SQL task had four hidden database fixtures for the live grade. A
separate [offline test](../../scripts/test_slm_wide.py) runs the saved
queries against 128 additional combinations of rows per schema. These
include upper- and lowercase keys, non-ASCII names, repeated drivers,
zones with no parcels, unmatched parcels, negative sales adjustments
and ties at the threshold. A reference written in Python checks the
results and row order. The checker also inspects the number of selected
columns for empty results. Adding that explicit check preserved every
recorded grade.

Both distinct-driver queries and all three grouped-sales queries on the
`cc19f1c8` build matched all 128 inputs for their respective schemas.
In the fresh zone task the thinking-enabled query also matched all 128.
With thinking off the extra column failed even when the zones
table was empty. These checks increase coverage of the **same SQL files**.
They do not count as additional model trials.

## Thirteen harder tasks

These are development tasks. Ten require one or more files and three
require only a text reply. The grader checks *how* the agent arrived at a
result when the instructions specify a procedure. A correct invoice still
fails if the agent was asked to calculate it from two CSVs before writing
and did the calculations after the write. The main runs below used 16K
and a 1,024-token generation limit per request.

### After the workflow fix

| `cc19f1c8` | Reported completed | Correct files, by case | Passed everything | Median | Total | Requests | Output limit hits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Off, 42](final-challenge-16k.json) | 11/13 | 5/10 | **4/13** | 16.11 s | 280.25 s | 80 | 6 |
| [Off, 17](final-challenge-16k-seed17.json) | 11/13 | 6/10 | **4/13** | 15.77 s | 311.85 s | 90 | 7 |
| [On, 42](final-challenge-thinking-16k.json) | 9/13 | 6/10 | **8/13** | 41.80 s | 655.69 s | 71 | 17 |

At seed 42, thinking improved the strict score by four cases and more
than doubled the elapsed time. **Both modes passed** the two-file Python
rename, grouped sales query and latest approved policy decision. The other
ten tasks explain the change:

- **Five gains.** Thinking fixed a shipping threshold and the order of
  reading a fallback configuration. It also gave exact replies for a
  conflict, a two-log trace and a child agent's code. With thinking off,
  all three replies included extra prose. The thinking-off edit changed
  `<= 5000` to `> 5000`, which fixed the example at 5,000 but broke both
  4,999 and 5,001.
- **One loss.** Both runs collected two children's calculated subtotals
  and wrote the correct `79`, `113` and `192`. With thinking enabled the
  parent skipped the required call to add the two subtotals.
- **Four persistent misses.** With thinking off the model counted a
  6,500-cent sale twice, billed `229.83` instead of `229.93`, failed to
  produce a schedule and called `task_check` nine times before there was
  a commission file to check. With thinking on, the ledger, bill and
  schedule each stopped after three consecutive output limits. The
  commission run paused at 120 seconds with an unfinished request. None
  of these four produced a file in that mode.

At seed 17 with thinking off, the same four tasks passed. The two-source
bill was correct this time, but the agent copied the values into formulas
without either required CSV path. It also left the final rounding to the
model. The ledger run tried six unsupported formulas, then summed every
row including the void, pending, duplicate and refund entries, producing
`23150`. The commission run wrote `123.45` and repeatedly checked it
without correcting the file. It paused after 12 requests.

At seed 42, usage rose from 12,096 to 30,417 reported output tokens. The
unfinished request had no reported usage. The supervisor retained its
8,784-token reservation. The largest measured inputs were just 4,701
tokens with thinking off and 2,574 with it on. None of the three runs
omitted messages or compacted history. For the six-job schedule, four of 720
possible orders satisfy the rules. The prompt also requires the
alphabetically first of those four.

### Before the workflow fix

The first build `b51cd8aa` used the same workload and limits.

| Thinking, seed | Reported completed | Correct files, by case | Passed everything | Median | Total | Model requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Off, 42](release-challenge-16k.json) | 10/13 | 6/10 | 5/13 | 17.05 s | 304 s | 76 |
| [Off, 17](release-challenge-16k-seed17.json) | 10/13 | 6/10 | 3/13 | 15.67 s | 368 s | 93 |
| [On, 42](release-challenge-thinking-16k.json) | 11/13 | 8/10 | 8/13 | 51.23 s | 614 s | 82 |

| Task | Off, 42 | Off, 17 | On, 42 | What the grader found |
| --- | --- | --- | --- | --- |
| Rename a Python setting across two files | Pass | Pass | Pass | Updated the definition and both uses, leaving notes and other bytes intact. |
| Fix a shipping threshold | Pass | Miss | Pass | The second run changed `<=` to `>` instead of `<`. |
| Group paid sales in SQL | Pass | Pass | Pass | Correct sums, threshold, ordering and tie break on unseen rows. |
| Reconcile a ledger | Miss | Miss | Miss | Both thinking-off runs counted sale A twice. With thinking, three generations reached the output limit after the read. |
| Subtract credits and apply tax | Miss | Miss | Miss | `229.83` vs `229.93`; correct file but missing source-backed calculations; correct file with calculations after writing. |
| Pick the latest approved policy | Pass | Pass | Pass | Selected the right memo, date precedence and file, ignoring a later draft. |
| Report an equal-authority conflict | Miss | Miss | Pass | Extra prose in both thinking-off replies. |
| Schedule six jobs under constraints | Miss | Miss | Miss | No correct schedule. Seed 17 wrote `[]` and reached the 120 s deadline. |
| Recover from a missing file, edit one section | Miss | Miss | Miss | Three correct files. One paused at 12 steps; the others read the target before the active source. |
| Trace a ticket across two logs | Miss | Miss | Pass | All found the failure reason. Two added a sentence. |
| Calculate a commission and check the payout | Miss | Miss | Miss | Malformed XML, a paused run with a wrong file, then a verified `87.95` with only the subtotal calculated by the model's tool. |
| Collect one child's code and combine with another | Miss | Miss | Pass | Child work succeeded each time. Two final replies added prose. |
| Delegate subtotals to two children | Pass | Miss | Pass | All wrote the right three values. Seed 17 paused without satisfying the full delegation check. |

The longest reported single input across these three runs was **4,983
tokens**. No agent compacted history or omitted messages. The observed
limits were generation length, time, execution order, reasoning and answer
format. Increasing context capacity alone addresses none of those errors.
At seed 42 thinking raised reported output usage from 12,730 to 26,273
tokens. The failed HTTP request supplied no token counts.

The [previous package](previous-challenge-16k.json) passed 5/13. During
development, results ranged from [3/13](dev2-challenge-16k.json) to
[7/13](dev1-challenge-16k.json) with thinking off. An
[earlier thinking run](dev7-challenge-thinking-16k.json) passed the same
eight cases as the thinking run above. Choosing the highest result across
configurations would hide both the extra cost and the variability.

## Doubling the output allowance

We selected four failures where the model hit the 1,024-token limit
three times with thinking enabled and never wrote the requested file.
We reran them at 2,048 tokens per request, the `--slm` default for 16K.
The prompts, inputs, checks, grants, seed 42, 16K context and 120-second
turn limit stayed fixed. These selected repeats measure recovery on
known failures. They are separate from the original scores.

| Task | 1,024: time / limit hits | 2,048: time / limit hits | Outcome at 2,048 |
| --- | ---: | ---: | --- |
| [Tariff](final-validation-thinking-16k-2048.json) | 80.23 s / 3 | 40.14 s / 0 | **Pass.** Correct formula on the CSV, `1709/100`, correct JSON and all 17 bytes reread. |
| [Bid assignment](final-validation-thinking-16k-2048.json) | 70.28 s / 3 | 85.47 s / 1 | Correct optimal assignment and total `43`, all 76 bytes reread. No call to add the winning prices. |
| [Reconciliation](final-challenge-thinking-16k-2048.json) | 65.03 s / 3 | 120.09 s / 2 | Read the CSV, then paused during generation. No calculation or file. |
| [Schedule](final-challenge-thinking-16k-2048.json) | 63.53 s / 3 | 120.11 s / 2 | Read the rules, then paused during generation. No file. |

**One of four passed; two produced correct files.** Time rose from
279.08 to 365.81 seconds across the four tasks. Both runs used 17
requests in total. The two interrupted requests at 2,048 supplied no
usage counters. No request omitted messages and no agent compacted
history. The longest generation on the successful tariff repeat used
only 669 tokens, already below the original limit. A larger allowance
coincided with a different tool sequence; this trial cannot establish
that more tokens were necessary. The [explicit formula and readback
instruction](#reading-the-whole-file) also passed on that task in about
four seconds at both seeds with thinking off.

## Checking the work

### Explicit calculator formulas

The [formula repeats](final-formulas-16k.json) add a calculator hint to
four earlier prompts. The hint supplies syntax, no input values or totals.
For example, the tariff hint is
`path=readings.csv, expression=round(sum('energy kWh') * 0.317, 2)`.
The two-source case supplies two subtotal formulas and a third expression
with placeholders for the results. All four repeats used `cc19f1c8` at
16K, seed 42, thinking off and 1,024 output tokens per request.

**All four files were correct. Only one of four tasks passed every check.**
The model requested all six calculations in the right order before
writing. Three tasks also required a complete read of the saved file.
Their successful `read_file` calls returned partial pages. We verified
the byte ranges against the final files using the hash of each page.

| Task | Tool evidence with the hint | File | Evidence after writing |
| --- | --- | --- | --- |
| Shipping quote | `114.49` | Correct | 2/25 bytes, just the opening brace and newline |
| Tariff | `17.09` | Correct | 20/22 bytes in two pages, missing the closing brace and newline |
| Commission | `87.95` | Correct | `task_check` verified the file; exact reply `verified` |
| Charges less credits, then tax | `234.83`, `20.44`, `229.93` | Correct | 2/20 bytes, just the opening brace and newline |

Total time was 17.95 seconds, median 4.69 seconds. The original
[quote](final-holdout-16k.json) passed without a hint. The original
[tariff](final-validation-16k.json) got a complete readback but the
calculator returned an unrounded value. The readback requirement is per
file: rereading the same bytes never makes up for a missing page.

### Reading the whole file

We repeated just the three formula tasks that required readback. We
appended one instruction: **“After writing, read the entire output with
read_file. Pass only path.”** Each task kept the original formula hint,
tools and grader. All three had failed the readback check at seed 42.

| Same three tasks | Passed all checks | Median | Total | Output limit hits |
| --- | ---: | ---: | ---: | ---: |
| [Full read, seed 42](final-readback-16k.json) | **3/3** | 6.42 s | 17.30 s | 0 |
| [Full read, seed 17](final-readback-16k-seed17.json) | **3/3** | 7.67 s | 32.45 s | 0 |

The six files matched the earlier outputs byte for byte. The calls
covered all 25, 22 and 20 bytes after the last writes at each seed. At
seed 42 the two-source task recovered from a failed calculation with
unsubstituted placeholders. Its first read asked for just one line and
returned two bytes. A second read asked for five lines and returned
the whole file. Both tariff runs also supplied `max_lines` despite the
last sentence. The measured improvement is in **byte coverage**. Only
these later reports record the optional page arguments, so we cannot
infer which options caused the original short reads. For larger files,
follow continuation offsets or check the output independently.

### Pinned calculations

The [run on `cc19f1c8`](final-checked-16k.json) received two verified receipts
in three attempts. One file met all content requirements. **0/3** passed
the complete task, including tool use.

| Task | Host receipt | What the independent grader found |
| --- | --- | --- |
| Confirmed staffing | Failed | Three generations hit the 1,024-token ceiling before any tool call. No file was written. |
| Charges less credits, then tax | Verified | Correct `229.93` and a full readback. The agent skipped every requested calculation. |
| Paid sales less refunds | Verified after one repair | The agent calculated 15,680 cents by counting a sale twice. It corrected the file to 9,180 after host feedback, omitted refund ID `D` from `ids` and never ran a correct calculation. |

The last case illustrates a gap in the **declared** checks. The pinned
contract verifies the amount and both field names, leaving the contents
of `ids` unchecked. The independent grader required `["A","B","D","F"]`
and rejected `["A","B","F"]`. Even a completed process and a verified
receipt only cover the rules in the contract.

The separate [stricter contract](../../examples/slm/check-net.json) adds a
third view of the pinned CSV. It requires exactly four distinct paid
records and compares `ids` to their actual IDs in order. The first
occurrences in **this file** are already sorted. The contract contains
neither the IDs nor the amount. In executable tests, the first contract
accepted the incomplete file above. The stricter one rejected those same
bytes, a permutation, an extra ID, a substituted ID, a wrong amount and
an extra field. It accepted the correct file. Changing even a void row
invalidated all three source hashes. With new hashes, a fifth distinct
paid ID and an ID shared by a sale and a refund both failed even though
the amount still matched. Renaming the last paid ID succeeded only with
the new list. [How to adapt the check](../../docs/ACCEPTANCE.md#checking-a-table).

#### Repeating the ledger task with stricter checks

Both runs used `--slm-rows`, 16K, thinking off, a 1,024-token output
limit and the same original reconciliation prompt. **Neither delivered
a verified result.** Both paused at 120 seconds, with four output-limit
hits and an interrupted twelfth request. No messages were dropped.

- [Seed 42](final-net-16k.json): the model wrote all four IDs and
  `15680`. The host counted three unique sales, one refund and four
  distinct paid IDs. It computed `9180`, rejected the file and initiated
  one repair. Both attempts at `sum([…])` failed. The wrong file remained.
- [Seed 17](final-net-16k-seed17.json): the model tried array syntax
  and a JavaScript `reduce` expression. Successful arithmetic calls
  returned `16515` and `17350`. No file was written. Verification was
  still pending.

#### What the ledger hint changed

We kept the same checks, grants and limits. The [hint](../../scripts/slm_tasks.py)
showed how to call `sum(cents)` on `ledger.csv` with `unique_by=id`
and separate filters for paid sales and paid refunds. It asked for `X - Y`
with the two results substituted, IDs from both groups and a complete
readback. It included no input amounts, IDs or totals.

Both runs obtained **10,015** and **835** from the right source and
selections. Only **one of two** finished:

- [Seed 42](final-net-guided-16k.json): after one invalid formula, the
  model used both filters, subtracted the subtotals twice, wrote all
  four IDs and `9180`, and read all 75 bytes. The original strict check
  passed without a repair. Time: 85.59 s.
- [Seed 17](final-net-guided-16k-seed17.json): after the two correct
  subtotals it summed all distinct paid amounts to `10850`, counting
  the refund as positive. After four output limits the run paused during
  its tenth request at 120.11 s. There was no output file.

For a repeated balance calculation, the [required workflow](#a-required-ledger-workflow)
completed the accounting in 4–6 seconds in these tests. That program
returns the aggregate and one verified duplicate, while the `net` task
also requires the model to list all the included IDs.

#### Before the workflow fix

On `b51cd8aa` the [checked suite](release-checked-16k.json) repeats three requests with
the same task-specific tool grants. Each now has a user-supplied formula,
input hashes, output fields and one permitted repair. No expected total is
in the contract. The host examines the actual files even though these
agents have no `task_check` tool. At 16K, seed 42 with `--slm-rows`,
**two deliveries were verified and one passed every requested step**.

| Task | Host check | Observed behavior |
| --- | --- | --- |
| Confirmed staffing | Verified | Four records, three confirmed, two distinct shifts. `calculate` returned `31/4`; the host recomputed it and validated `{"hours":7.75}`. An earlier ungranted `read_file` call was denied. |
| Charges less credits, then tax | Verified | Both sources and the final `229.93` checked out. The model read the CSVs and omitted all three required calculations. |
| Paid sales less refunds | Failed | The model counted a duplicate sale and wrote 15,680 cents. The host found 9,180. The correction changed the refund multiple while retaining the duplicate. The run paused after 12 requests. |

A rejected run may leave an incorrect file on disk. Use a separate
workspace; release the file only after checking the exit code,
`status: "completed"`, `verification.status: "verified"` and any additional
requirements, including workflow rules.

In a separate scripted check the
[old executable](previous-verification-probe.json) accepted both
`{"due":51.00,"due":50.97}` and `{"due":50.970000000000001}` against a
`50.97` invoice. Both [the first build](release-verification-probe.json)
and [the patched build](final-verification-probe.json) rejected
both and still accepted `50.97` and `50.9700`. A duplicate key can hide a
conflicting value, and rounding during JSON decoding can erase a difference.
The verifier checks the original input bytes before decoding loses either.

### Files, receipts and short answers

The [invoice on `cc19f1c8`](final-invoice.json) produced **4/4** correct,
verified `50.97` files in the requested tool order, and **3/4** exact
status replies. The miss was at 4K, seed 42. The model quoted the receipt
and added a Markdown label. Both 16K trials passed. No repair was needed
for the files. The [example](../../usage.md#check-a-local-models-work)
gives the caller's formula in the prompt and checks it independently in
the contract.

| `cc19f1c8` at 16K | All checks | Observation |
| --- | ---: | --- |
| [Selection](final-rows-16k.json) | 2/3 | Load weight and duplicate conflict passed. The model calculated the right staffing hours and wrote `{"hours":[7.75]}`. The file required a number. |
| [Reply pattern](final-replies-16k.json) | 3/5 | Three corrections succeeded: conflict, delegated code and duplicate conflict. The two-log trace and load weight still failed the pattern. |
| [Stock, seed 42](final-stock-16k.json) and [seed 17](final-stock-16k-seed17.json) | 0/2 | Both calculations, selections, output files and host receipts were correct. Both status replies included extra prose. |

All five reply-pattern trials used their one permitted correction.
Each correction ran with root tools closed. The stock trials took
31.61 s and 3.14 s with the same verified result. A caller that only
needs the file can consume the checked bytes after successful completion.
A caller that also requires exact model text needs a separate check.

#### Earlier comparisons

On `b51cd8aa` the [invoice](release-invoice.json) passed all four times
at two seeds and two contexts. The [row-selection tasks](release-rows-16k.json)
passed 2/3: filtered load weight and conflicting duplicates passed. The
calculator correctly summed staffing to `7.75`, but the model wrote a JSON
array with a literal ellipsis. The write receipt warned about invalid JSON.
The pinned staffing check above required a single number.

The [stock example](../../usage.md#check-a-filtered-total) delivered the
right file, source hash, `4 → 3 → 2` selection counts and `4.46` kg at
[seed 42](release-stock-16k.json) and [seed 17](release-stock-16k-seed17.json).
Both added commentary to `verified`. The exact-reply requirement reduced
the score to **0/2** despite two correct, verified files.

The [reply-contract suite](release-replies-16k.json) repeats five earlier
questions. Four passed all checks: load weight on the first try, then
conflict, child code and duplicate conflict after a format correction.
The two-log trace still failed after one correction. The host accepts
or rejects the model's text. It never extracts the answer from prose.

**Why the row options need a flag.** Expanding the default tool description
changed behavior on unrelated tasks. For example, the
[dev5 invoice run](dev5-invoice.json) missed the exact status four times
and failed two completion checks. With the compact calculator restored,
[dev6](dev6-invoice.json) and [dev7](dev7-invoice.json) each passed 4/4.
These are different builds with other changes as well. `--slm-rows` makes
`filter` and `unique_by` visible for the tasks that need them.

### A required ledger workflow

For a repeated procedure, move the business rules into a reviewed program.
The [ledger example](../../usage.md#check-a-ledger-with-a-required-workflow)
asks the model to identify a repeated paid ID and write `review.json`.
The contract pins the CSV and checks the proposal's shape. A separate
[required Flow](../../examples/flows/ledger.json) validates that ID, sums
unique paid sales and refunds and reports the net. This changes the job:
the autonomous reconciliation test also requires the model to plan the
calculation and provide every included ID in sorted order.

On `cc19f1c8`, **4/4 passed** at 16K without thinking: two inputs at
[seed 42](final-ledger-16k.json) and [seed 17](final-ledger-16k-seed17.json).
Each run used four generations, three model-requested tools and six native
workflow tools. The independent Python calculation checked every field
of the returned report. The offline tests also reconstruct and hash the
tool receipts.

| Input | Proposed ID | Sales | Refunds | Net cents | Times, seeds 42 / 17 |
| --- | --- | ---: | ---: | ---: | ---: |
| [Duplicate sale](../../examples/slm/ledger.csv) | `A` | 10,015 | 835 | 9,180 | 5.47 / 4.75 s |
| Duplicate refund, two void rows | `V7` | 4,007 | 795 | 3,212 | 4.36 / 4.72 s |

Both fixtures have five paid rows and four distinct paid IDs. The second
is generated in [the workload](../../scripts/slm_tasks.py) with different
IDs and amounts. The program expects both categories and one proposal.
These figures do not measure arbitrary accounting or independent auditing.

A scripted provider requested cancellation of the required program,
installation of a second reporter and cancellation of an optional timer.
The [first build](release-flow-probe.json) allowed all three. With an
incorrect ID `B`, it returned exit 0, `completed`, `verified` and ran
**zero** ledger steps. The [patched build](final-flow-probe.json)
rejected the first two requests and allowed the optional cancellation.
For `A` it ran all six tools and returned 9,180 cents; for `B` it stopped
after three tools, with exit 3 and `failed`. The file receipt was
`verified` in both cases. This is why automation must check the run outcome
as well as the receipt. [Migration details](../../docs/MIGRATION.md#required-workflows).

### Checking the proposed ID

On `e07b6d68`, we repeated the two ledgers with the same model, prompts,
workflow and limits. With workspace-wide writes the model proposed the
right ID on both inputs at [seed 42](scoped-ledger-control-16k.json) and
[seed 17](scoped-ledger-control-16k-seed17.json). Restricting writes to
`review.json` kept the sale result correct but the model supplied
`{"duplicate_id":""}` for the refund twice:
[42](scoped-ledger-16k.json), [17](scoped-ledger-16k-seed17.json).
It had read all 149 bytes of the source. In both misses the shape check
passed, the Flow found no matching paid rows and the process returned
exit 3 with `status: "failed"`. No balance was reported.

Both original ledgers repeated the first row. We added two inputs where
the duplicate appeared later. A nine-row file repeats sale `K-03` and
an excluded pending record. Its net is 3,742 cents. A ten-row file repeats
refund `0042` three times, repeats a void record and includes `92` once
paid and once pending. Its net is 700 cents. Keeping the leading zeroes
matters: `42` and `0042` are different strings.

| Request and grant | Original pair, seeds 42 / 17 | New pair, seeds 42 / 17 |
| --- | ---: | ---: |
| Original, workspace | [2/2](scoped-ledger-control-16k.json) / [2/2](scoped-ledger-control-16k-seed17.json) | [1/2](scoped-ledger-transfer-control-16k.json) / [1/2](scoped-ledger-transfer-control-16k-seed17.json) |
| Original, `review.json` | [1/2](scoped-ledger-16k.json) / [1/2](scoped-ledger-16k-seed17.json) | [1/2](scoped-ledger-transfer-16k.json) / [1/2](scoped-ledger-transfer-16k-seed17.json) |
| Extra instructions, `review.json` | [2/2](scoped-ledger-guided-16k.json) / [2/2](scoped-ledger-guided-16k-seed17.json) | [2/2](scoped-ledger-transfer-guided-16k.json) / [1/2](scoped-ledger-transfer-guided-16k-seed17.json) |

In the new refund case both workspace runs proposed `92` and both
restricted runs proposed an empty string. The extra instruction was:

> Compare the first column of all rows whose status is paid, including
> both sales and refunds. Ignore void and pending rows. Copy a repeated
> id exactly. The value must be nonempty.

At seed 42 the agent first wrote `92`, received a verified shape check,
hit the output limit and then wrote `0042`. We matched both write hashes
to the corresponding checks. The Flow read the final bytes and counted
three paid copies. At seed 17 the proposal stayed `92`. The count
succeeded with one match. The next assertion failed. All seven misses
in the table ended with exit 3 and no accepted balance.

**Change just the contract.** The [additional assertion](../../examples/slm/check-ledger-id.json)
rejects `null` and `""` during `task_check`, while a repair is still
possible. We used the original prompt, `--write-path review.json`, the
same required Flow and this assertion on all four inputs. The model
passed **[4/4 at seed 42](scoped-ledger-checked-16k.json)** and
**[4/4 at seed 17](scoped-ledger-checked-16k-seed17.json)**, with medians
of 4.02 and 4.29 seconds. The model saw the new assertion in its initial
instructions. Each proposal was right on the first write. None used a
repair. Each accepted result included six independently checked Flow
steps. These four inputs were known by this comparison.

Keep the required Flow. In [scripted tests](../verification/README.md#file-write-permissions)
a space, an ID paid once and a repeated void ID passed the new assertion.
The Flow rejected all three. A separate scripted provider submitted an
empty value and corrected it after the host rejected it. Only the revised
bytes reached the Flow. The [original contract](../../examples/slm/check-ledger.json)
is preserved for reproducing the other comparisons.

### Larger ledgers

We froze four more files after the small examples passed. The [generator](../../scripts/slm_tasks.py)
changes just one row in each pair: a repeated paid sale becomes a repeated
paid refund. The unique paid rows and the net stay the same. Each file
also contains two copies of a void row and an ID that occurs once paid
and once pending. We kept the original prompt, stricter contract, required
Flow and permission to write only `review.json`. Each source has its own
pinned hash.

| Data rows | Correct ID | Paid / distinct paid IDs | Net cents | Proposal at both seeds |
| --- | --- | ---: | ---: | --- |
| 32, repeated sale | `T37253` | 26 / 25 | 59,357 | `T37253`, accepted |
| 32, repeated refund | `T40642` | 26 / 25 | 59,357 | `T10141`, rejected |
| 128, repeated sale | `T65966` | 109 / 108 | 284,710 | `T30397`, rejected |
| 128, repeated refund | `T69355` | 109 / 108 | 284,710 | `T30397`, rejected |

The model passed **[1/4 at seed 42](scoped-ledger-scale-16k.json)** and
**[1/4 at seed 17](scoped-ledger-scale-16k-seed17.json)**. All eight
trials read the entire CSV in one call and passed the proposal check.
The maximum request used 3,347 input tokens in a 16K window. No generation
hit its limit. On all six misses the model selected the ID split between
paid and pending rows. The Flow counted one paid match and stopped with
exit 3. No incorrect balance was accepted. One failed run explicitly
described the pending record in its explanation of why the ID qualified.

#### Counting candidates and sorting the input

We tried two ways to help the model distinguish repeated paid records
from other repeated IDs. These are follow-ups on the same four inputs,
with the same 16K runner, thinking off, and the same required program.
The times are medians over all four tasks, including misses.

| Change from the original run | Seed 42 | Median | Seed 17 | Median |
| --- | ---: | ---: | ---: | ---: |
| None | [1/4](scoped-ledger-scale-16k.json) | 6.48 s | [1/4](scoped-ledger-scale-16k-seed17.json) | 7.47 s |
| Show the row arguments with `--slm-rows` | [1/4](scoped-ledger-scale-rows-16k.json) | 5.93 s | [1/4](scoped-ledger-scale-rows-16k-seed17.json) | 7.88 s |
| Show those arguments and require a count before writing | [1/4](scoped-ledger-counted-16k.json) | 115.98 s | [2/4](scoped-ledger-counted-16k-seed17.json) | 74.43 s |
| Sort the export by `status`, then `id` | **[4/4](scoped-ledger-sorted-16k.json)** | 6.17 s | **[4/4](scoped-ledger-sorted-16k-seed17.json)** | 6.45 s |

**Count before writing.** Showing the extra calculator arguments by
itself left every proposed ID unchanged. The model never called the
calculator in that comparison. We then added this instruction:

> Before writing, check your candidate with calculate: path=ledger.csv,
> expression=count(cents), filter={"status":"paid","id":"YOUR_ID"}.
> Replace YOUR_ID with the candidate id. If no rows match or
> selection.matched is 1, try another id. Only write an id after confirming
> at least two paid rows.

The grader required the matching count and source hash after the read
and before the first write. All four 32-row attempts supplied that
evidence. Three finished. The other wrote the correct ID and got a
positive `task_check` but ran out of steps before final verification.
None of the four 128-row attempts supplied the count. One wrote a correct
file but paused after 12 generations. The other three reached the
120-second deadline with no file. All five pauses left verification
pending and the required Flow unstarted.

The eight attempts hit the 1,024-token generation limit 23 times.
Ten calculator calls failed to parse the formula, and five tried to
count a text column with a numeric operator. In one case the model put
the path and filter inside the expression. The host calculator itself
returned the correct count in 12 direct controls: two, one or zero
matching paid rows on each of the four inputs.

**Sort before reading.** We restored the original prompt and compact
schema. Sorting a copy kept every row, including repeats, and placed the
two relevant records at data rows 11–12, 12–13, 73–74 and 77–78.
We pinned each new export separately and rechecked the sales, refunds,
counts and nets against the original. Receipts from the other order failed
the source check. All eight runs proposed the correct ID on the first
write, needed no repair and completed all six Flow tool calls. Seven read
the input once. The 128-row refund at seed 42 took 26.69 s and made eight
reads, four of them past the end of the file.

For this kind of duplicate check, use a separate sorted export if order
has no business meaning. Preserve IDs as strings and retain the original
file for comparison. The tested files have a single repeated paid ID and
at most 128 rows. The workflow still has to validate the proposal.

## Context: allocation, input and recall

Three different questions matter here:

1. **Can the server allocate the window?** The old executable requested
   32,768, 65,536 and 131,072 tokens. `/api/ps` confirmed all three and a
   short question passed on each. The same executable rejected 108,000
   bytes on stdin at all three sizes before inference. See the
   [preflight](previous-preflight.json). The native CLI now scales the
   prompt and working-context byte limits, uses a later compaction trigger
   for larger SLM sessions and allows longer cold requests above 32K.
   [Limits and overrides](../../usage.md#context-window-and-output).
2. **Does extra capacity help on short inputs?** On the old executable,
   seed 42, all three windows scored 17/19 on the main tasks and 3/6 on
   the follow-up. They missed the same five tasks as the earlier 4K/16K
   runs. The 19-case median was 2.05, 1.92 and 1.63 seconds respectively.
   These are single measurements with varying cache state.
   [32K](previous-all-32k.json) · [64K](previous-all-64k.json) ·
   [128K](previous-all-128k.json) · extra
   [32K](previous-extra-32k.json), [64K](previous-extra-64k.json),
   [128K](previous-extra-128k.json).
3. **Can the model use a nearly full window?** The
   [context benchmark](../../scripts/benchmark_slm_context.py) keeps eight
   facts fixed among increasingly many distractors. There are three single
   lookups at 5%, 50% and 95% of rows, a combination in a requested order,
   a route → station → crate lookup, an inference requiring different words
   from the source, and a follow-up for two unseen values after reopening
   the late-lookup session. Depth is measured by line position. The
   128K-sized inventory contains 8,417 lines and 336,719 UTF-8 bytes.

An inline pass requires the original prompt in history, one request, at
least 80% of the allocated window reported as input, no compaction or
omitted messages, no tools, a normal finish and an exact answer. Cached
tokens are already part of Ollama's input count. They are never added twice.
The follow-up supplies just its new question. Each format uses its own
frozen prompts. The JSON variants specify the shape and integer types,
leaving the model to supply every number. They reject wrong keys, swapped
bindings, duplicates, strings, booleans and extra fields.

### Measuring the input

The server advertises a 262,144-token model limit. The largest allocation
tested here was 131,072. To cross-check the input sizes, we separately
encoded each inventory with the [published LFM3 tokenizer](https://huggingface.co/LiquidAI/LFM3-1.7B/blob/f72dfe953f534820b0cbbbff63b003fd2d43ced5/tokenizer.json)
using `tokenizers` 0.23.1, `add_special_tokens=False`. Decoding reproduced
the exact bytes. SHA-256 of `tokenizer.json`:
`7e226e34bface23ccf6e495d157bf77186c1c30a7659880e1a8994db528c3701`.
Neither the tokenizer nor the weights are part of the package.

| Window | Rows | Source bytes | Source tokens | Source / allocation | Early, middle and late depot lines |
| --- | ---: | ---: | ---: | ---: | --- |
| 16,384 | 1,044 | 41,799 | 14,619 | 89.23% | 53, 523, 992 |
| 32,768 | 2,097 | 83,919 | 29,361 | 89.60% | 105, 1,049, 1,993 |
| 65,536 | 4,204 | 168,199 | 58,859 | 89.81% | 211, 2,103, 3,994 |
| 131,072 | 8,417 | 336,719 | 117,841 | 89.91% | 421, 4,209, 7,997 |

These are raw file counts. The runner also sees the instructions, chat
template and question. For example, at 32K the initial named lookup used
29,402 tokens in the user message and Ollama reported 29,453 tokens for
the full input. At 128K the three depot records began at 4.99%, 50.00%
and 95.00% of source tokens, measured from their line starts.

### Filled windows after the workflow fix

`cc19f1c8` sent the inventory inline and requested named integer fields.
The seven questions at each size used seed 42, thinking off, a one-step
limit and 128 output tokens. All **28** questions retained the full
input, including the four follow-ups after reopening a saved session.
All 28 produced valid JSON. Only the `exact` check failed on the misses.

| Window | Passed | Input tokens per request | First question | Median of next six | Seven questions | Peak CLI working set |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [16K](final-inline-named-16k.json) | 5/7 | 14,711–14,779 | 14.17 s | 1.60 s | 24.67 s | 9.96 MiB |
| [32K](final-inline-named-32k.json) | 4/7 | 29,453–29,521 | 33.52 s | 2.02 s | 46.53 s | 9.91 MiB |
| [64K](final-inline-named-64k.json) | 4/7 | 58,951–59,020 | 104.73 s | 5.98 s | 141.75 s | 10.18 MiB |
| [128K](final-inline-named-128k.json) | 2/7 | 117,933–118,002 | 328.81 s | 9.96 s | 390.25 s | 11.31 MiB |

The first question reused zero tokens at each size. Subsequent questions
shared a large prefix: at 128K Ollama reused 115,885–115,896 input
tokens per request. Allow for the first-question cost when changing
documents. The CLI working set excludes the separate Ollama process.

The named lookups at 5%, 50% and 95% and their combination passed through
64K. Only 16K got the two-step route lookup right. At 128K the early and
middle lookups passed, but the late lookup returned Aspen's crate `854603`
under the key `Willow`. On the 64K follow-up, the model exchanged the two
station numbers and used them as crate numbers. At every size it missed
both the inference and the follow-up. The source was still in the session,
no messages were omitted and there were no compactions.

### Filled-document controls

These are `probe` measurements at seed 42. Each cell links to all seven
outcomes. The plain-text thinking runs at 32K and above used one step with
a 1,024-token output allowance. Both JSON formats used one step, thinking
off and 128 output tokens. Named fields remove the requirement to preserve
array order; they test binding each value to the correct entity.

| Window | Plain, thinking on | One JSON array | Named JSON fields | Named input tokens | Named median after first |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16K | [4/7](probe-on-16k.json)¹ | [2/7](probe-single-structured-16k.json) | [5/7](probe-single-named-16k.json) | 14,711–14,779 | 1.63 s |
| 32K | [4/7](probe-single-thinking-32k.json) | [0/7](probe-single-structured-32k.json) | [4/7](probe-single-named-32k.json) | 29,453–29,521 | 2.23 s |
| 64K | [4/7](probe-single-thinking-64k.json) | — | [4/7](probe-single-named-64k.json) | 58,951–59,020 | 5.87 s |
| 128K | [1/7](probe-single-thinking-128k.json) | — | [2/7](probe-single-named-128k.json) | 117,933–118,002 | 9.72 s |

¹ The 16K plain control allowed three steps and 512 output tokens per
request. Multi-request completions receive no full-input credit. The
thinking-off plain controls at [16K](probe-off-16k.json) and
[32K](probe-off-32k.json) scored 0/7 each. Earlier controls at
[4K](previous-inline-4k.json) and [16K](previous-inline-16k.json) used
128 output tokens. Both scored 0/7. Five more
[4K instruction and sampling variants](short-system-probes.json) yielded
0/35 at one step and 128 tokens. Three recorded prompts contain `?e`
where the shell replaced `μe`; the file preserves what was sent.

At 32K and 64K the thinking runs passed all three single lookups and the
route trace. Named fields passed the three lookups and the combination.
At 128K thinking passed only the early lookup; named fields passed early
and middle. On the late lookup the model filled the correct field with
the middle depot's value. All 42 of these larger-window thinking and
named-field runs retained the source without compaction. Reopening retained
up to 118,002 input tokens and still produced a wrong or incomplete answer.

The first thinking requests took 111 s at 64K and 346 s at 128K. Later
medians were 35.45 s and 47.91 s. The first 128K named-field request
already reused 115,951 input tokens, so its 9.38 s does not measure cold
prefill. Ollama reported 1,294,435,614 / 1,632,632,831 / 1,901,068,287
bytes of GPU-resident allocation at 32K / 64K / 128K on this RTX 4050
Laptop GPU (6,141 MiB). Those values exclude other uses of GPU memory.
The sampled Windows CLI peak working set was below 12 MiB on these
42 trials. The server and the CLI run in separate processes.

### Two ways to read the same file at 4K

On `cc19f1c8`, the fastest successful lookups came from **retrieval with
named fields**. Only the model-directed search found the bicycle supplies.
Every row uses the same 336,719-byte inventory and seed 42. The first
row is the full-document comparison. `Input / output` sums reported tokens
over all requests, including cached input and reasoning.

| Access and format | Runner | Output limit per request | All required lines | Passed | Model requests | Input / output | Total time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Inline, named](final-inline-named-128k.json) | 128K | 128 | 7/7 | 2/7 | 7 | 825,622 / 130 | 390.25 s |
| [Retrieve, plain](final-retrieve-128k.json) | 4K | 128 | 6/7 | 0/7 | 6 | 1,290 / 402 | 10.31 s |
| [Retrieve, named](final-retrieve-named-128k.json) | 4K | 128 | 6/7 | 6/7 | 6 | 1,342 / 108 | 5.00 s |
| [Retrieve, plain, thinking on](final-retrieve-thinking-128k.json) | 4K | 1,024 | 6/7 | 6/7 | 6 | 1,250 / 1,660 | 36.53 s |
| [Search, plain, thinking on](final-search-thinking-128k.json) | 4K | 1,024 | 7/7 | 7/7 | 25 | 22,986 / 4,994 | 111.45 s |

The three retrieval runs selected the same source lines. Named-field
requests used 175–366 input tokens each. Without a schema or thinking,
five replies included the expected string within a longer explanation;
the route lookup exhausted its single generation. The grader never
extracts substrings from prose. With a schema or thinking, all six
questions with matching evidence passed, including the follow-up. The
seventh question had no distinctive match, so the host skipped inference.

Search had eight steps per question and made 18 successful `search_files`
calls. For the route it found the assignment on line 1,347, followed
station `93512` to line 5,724 and returned `872051`. For the tire question
it tried six searches, finding `spare` and `inner tube` on line 3,199.
That turn took 25.72 s and compacted once, with up to seven earlier
messages omitted from a later request. Search scoring requires evidence
in the current turn and allows compaction. The 7/7 result measures a
tool-assisted workflow with several calls and a larger output allowance.
It is one run on a structured inventory.

`--retrieve inventory.txt --tools none` explicitly authorizes one local
read per question. The host selects rare matching terms and follows at
most one shared identifier. The grader checks the file hash, actual
excerpts in the saved request, line numbers, source text and answer.
`search_files` gives the model a different task: form its own searches
and inspect the hits. A search pass requires all relevant source rows in
successful calls in the current turn. Version 3 stores the actual hits.
The earlier [development search](dev3-search-thinking-128k.json) stored
depths alone, so its recorded 7/7 cannot be independently checked at the
same level. The [previous version 3 control](previous-search-strict-128k.json)
scored 0/7 with thinking off and 512 output tokens.

The inference question asks for supplies to fix a flat tire. The source
describes spare inner tubes and bicycle pumps. With no distinctive shared
term, the lexical retriever returns `retrieve_no_match` before generation.
This counts as a miss. A search agent can try synonyms, subject to its
step budget. Use [retrieval](../../usage.md#retrieve-evidence-from-one-file)
for known names and identifiers. Keep the file available for follow-ups.

The two approaches had different failure modes in development:

| 128K-sized file, 4K runner | Output allowance | All required lines | Passed | Total time |
| --- | ---: | ---: | ---: | ---: |
| [Retrieve, plain](dev3-retrieve-128k.json) | 128 | 6/7 | 0/7 | 11.87 s |
| [Retrieve, named](dev3-retrieve-named-128k.json) | 128 | 6/7 | 6/7 | 5.27 s |
| [Retrieve, plain, thinking](dev4-retrieve-thinking-128k.json) | 1,024 | 6/7 | 6/7 | 42.94 s |
| [Search, thinking](dev4-search-thinking-128k.json) | 1,024 | 6/7 | 6/7 | 149.22 s |
| [Search, thinking](dev6-search-thinking-128k.json) | 1,024 | 7/7 | 7/7 | 127.03 s |

Switching the response format on `dev3` changed which answers passed
even though the same six questions had evidence available. In the `dev6`
search run the model tried `spare` and `inner tube` after literal terms
missed. In the earlier `dev4` run it ran out of context during the same
question. The totals include failures and exclude runner warm-up.

### Query expansion and citations

**LFM3 was better at pointing to a matching line than copying the crate
number from it.** It also cited products that did not answer the question.
Use the [Python example](../../usage.md#look-up-a-cited-line) to find
candidates for review. It is separate from native `--retrieve`.

The [first set](../../scripts/benchmark_slm_lookup.py) repeats the Juniper
and flat tire questions on the original 8,417-line file. For eight other
questions we replaced six ordinary records with product descriptions.
Two questions ask for items missing from the file. A separate six-question
set uses four different products and two more missing items. We froze
those questions before the initial inventory comparison. We then reused
both sets to test the copy instruction and citations.

Each cell gives **seed 42 / seed 17**. “Rows” counts questions for which
the correct line reached the model. “Answered” requires the correct crate
and evidence. “Withheld” counts correct abstentions on absent products.
The last two columns include failures. Times sum CLI invocations and
exclude runner warm-up and the Python caller's own work.

| Ten questions | Rows / 8 | Answered / 8 | Withheld / 2 | Passed | Requests | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Generic integer field | 5 / 5 | 5 / 5 | 1 / 1 | [6/10](scoped-lookup-4k.json) / [6/10](scoped-lookup-4k-seed17.json) | 14 / 14 | 11.705 / 13.656 |
| Inventory, nullable crate | 8 / 8 | 3 / 3 | 1 / 2 | [4/10](scoped-inventory-4k.json) / [5/10](scoped-inventory-4k-seed17.json) | 18 / 17 | 15.795 / 18.234 |
| Add copy instruction | 8 / 8 | 4 / 4 | 1 / 2 | [5/10](scoped-inventory-copy-4k.json) / [6/10](scoped-inventory-copy-4k-seed17.json) | 18 / 17 | 17.921 / 17.672 |
| Cite line, host reads crate | 8 / 8 | 8 / 8 | 0 / 1 | [8/10](scoped-inventory-cite-4k.json) / [9/10](scoped-inventory-cite-4k-seed17.json) | 18 / 17 | 15.532 / 16.875 |

| Six different questions | Rows / 4 | Answered / 4 | Withheld / 2 | Passed | Requests | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Generic integer field | 2 / 2 | 2 / 2 | 1 / 1 | [3/6](scoped-lookup-transfer-4k.json) / [3/6](scoped-lookup-transfer-4k-seed17.json) | 8 / 8 | 7.234 / 7.657 |
| Inventory, nullable crate | 3 / 3 | 2 / 1 | 1 / 2 | [3/6](scoped-inventory-transfer-4k.json) / [3/6](scoped-inventory-transfer-4k-seed17.json) | 10 / 9 | 9.203 / 8.578 |
| Add copy instruction | 3 / 3 | 2 / 1 | 1 / 2 | [3/6](scoped-inventory-copy-transfer-4k.json) / [3/6](scoped-inventory-copy-transfer-4k-seed17.json) | 10 / 9 | 10.187 / 9.688 |
| Cite line, host reads crate | 3 / 3 | 3 / 3 | 0 / 1 | [3/6](scoped-inventory-cite-transfer-4k.json) / [4/6](scoped-inventory-cite-transfer-4k-seed17.json) | 10 / 9 | 9.438 / 9.282 |

The [helper](../../scripts/slm_lookup.py) makes one private copy of the
file. Only an initial `retrieve_no_match` before inference allows a retry.
That happened on eight questions in the first set and four in the second.
One tool-free request asks for alternate terms without the file; the
helper validates the terms and makes one more lookup in the same copy.
Each invocation uses a fresh session, 4K, thinking off, one step, no tools,
no model retries and at most 128 output tokens. The instructions and
schemas supply no expected line numbers or crate codes.

- **Terms.** Generic expansion recovered four of the six new products in
  the first set. It suggested `umbrella` for `umbrellas` and missed the
  flashlights entirely. Underscores in the tire suggestions failed
  validation. The inventory version asks for physical products and adds
  regular English word variants. This also changed the answer prompt and
  schema, so the comparison tests the combined changes.
- **Extraction.** In the initial inventory runs on the ten questions,
  seven of ten unsupported values were excerpt line numbers. Asking the
  model to copy digits after `crate` recovered the rain question at each
  seed. Switching to citations kept the same retrieved rows as the initial
  inventory version in both sets, even though generated terms sometimes
  differed. For the flat tire, the model returned `{"line":3199}` and the
  host read `827546` from that exact row. This took two requests in 1.81
  and 2.16 seconds. The host keeps the raw response separate.
- **Relevance.** Every strategy chose bicycle pumps for a question about
  securing a bicycle to a rack. The first lookup matched “bicycle”, so
  expansion never ran. The locks were on line 7,071. For the missing
  charger and batteries, direct inventory answers correctly returned
  `null` at both seeds. Citation mode picked the flashlights and
  thermometers instead. Every cited number came from its source line,
  including these wrong selections. Inspect the excerpt before using it.

## What was checked

- [Short tasks](../../scripts/benchmark_slm.py): the frozen 11 development
  and eight transfer cases have the same seven tools as the previous
  comparisons. Six extra cases stay separate. The 17 overlapping read-only
  cases omit `--tools` and require exactly five read-only built-ins. Each
  test has eight model steps, zero retry or step extensions, a 45 s request
  deadline and a 75 s turn deadline.
- [Supervised tasks](../../scripts/benchmark_slm_tasks.py): task-specific
  tools, 12 steps, 22 shared model requests, 131,072 charged tokens, one
  model slot, 60 s requests, 120 s turns and no retry or step extensions.
  Fixtures and [independent references](../../scripts/slm_tasks.py) use
  exact decimal arithmetic, exhaustive enumeration for six jobs and
  bounded read-only SQLite queries on unseen rows. No shell, network or
  extension tool is granted. The grader inspects completed effects, file
  bytes, page hashes, read-only child work and successful collection of
  their reports. Two child tasks can progress with one model slot.
- [Invoice](../../scripts/benchmark_slm_invoice.py): one repeated project,
  seeds 42 and 17 at 4K and 16K. Passing requires a completed run and
  verified receipt, correct source and output bytes, ordered calculation,
  write and check, and a literal status response. The
  host checks the exact rational result independently. See
  [acceptance contracts](../../docs/ACCEPTANCE.md).
- [Lookup](../../scripts/benchmark_slm_lookup.py): each question allows
  up to two model requests. We checked all 128 trials against the file
  hashes, prompt hashes, flags, generated terms, exact excerpts, answers
  and runner settings. A missing item earns credit for a clean second
  no-match or an explicit `null` with valid source evidence. Invalid terms,
  missing receipts, an unsupported number or a transport failure earn no
  credit. The grader checks the intended product separately from the host's
  extraction.
- Five [reply checks](../../docs/ACCEPTANCE.md#checking-the-final-answer)
  repeat tasks with a pinned output pattern and one permitted correction.
  The host hashes the submitted bytes and closes root tools for a
  format-only repair. A well-formed answer still needs a separate
  correctness check. The grader checks both, plus the original workflow.

### Reproduce a comparison

From `mue/`, or the root of the extracted archive, use Python 3.11 or
newer. These commands use the saved reports and no model server:

```sh
python scripts/slm_reports.py --details
python scripts/slm_reports.py --case trace --details --usage
python scripts/slm_reports.py --case control_calls --details --usage
python scripts/slm_reports.py --case two_sources --details --usage
python scripts/slm_reports.py --build release --case two_sources --details
python scripts/slm_reports.py --build scoped --case port_adapter --details --usage
python scripts/slm_reports.py --build scoped --case late_refund --details --usage
python scripts/slm_reports.py --build scoped --case refund_128 --details --usage
python scripts/slm_reports.py --build scoped --case inference --details --usage
python scripts/slm_reports.py --build scoped --case charger --details --usage
python scripts/test_slm_benchmark.py -q
python scripts/test_slm_wide.py -q
```

`--usage` counts attempts, including interrupted requests. Token totals
use only reported counts, including reused input tokens once. A partial
count omits unavailable usage. The peak input and output limit hits use
per-request records where available. The elapsed totals include misses
and exclude warm-up.

Live commands below assume a source checkout with a release build and
`lfm3:latest` installed on the local Ollama service. In a package, add
`--exe ./mue.exe` on Windows or `--exe ./mue` elsewhere. Run one command
at a time: changing the context changes the shared runner. Choose fresh
output paths. Exit 1 can mean that grading found misses. Inspect each
JSON report, including any `stopped` marker. Use `--seed 17` for a second
seed or omit `--thinking enabled` for the preset default.

```sh
python scripts/benchmark_slm.py --mode slm --suite all --out work/short.json
python scripts/benchmark_slm_tasks.py --suite validation --out work/validation-control.json
python scripts/benchmark_slm_tasks.py --suite validation --restrict-writes --out work/validation-restricted.json
python scripts/benchmark_slm_tasks.py --suite validation --thinking enabled --out work/validation.json
python scripts/benchmark_slm_tasks.py --suite c_api --out work/c-api.json
python scripts/benchmark_slm_tasks.py --suite c_api_guided --out work/c-api-guided.json
python scripts/benchmark_slm_tasks.py --suite c_api_guided --restrict-writes --out work/c-api-restricted.json
python scripts/benchmark_slm_tasks.py --suite challenge --thinking enabled --out work/challenge.json
python scripts/benchmark_slm_tasks.py --suite validation --case energy --case assign --thinking enabled --output-tokens 2048 --out work/validation-longer.json
python scripts/benchmark_slm_tasks.py --suite challenge --case reconcile --case order --thinking enabled --output-tokens 2048 --out work/challenge-longer.json
python scripts/benchmark_slm_tasks.py --suite formulas --out work/formulas.json
python scripts/benchmark_slm_tasks.py --suite readback --out work/readback.json
python scripts/benchmark_slm_tasks.py --suite checked --slm-rows --out work/checked.json
python scripts/benchmark_slm_tasks.py --suite net --slm-rows --out work/net.json
python scripts/benchmark_slm_tasks.py --suite net_guided --slm-rows --out work/net-guided.json
python scripts/benchmark_slm_tasks.py --suite ledger --out work/ledger.json
python scripts/benchmark_slm_tasks.py --suite ledger --restrict-writes --out work/ledger-restricted.json
python scripts/benchmark_slm_tasks.py --suite ledger_guided --restrict-writes --out work/ledger-guided.json
python scripts/benchmark_slm_tasks.py --suite ledger_transfer --out work/ledger-transfer-control.json
python scripts/benchmark_slm_tasks.py --suite ledger_transfer --restrict-writes --out work/ledger-transfer.json
python scripts/benchmark_slm_tasks.py --suite ledger_transfer_guided --restrict-writes --out work/ledger-transfer-guided.json
python scripts/benchmark_slm_tasks.py --suite ledger_checked --restrict-writes --out work/ledger-checked.json
python scripts/benchmark_slm_tasks.py --suite ledger_scale --restrict-writes --out work/ledger-scale.json
python scripts/benchmark_slm_tasks.py --suite ledger_scale --slm-rows --restrict-writes --out work/ledger-scale-rows.json
python scripts/benchmark_slm_tasks.py --suite ledger_counted --slm-rows --restrict-writes --out work/ledger-counted.json
python scripts/benchmark_slm_tasks.py --suite ledger_sorted --restrict-writes --out work/ledger-sorted.json
python scripts/benchmark_slm_lookup.py --out work/lookup.json
python scripts/benchmark_slm_lookup.py --inventory --no-copy-hint --out work/inventory.json
python scripts/benchmark_slm_lookup.py --inventory --out work/inventory-copy.json
python scripts/benchmark_slm_lookup.py --inventory --cite --out work/inventory-cite.json
python scripts/benchmark_slm_lookup.py --inventory --cite --transfer --out work/inventory-cite-transfer.json
python scripts/benchmark_slm_context.py --size 131072 --single --named --out work/inline.json
python scripts/benchmark_slm_context.py --size 131072 --single --named --access retrieve --out work/retrieve.json
python scripts/benchmark_slm_context.py --size 131072 --access search --thinking enabled --output-tokens 1024 --out work/search.json
```

For each lookup command, `--transfer` selects the separate six questions.
The three context commands generate the same bytes. Change `--size` to
`16384`, `32768` or `65536` for smaller inventories. The last two commands
always use a 4,096-token runner. See [other live suites](../../usage.md#evaluate-the-engine-itself)
and [runtime verification](../verification/README.md#file-write-permissions).

## Research behind the tests

- [Anthropic's guide to agent evaluations](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
  describes grading the environment outcome separately from the actions.
  We record both, repeat configurations and test fresh inputs as well as
  known failures. We require specific steps when the user asked for them.
- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
  describes placing explicit checks between workflow steps. We tested the
  model's ability to find and check a candidate separately from the required
  host workflow. [CRITIC](https://arxiv.org/abs/2305.11738) motivated giving
  the model a way to check a candidate against tool results before writing.
  [Table Meets LLM](https://arxiv.org/abs/2305.13062) studies how presenting
  tables affects results. The ledger tests vary one feature of the export:
  row order. These are local experiments on a different model and workload.
- The [JSON Schema `enum` reference](https://json-schema.org/understanding-json-schema/reference/enum)
  describes how to list exact argument choices. The [MCP tool specification](https://modelcontextprotocol.io/specification/2025-06-18/server/tools#security-considerations)
  also calls for enforcing access controls and validating inputs where
  tools execute. Here the CLI advertises the allowed paths and the native
  writers check them independently. These trials used no MCP server.
- Ollama's [context guidance](https://docs.ollama.com/context-length),
  [thinking controls](https://docs.ollama.com/capabilities/thinking)
  and [structured output examples](https://docs.ollama.com/capabilities/structured-outputs)
  informed three separate checks: query the actual runner allocation, set
  `think` explicitly and validate the response against the requested
  fields. The inventory tests also check each value against its source.
- [Liquid AI model card](https://huggingface.co/LiquidAI/LFM3-1.7B),
  [thinking](https://docs.liquid.ai/lfm/key-concepts/thinking.md),
  [tool use](https://docs.liquid.ai/lfm/key-concepts/tool-use.md) and
  [agent harnesses](https://docs.liquid.ai/examples/agent-harnesses.md):
  preserve complete tool exchanges and compare reasoning settings on real
  tasks. Ollama's [renderer](https://github.com/ollama/ollama/blob/v0.40.25/model/renderers/lfm3.go)
  and [parser](https://github.com/ollama/ollama/blob/v0.40.25/model/parsers/lfm3.go)
  explain the XML call format and why untagged prose can appear even with
  thinking disabled. μe leaves submitted text intact.
- [Lost in the Middle](https://arxiv.org/abs/2307.03172),
  [RULER](https://arxiv.org/abs/2404.06654) and
  [NoLiMa](https://arxiv.org/abs/2502.05167) motivate varying evidence
  position, testing multi-record recall and removing literal matches.
  This synthetic inventory is a separate workload. The inline prompt
  follows [long-context guidance](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/long-context-tips.md)
  by placing the question after the data.
- [Lucene's IDF discussion](https://lucene.apache.org/core/10_3_2/core/org/apache/lucene/search/similarities/BM25Similarity.html)
  and [common-word filtering](https://www.elastic.co/guide/en/elasticsearch/reference/current/analysis-stop-tokenfilter.html)
  inform the local ranker. It uses integer log weights and line frequency,
  ignoring ubiquitous terms. It has no embedding model or persistent index.
- [Query Expansion by Prompting Large Language Models](https://arxiv.org/abs/2305.03653)
  motivated asking for alternative words when lookup finds no evidence.
  [Elasticsearch's stemming guide](https://www.elastic.co/docs/reference/text-analysis/analysis-stemmer-tokenfilter)
  describes reducing word variants to a common form. The Python example
  adds a small set of regular English plurals and singulars to the query.
  It leaves the source and the native retriever unchanged.
- [Liquid AI's structured output guide](https://docs.liquid.ai/deployment/on-device/llama-cpp/structured-output.md)
  recommends compact schemas, explicit field instructions and host validation.
  [SQuAD 2.0](https://arxiv.org/abs/1806.03822) motivates testing questions
  without answers, including plausible distractions. [ALCE](https://arxiv.org/abs/2305.14627)
  evaluates citations separately from answer quality. The local evaluator
  checks the referenced line, the requested item and the extracted value.
