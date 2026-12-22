#!/usr/bin/env bash
# Links the skills of this repo into your Claude Code folder. Run it again at any time.
# It never replaces a file or folder without asking. With no terminal to ask in, it skips.
#   ./install.sh               all skills
#   ./install.sh away grilling only these
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
skipped=0

if [ $# -eq 0 ]; then
  for d in "$REPO"/skills/*/; do set -- "$@" "$(basename "$d")"; done
fi
for name in "$@"; do
  case "$name" in */*|.*|'') echo "not a skill name: $name" >&2; exit 1;; esac
  [ -f "$REPO/skills/$name/SKILL.md" ] || { echo "no such skill: $name" >&2; exit 1; }
done

mkdir -p "$CLAUDE/skills"
for name in "$@"; do
  src="$REPO/skills/$name" dest="$CLAUDE/skills/$name"
  if [ -L "$dest" ] && [ "$(readlink "$dest")" = "$src" ]; then
    echo "skill: $name (already installed)"; continue
  fi
  if [ -e "$dest" ] || [ -L "$dest" ]; then
    answer=n
    if [ -t 0 ]; then
      read -r -p "$dest exists. Move it to $CLAUDE/skills-backup and install this one? [y/N] " answer || answer=n
    fi
    case "$answer" in
      y|Y|yes)
        mkdir -p "$CLAUDE/skills-backup"
        backup="$(mktemp -d "$CLAUDE/skills-backup/$name.XXXXXX")"
        mv "$dest" "$backup/" ;;
      *) echo "skill: $name (skipped, $dest exists)"; skipped=$((skipped + 1)); continue ;;
    esac
  fi
  ln -s "$src" "$dest"
  echo "skill: $name"
done
[ "$skipped" -eq 0 ] || echo "$skipped skipped. Nothing was replaced."
