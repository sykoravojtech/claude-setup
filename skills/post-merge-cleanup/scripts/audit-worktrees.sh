#!/usr/bin/env bash
# Report every worktree in a repo with a safe/unsafe verdict for teardown.
#
# READ-ONLY. Removes nothing, deletes nothing. It exists so the decision to tear a
# worktree down is made against facts (PR state, uncommitted work, commits that never
# reached the PR) rather than against "the PR looks merged".
#
# Usage: audit-worktrees.sh [repo-path]        # defaults to the current repo

set -uo pipefail

REPO="${1:-$(git rev-parse --show-toplevel 2>/dev/null)}"
[ -z "$REPO" ] && { echo "not a git repo — pass a repo path" >&2; exit 1; }
cd "$REPO" || exit 1

MAIN_ROOT=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null | xargs dirname)
BASE=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name 2>/dev/null || echo main)
git fetch origin "$BASE" --quiet 2>/dev/null

printf '%-46s %-10s %-9s %s\n' "WORKTREE" "PR" "STATE" "VERDICT"
printf '%.0s-' {1..104}; echo

safe_count=0

# --porcelain emits stanzas: worktree <path> / HEAD <sha> / branch <ref> | detached / locked
while IFS= read -r line; do
  case "$line" in
    "worktree "*) WT="${line#worktree }"; SHA=""; BR=""; LOCKED="" ;;
    "HEAD "*)     SHA="${line#HEAD }" ;;
    "branch "*)   BR="${line#branch refs/heads/}" ;;
    "detached")   BR="(detached)" ;;
    "locked"*)    LOCKED="yes" ;;
    "")           # end of stanza — evaluate
      [ -z "${WT:-}" ] && continue
      short="${WT#$MAIN_ROOT/}"
      [ ${#short} -gt 45 ] && short="...${short: -42}"

      # The main checkout is not a disposable worktree.
      if [ "$WT" = "$MAIN_ROOT" ]; then
        printf '%-46s %-10s %-9s %s\n' "$short" "-" "-" "main checkout — never remove"
        continue
      fi
      if [ -n "$LOCKED" ]; then
        printf '%-46s %-10s %-9s %s\n' "$short" "-" "-" "LOCKED — leave alone"
        continue
      fi
      if [ "$BR" = "(detached)" ]; then
        printf '%-46s %-10s %-9s %s\n' "$short" "-" "detached" "KEEP — no branch to verify against"
        continue
      fi

      pr=$(gh pr list --head "$BR" --state all --limit 1 \
             --json number,state,headRefOid -q '.[0] | "\(.number)|\(.state)|\(.headRefOid)"' 2>/dev/null)
      num="${pr%%|*}"; rest="${pr#*|}"; state="${rest%%|*}"; headoid="${rest##*|}"
      # `gh -q` on an empty result yields the literal "null" rather than an empty string.
      if [ -z "$pr" ] || [ "$num" = "null" ]; then num="-"; state="none"; headoid=""; fi

      dirty=$(git -C "$WT" status --porcelain 2>/dev/null | head -1)
      tip=$(git -C "$WT" rev-parse HEAD 2>/dev/null)

      if [ "$state" = "MERGED" ]; then
        if [ -n "$dirty" ]; then
          verdict="REVIEW — uncommitted changes present"
        elif [ -n "$headoid" ] && [ "$tip" != "$headoid" ]; then
          verdict="REVIEW — local commits never reached the PR"
        else
          verdict="SAFE to remove"; safe_count=$((safe_count+1))
        fi
      elif [ "$state" = "OPEN" ]; then
        verdict="KEEP — PR still open"
      elif [ "$state" = "CLOSED" ]; then
        verdict="REVIEW — PR closed unmerged"
      else
        ahead=$(git -C "$WT" rev-list --count "origin/$BASE..HEAD" 2>/dev/null || echo "?")
        if [ "$ahead" = "0" ] && [ -z "$dirty" ]; then
          verdict="REVIEW — no PR, no commits ahead of $BASE"
        else
          verdict="KEEP — no PR, ${ahead} commit(s) unshipped"
        fi
      fi

      printf '%-46s %-10s %-9s %s\n' "$short" "$num" "$state" "$verdict"
      WT=""
      ;;
  esac
done < <(git worktree list --porcelain; echo)

echo
echo "$safe_count worktree(s) verified SAFE to remove."
echo "Nothing was changed. Removal is a separate, explicit step."
