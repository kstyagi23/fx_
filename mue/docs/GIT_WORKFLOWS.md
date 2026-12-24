# Milestones, verification, and publication

```sh
mue run --swarm --git-policy my-git-policy.json \
  --flow examples/flows/checkpoints.json \
  --flow examples/flows/verify-and-publish.json \
  "Implement the change. Call milestone at meaningful boundaries, then finish."
```

Adapt [the example policy](../examples/git-policy.json) to the project and
intended remote/branch. It pins required commands before work starts. Resume
uses the saved policy; policy changes require a new run.

## Workspaces and checkpoints

Git runs start from a clean committed baseline in an owned branch/worktree
under the repository's common Git directory. The source checkout remains
available for the user's work. Writable descendants get their own worktrees.

The worker calls `milestone` with a short summary. The supervisor captures the
parent commit, exact tree, and a bounded diff, then parks that worker. The
checkpoint workflow invokes a read-only reviewer. Its structured decision
either supplies a commit message or sends revision feedback to the worker.

`git_checkpoint` requires the reviewed parent/tree to still match. It stages
only the owned project through a private index, records an intent, creates a
deterministically identified commit, and updates the ref with an expected-parent
check. A recovered operation reconciles its commit instead of creating another.

`git_integrate` merges a recorded child commit into the clean run branch.
Conflicts are returned as work to resolve. Final verification requires recorded
child contributions to be ancestors of the candidate.

## Completion gate

`git_verify` checks the exact clean candidate in a separate checkout. Receipts
bind its commit/tree, required-suite digest, workset fingerprint, and mutation
revision. Checks have bounded output and explicit deadlines. Their tracked
source must remain unchanged.

The final Flow invokes a read-only finisher only after verification passes.
`git_publish` independently validates the host-produced evidence and quiescent
workset, then pushes the explicit commit to the pinned remote/ref. It uses an
ordinary fast-forward push. A lost acknowledgment is reconciled against the
remote ref before another attempt.

New writes, changed task ownership/generation, changed requirements, or a
different candidate invalidate the gate. A publishing run is successful only
when its final candidate is verified and published. Generated Flow conditions
cannot manufacture that receipt.

If a required workflow has failed, been disabled or been cancelled, the
supervisor blocks `git_publish` even if the candidate passed `git_verify`
earlier. A later failure cannot retract an earlier push. Order any required
reviews before the publishing step. Use `required: false` for a reminder
or other workflow that an agent can safely cancel.

The sample finalization flow has at most four activations. Failed checks return
diagnostics to the root for bounded repair; the root remains within the same
run-wide budget.

## Replay and host boundaries

Commit and push operations have explicit reconciliation contracts. Verification
is replayable only when every user-pinned check declares `replay_safe:true`.
Otherwise an interrupted suite reports uncertainty. Completed receipts are
preserved.

These rules govern the native Git APIs. Native shell commands still use the
host user's OS authority, as described in the standalone tool contract.
Run-owned worktrees and verification artifacts remain available for inspection.
