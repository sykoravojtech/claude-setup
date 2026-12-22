---
name: finalizing-pr
description: >-
  Use when work on a branch is complete and it's time to open a pull request — "make a PR",
  "let's PR this", "ship it for review", or any point where the next action is
  `gh pr create`. Runs the pre-PR ceremony: confirm the work is actually done, resolve any
  conflict with the base branch BEFORE the PR exists, review the diff, write the body,
  create, and hand back the URL. NOT for post-merge teardown (→ post-merge-cleanup) or for
  choosing whether to merge locally vs open a PR
  (→ superpowers:finishing-a-development-branch).
---

# Finalizing a PR

**Announce:** "Using finalizing-pr to get this review-ready."

A PR handed over with conflicts is not a handoff — it is a task returned with extra steps.
GitHub shows "This branch has conflicts that must be resolved", the URL is useless until
someone goes back and rebases, and the person who has to do it is the one who was told the
work was finished. Resolve first. Hand over a URL that is ready to read.

Same logic applies to CI. "The checks are running" is not a finished handoff either — it is a
coin flip you handed to the reviewer. Step 5 covers waiting for the verdict before you report
one.

## Step 1 — Is the work actually done?

Before any git ceremony:

- Everything committed — `git status --porcelain` empty. No "I'll commit the rest after."
- The full test suite passes **on this branch**, run now. A green run from before the last
  three commits proves nothing about the tree you are about to submit.
- Debug scaffolding removed: stray prints, commented-out blocks, hardcoded local paths,
  `.only` / `skip` left on tests.
- No secrets in the diff. Scan for keys, tokens, `.env` contents, real customer data.

Something fails → fix it. Do not open the PR "to get eyes on it" while it is broken, unless
the user explicitly asks for a draft.

## Step 2 — Merge the base in and resolve conflicts

```bash
BASE=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name)
git fetch origin "$BASE" --quiet
git merge-tree --write-tree "origin/$BASE" HEAD >/dev/null; echo "conflicts: $?"   # 0 = clean, 1 = conflicts
```

Clean → Step 3.

Conflicts → resolve them **now**, in this worktree:

```bash
git merge "origin/$BASE"
# resolve each file, then:
git add <files> && git commit
```

Prefer `merge` over `rebase`: the branch squash-merges into one commit anyway, so the merge
commit costs nothing and never rewrites already-pushed history.

Three things that matter while resolving:

- **Understand both sides before picking one.** A conflict means two people changed the same
  lines with different intent. `git log origin/$BASE -- <file>` tells you what the other
  intent was. Taking "ours" wholesale is how someone else's fix silently disappears.
- **Append-only files (a changelog, a journal) conflict constantly and resolve by keeping both
  sides** in chronological order — not by choosing one.
- **Re-run the test suite after resolving.** A conflict resolution is a code change, and it
  is a code change written under exactly the conditions that produce mistakes. The Step 1
  green run does not cover it.

Then re-check `merge-tree` and confirm it comes back clean.

## Step 3 — Review the diff

**Read it yourself first.** `git diff origin/$BASE...HEAD` end to end before anyone else has
to.

- Does every hunk belong to this PR? Unrelated drive-by edits belong in their own branch.
- Anything committed by accident — a large fixture, a lockfile churn, a scratch file, a
  worktree path?
- Would the diff read clearly to someone with no context on this work?

**Then run an independent pass.** Invoke the `code-review` skill (default target is already
the current diff — no PR number needed) before Step 4. A fresh agent with no stake in the
code being right catches what your own self-review reliably misses. `medium` effort is the
default; use `high` for anything non-trivial or hard to reverse.

Fix every CONFIRMED finding before creating the PR. Don't reach for `--fix` on faith — the
*finding* is trustworthy, an auto-generated patch is not always correct in context; read what
it changed. A finding you judge wrong or out of scope: say why in the PR body, don't just drop
it silently.

For anything non-trivial or hard to reverse, also convene `outside-voice` — cross-model, so it
doesn't share `code-review`'s blind spots.

## Step 4 — Push and create

```bash
git push -u origin "$(git rev-parse --abbrev-ref HEAD)"
gh pr create --base "$BASE" --title "<title>" --body "<body>"
```

**PR body:** what changed and *why*, how it was verified, anything the reviewer should look
at hardest. Follow `.github/pull_request_template.md` if the repo has one.

**No Claude attribution** — no `Co-Authored-By: Claude`, no `Claude-Session:` trailer, no
"Generated with Claude Code" in the body. Remove this rule if you want the attribution.

A rejected push means the remote moved — investigate. Never force-push without being asked.

## Step 5 — Wait for checks, then decide

Don't hand over a URL before you know how the checks landed — "checks are running" is not a result, it's a coin flip you're
handing the reviewer.

```bash
gh pr checks --watch --interval 30
```

Launch this with `run_in_background: true`. `--watch` polls for you and blocks until every
check reaches a final state, so this is one wait, not a turn-by-turn polling loop — you get
notified when it exits instead of spending tokens checking back in. It is fine to end your
turn right after launching it and say you're waiting on checks; it is **not** fine to report
a verdict yet, because you don't have one. When the notification arrives, that's the resume
point — read the result and continue below before you say anything else about this PR.

- **No checks configured** (`gh pr checks` reports none for the repo) → skip straight to
  Step 6.
- **Exits 0, everything green** → Step 6.
- **Any check red** → find out which one (`gh pr checks`, or open the run for the
  annotation), fix it on this branch, commit, push, and re-run the watch. Don't hand over a
  URL you know is red.

GitHub can show `UNSTABLE` while a check is still running, not only when it fails.
That's a mid-run state, not a verdict. Trust the state `--watch` settles on when it exits, not
a state you read mid-poll.

## Step 6 — Hand over the URL

Report the URL **verbatim, on its own line**. Not "opened a PR", not "the PR is up" — the
clickable link, every time. That is the whole point of the handoff.

```
https://github.com/<owner>/<repo>/pull/<N>

<one-line summary of what it does>
Verified: <tests run, what passed>
Checks: <green — list what ran — or "no checks configured">
Worth a look: <the part most likely to be wrong, if any>
```

State the check result you actually observed after Step 5 finished — not what it looked like
when you glanced at it. If you had to fix a red check, say what it was.

Keep the worktree — PR feedback gets fixed there. It gets cleaned up after the merge, by
`post-merge-cleanup`.

## Rationalizations

| Excuse | Reality |
|---|---|
| "GitHub will tell them if it conflicts." | That is the failure, not the safety net. The reviewer opens a dead URL and bounces it back. Resolve before the PR exists. |
| "Only the changelog conflicts, it's trivial." | Trivial to resolve, still blocks the merge. And append-only files resolve by keeping *both* sides — dropping one loses a real entry. |
| "Tests passed before I resolved the conflict." | The resolution is new code written at the highest-risk moment. Re-run the suite. |
| "I'll rebase to keep history clean." | It squash-merges into one commit regardless, so rebasing buys nothing and rewrites pushed history. Merge the base in. |
| "I'll say 'PR is up' — they can find it." | They asked for the URL, every time. Paste it on its own line. |
| "Draft PR, so the checks don't matter." | Fine to open a draft — say it's a draft and say what's unfinished. Don't let 'draft' quietly mean 'untested'. |
| "The diff is big, I'll skip reading it." | Big diffs are exactly where accidental commits hide. Read it before the reviewer does. |
| "I already read the diff myself, that's enough." | Self-review and an independent `code-review` pass catch different things — that's the whole reason to run both. |
| "It's a small change, skip the review pass." | `code-review` at low/medium effort is cheap. Small diffs still hide real bugs — run it anyway. |
| "`--fix` already patched it, ship it." | The finding is trustworthy, the auto-generated patch isn't always. Read what it actually changed before trusting it. |
| "The checks are running, I'll let them know and move on." | That's the exact failure this step exists to close. Launch the background watch, wait for the notification, then report what it actually said. |
| "Watching will burn a lot of tokens." | `--watch` in the background is one wait and one notification, not a polling loop. It costs less than the back-and-forth of the user catching a red check you missed. |
| "It shows UNSTABLE, so it failed." | UNSTABLE mid-run usually just means still-running, not failed. Wait for `--watch` to exit and read the state it settles on. |
