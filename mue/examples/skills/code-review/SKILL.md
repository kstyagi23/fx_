---
name: code-review
description: Review code changes for correctness, regressions, and missing tests. Use when the user asks for a code review.
license: Apache-2.0
---
# Code review

1. Inspect the changed files and the surrounding implementation.
2. Read `references/checklist.md` with `skill_read` before evaluating the change.
3. Focus on demonstrable bugs, unsafe behavior, and missing regression tests.
4. Cite the relevant file and line for each finding. Explain the actual impact.
5. Do not modify files unless the user explicitly asks for fixes.

If no actionable findings remain, say so and identify any verification limits.
