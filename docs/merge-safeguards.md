# Merge safeguards

## GitHub ruleset

The active [Default ruleset](https://github.com/dee-pat/bond_management/rules/21710996)
protects the repository's default branch, `main`. It requires changes to go
through a PR, blocks force pushes and branch deletion, and applies to everyone,
including repository administrators. The ruleset has no bypass actors.

Before GitHub allows a merge, the PR must be up to date with `main`, have its
review conversations resolved, and pass these four checks.

| Workflow | Required checks |
| --- | --- |
| `ci.yml` | `Server`, `UI (Playwright)` |
| `linter.yml` | `Frappe Linter`, `Vulnerable Dependency Check` |

## Merge contract

The merge command uses the repository resolved from `origin`. It requires a
matching push destination, a clean checkout, and an open, mergeable, non-draft
PR targeting `main`. The PR head must contain the current `main` tip, and all
four checks above must report success from GitHub Actions on that exact head.

The PR preflight also requires `Migration lifecycle` when the PR touches
the opt-in workflow's paths or GitHub reports that check on the PR head.

After GitHub confirms the merge, the verifier uses the reported merge SHA for
both workflows. It accepts only `push` runs on `main` for that SHA and checks
the required jobs for each workflow's latest run attempt. Job status can lag
workflow status, so pending jobs are polled within the same timeout. The
opt-in lifecycle workflow has its own trigger and does not gate this handoff.

## Install and run

Install the hook once per clone with `scripts/install-hooks.sh`. It rejects
push updates to `refs/heads/main` locally, before GitHub receives them, and
allows pushes to feature branches. GitHub enforces the ruleset even when the
local hook is absent. The installer preserves existing custom hooks.

Run a read-only preflight before an authorized merge. Then use the same command
without `--check-only` to merge and wait for CI.

```bash
python3 scripts/merge-pr.py 123 --check-only
python3 scripts/merge-pr.py 123
```

The merge uses a head-matched merge commit and fast-forwards local `main`.
After CI passes, it cleans up merged branches from the PR in this repository.
It preserves branches with unmerged work, foreign branches, and branches in
other worktrees. Remote deletion uses a lease to guard against concurrent edits.

## Recover and roll out

The default CI timeout is 30 minutes. Set `--ci-timeout` in seconds to change it.
A failed preflight stops the merge. If synchronization, CI, or cleanup fails
after GitHub confirms the merge, retry with `--resume` after addressing the
failure. Resume takes the merge SHA from GitHub and skips the merge operation.
If a partial workflow rerun omits a required job, rerun the entire workflow.
The preflight checks the current base immediately before the merge command.
GitHub branch protection is the enforcement point for changes to the base or
required checks between preflight and merge.

The lint gate runs the offline safeguard tests. They cover the hook, branch
preservation, and exact-commit CI selection, waiting, failure, and timeout.
Each clone can install the hook after adoption. To roll back, revert the
safeguards change and remove the installed hook if it matches the supplied copy.

Source [Frappe Agent Kit merge safeguards](https://github.com/dee-pat/frappe-agent-kit/blob/c7b283a804a3c763b588a1712bbf1e84a94f6d93/templates/private-app/docs/merge-safeguards.md).
