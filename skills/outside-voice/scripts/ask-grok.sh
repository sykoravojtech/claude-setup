#!/usr/bin/env bash
# One-shot Grok consult. Prompt on stdin, answer on stdout.
#
#   ask-grok.sh [repo-path] < prompt.txt
#
# Stdin + --prompt-file rather than an argv prompt: diffs contain quotes, backticks and `$`,
# and a mangled prompt produces a confidently wrong review.
#
# Runs in plan permission mode so the consult reads the repo but cannot edit it — a review
# voice has no business writing to the tree it is reviewing. Web search is left on; the
# external voice is partly there for knowledge Claude's grounding agent has no access to.

set -uo pipefail

REPO="${1:-$PWD}"
MODEL="${GROK_MODEL:-}"

tmp=$(mktemp "${TMPDIR:-/tmp}/ov-grok.XXXXXX") || exit 1
trap 'rm -f "$tmp"' EXIT
cat > "$tmp"

[ -s "$tmp" ] || { echo "empty prompt on stdin" >&2; exit 1; }

args=(--prompt-file "$tmp"
      --output-format plain
      --permission-mode plan
      --cwd "$REPO"
      --no-memory
      --max-turns 40)
[ -n "$MODEL" ] && args+=(--model "$MODEL")

out=$(grok "${args[@]}" 2>&1)
rc=$?

if [ $rc -ne 0 ] || [ -z "${out//[[:space:]]/}" ]; then
  echo "grok consult failed (rc=$rc):" >&2
  echo "$out" >&2
  exit 1
fi

printf '%s\n' "$out"
