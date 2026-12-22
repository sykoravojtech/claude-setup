---
name: post-merge-cleanup
description: >-
  Use immediately after a PR merges — verify the merge actually landed and the work is
  genuinely finished, then tear down the worktree and local branch. Also use for the
  periodic sweep: "clean up my worktrees", "which branches can I delete", "did that
  actually land", "is everything from PR #N in main". NOT for deciding how to integrate a finished
  branch (→ superpowers:finishing-a-development-branch) or for pre-PR checks
  (→ finalizing-pr).
---

# Post-Merge Cleanup

**Announce:** "Using post-merge-cleanup to verify the merge landed and clear the worktree."

Merging is not landing. The PR page says `Merged` the moment the button is pressed — before
CI has run on the base branch, and regardless of whether the worktree still holds work that
never made it into the PR. This skill closes that gap, then reclaims the workspace.

`superpowers:finishing-a-development-branch` deliberately stops at "PR created — keep the
worktree." Nothing in that flow ever comes back. This is the missing return trip.

## Two modes

| Mode | Trigger | Scope |
|---|---|---|
| **Single** | A PR just merged | That one PR and its worktree |
| **Sweep** | "clean up worktrees", periodic hygiene | Every worktree in the repo |

Sweep starts by running the audit script; Single skips straight to Step 1.

```bash
~/.claude/skills/post-merge-cleanup/scripts/audit-worktrees.sh [repo-path]
```

Read-only. Prints every worktree with its PR state and a verdict. Removes nothing — it
exists so teardown is decided against facts, not against "the PR looks merged."

In sweep mode, also check the repo's own auto-delete setting once:

```bash
gh api repos/<org>/<repo> --jq .delete_branch_on_merge
```

If `true`, GitHub deletes each head branch itself at merge time — this skill's remote-delete
step (Step 3) is normally a no-op there. If `false`, nothing deletes the remote branch unless
this skill does it, and merged branches accumulate on `origin` indefinitely. Don't assume
either way — check it, per repo, per run. A human can flip this setting.

Flipping it to `true` is not retroactive. It only deletes branches merged from that point on;
every branch already on `origin` stays. Read `true` as "the remote delete is a no-op for THIS PR",
never as "the remote is tidy".

## Step 1 — Confirm it actually landed

Four questions. All four must be yes before anything is removed.

```bash
gh pr view <N> --json state,mergedAt,mergeCommit,headRefOid,baseRefName
git fetch origin <base> --quiet
git merge-base --is-ancestor <mergeCommit-oid> origin/<base> && echo "on base"
gh run list --commit <mergeCommit-oid> --limit 5
```

1. **PR state is `MERGED`** — not `CLOSED`, which looks similar in passing.
2. **The merge commit is an ancestor of the base branch.** `merge-base --is-ancestor`
   answers this; a `Merged` badge does not.
3. **Checks on the merge commit are green.** A PR whose checks passed on the *branch* can
   still break the base. A pending check
   reads as UNSTABLE, which is not the same as failing.
4. **The branch tip equals the PR's `headRefOid`.** If they differ, commits were made locally
   after the PR's last push and **were never merged**. Stop — that work is about to be deleted.

Any no → report it and stop. Do not remove the worktree; it is the only copy of whatever is
missing.

## Step 2 — Confirm the work is finished, not just merged

Merged ≠ done. Before reclaiming the workspace:

- **Nothing uncommitted.** `git -C <worktree> status --porcelain` must be empty. Untracked
  scratch files are common and usually disposable — but *look* before assuming, and say what
  you are discarding.
- **The plan's checkboxes.** If the work was driven by a plan or a multi-PR sequence, is this
  PR the last one? Unticked boxes mean the workstream continues, even if this worktree is done.
- **Deferred items.** Grep the merged diff for `TODO`, `FIXME`, `FOLLOWUP` introduced by this
  PR. Surface them; don't silently inherit them.
- **Does it need to go live?** In many repos a merge to `main` does not deploy. If the
  deploy is a separate step, flag it as a checkpoint; never ship as a side effect of cleaning up.

## Step 3 — Tear down

Only after Steps 1 and 2 pass.

```bash
MAIN_ROOT=$(git -C "$(git rev-parse --git-common-dir)/.." rev-parse --show-toplevel)
cd "$MAIN_ROOT"                      # worktree removal must run from outside the worktree
git worktree remove "$WORKTREE_PATH"
git branch -D "$BRANCH"              # see below — -d will refuse
git push origin --delete "$BRANCH"   # default: yes — see "Skip the remote delete" below
git worktree prune
git fetch origin --prune
# Bring the local base checkout up to date so the next worktree / next task sees the merge
BASE=$(gh pr view <N> --json baseRefName -q .baseRefName)   # usually main
git checkout "$BASE"                 # MAIN_ROOT should already be on base; don't switch if dirty
git merge --ff-only "origin/$BASE"   # or: git pull --ff-only origin "$BASE"
```

**Delete the remote branch too — default yes, not unconditional.** Local teardown without
this is half the job: the branch just accumulates on `origin`, invisible until someone audits
it. Treat "PR merged" as the default trigger to delete the remote branch, same as it triggers
local teardown — but check first, same spirit as the "Never remove" list:

- **A different, currently open PR reuses this branch name.** `gh pr list --head "$BRANCH"
  --state open` — if that returns a result, this name is back in flight under a new PR;
  deleting it would delete someone's in-progress work. Skip.
- **Another worktree (anywhere in the repo) still has this branch checked out with
  uncommitted changes or is locked.** The audit script's REVIEW/LOCKED rows cover this —
  cross-check before deleting, not just the worktree you're tearing down right now.
- **It's a permanent ref**, e.g. a `deploy/*` branch or a branch that hosts PR screenshots —
  never a merge-and-delete branch in the first place.
- **The remote already lacks it.** If `delete_branch_on_merge` is `true` for the repo, GitHub
  usually beat you to it — `git push origin --delete` on an absent ref exits non-zero with
  "remote ref does not exist". That's expected, not a failure; don't retry or investigate.
- **The user says keep it for this one.** "Most of the time, yes" — it's a default, not a
  rule. If asked to leave a specific branch up (shared reference point, someone else is
  about to branch off it, a hotfix they want easy to find), leave it and say so in the report.

**Why update the local base here:** teardown without updating the main checkout leaves local
`main` behind `origin/main`. The next `feat/*` worktree (or any read of "what's on main") is
then built from yesterday's tip. Step 1 already fetched and proved the merge commit is on the
remote base — this step just fast-forwards the local base checkout to match. `--ff-only`
refuses if local base has diverged; stop and surface that instead of creating a merge commit.

**Why `-D` and not `-d`:** a squash merge replays the branch as one new commit, so the branch
is *not* an ancestor of `main` and `git branch -d` refuses it as unmerged. That refusal is
git being correct and uninformed — it cannot see the squash. `-D` is safe **only** because
Step 1 proved the content landed. Reaching for `-D` without that proof is how work
disappears. If Step 1 did not pass, the right move is to leave the branch alone.

### Never remove (worktree or local branch)

- The **main checkout** — it is not a disposable worktree.
- **Locked** worktrees (`git worktree list` marks them) — a lock is someone's explicit "leave this".
- **Detached-HEAD** worktrees — no branch to verify against, so Step 1 cannot pass.
- **Permanent refs** such as `deploy/*` — a build ref, not feature work.
- **Branches that host the screenshots in PR bodies** (for example `screenshots/*`). Deleting one
  breaks the images in the PR.
- Anything whose PR is `OPEN`. PR feedback gets fixed in that worktree.

See "Delete the remote branch too" above for the separate (shorter) skip list that applies
specifically to the remote push --delete.

## Step 4 — Report

```
PR #<N> <title> — landed
  merge commit <sha> on <base>, checks green
  removed: <worktree path>, branch <name>
  remote branch: deleted (or: skipped — <reason>, or: already gone — delete_branch_on_merge)
  local <base> fast-forwarded to <sha> (or: skipped — <reason>)
  <N> worktree(s) remain
Needs attention: <deploy pending / deferred TODOs / plan items left>
```

In sweep mode, lead with the count removed and list anything the audit marked `REVIEW` with
the reason. A `REVIEW` row is a question for the user, not a thing to resolve unilaterally.

## Rationalizations

| Excuse | Reality |
|---|---|
| "The PR says Merged, that's the whole check." | `Merged` is set at button-press. Confirm the merge commit is an ancestor of the base and its checks are green. |
| "`git branch -d` refused, so I'll force it." | Only after Step 1 proves the content landed. Squash merges always trigger that refusal, so it carries no signal — the proof has to come from the PR state and the merge commit. |
| "Just untracked files, they're scratch." | Probably. Look anyway, and say what you're discarding. A one-line list costs nothing; a deleted spike costs an afternoon. |
| "The branch tip is a bit ahead — the PR is merged, close enough." | Commits past `headRefOid` never entered the PR. Deleting the worktree deletes them. Stop and surface it. |
| "Merged to main, so it's live." | Merging is not deploying. The deploy is a separate explicit step — flag it, don't perform it as cleanup. |
| "This other worktree looks stale, I'll clear it too." | Only act on what the audit verified. Stale-looking is not merged. |
| "I'll clean up later, let me start the next task." | Later never arrives — that is how merged worktrees pile up. Do it now. |
| "The worktree is gone, so I'm done." | `git worktree prune` and `git fetch --prune` too, or stale registrations and dead remote-tracking refs pile up behind you. |
| "Fetch is enough; main will catch up later." | Later is the next worktree cut from a stale tip. Fast-forward local base in the same step — `--ff-only` so a diverged base surfaces instead of silently merging. |
| "Local branch is gone, that's the cleanup." | Local teardown is half the job. Without `git push origin --delete`, the branch sits on `origin` forever. |
| "This repo probably has delete-on-merge, GitHub handles it." | Check `delete_branch_on_merge` per run, not once ever — it is a knob someone can flip. Guessing wrong either does redundant work or silently skips real cleanup. |
| "It's `true` now, so the remote is clean." | The flip is not retroactive. `true` means Step 3 is a no-op for THIS PR, nothing more. |
