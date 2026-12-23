#!/usr/bin/env bash
# Installs the skills, the status line and the Herdr sidebar of this repo. Run it again at any time.
# It never replaces a file or folder without asking. With no terminal to ask in, it skips.
#   ./install.sh                  everything
#   ./install.sh away grilling    only these skills
#   ./install.sh statusline herdr only the status line and the Herdr parts
# Skills are links, so `git pull` updates them. The other files are copies: run this again after a pull.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
STATUSLINE="$CLAUDE/hooks/custom-statusline.py"
PLUGIN="$HOME/.config/herdr/plugins/worktree-label"
APP="$HOME/.config/herdr-app"
skipped=0

if [ $# -eq 0 ]; then
  for d in "$REPO"/skills/*/; do set -- "$@" "$(basename "$d")"; done
  set -- "$@" herdr statusline
fi
for name in "$@"; do
  case "$name" in */*|.*|'') echo "not a skill name: $name" >&2; exit 1;; esac
  case "$name" in statusline|herdr) continue;; esac
  [ -f "$REPO/skills/$name/SKILL.md" ] || { echo "no such skill: $name" >&2; exit 1; }
done

yes_to() {
  local answer=n
  if [ -t 0 ]; then read -r -p "$1 [y/N] " answer || answer=n; fi
  case "$answer" in y|Y|yes) return 0;; *) return 1;; esac
}

# Moves a file, folder or link to a new folder under $CLAUDE/$1.
back_up() {
  local folder
  mkdir -p "$CLAUDE/$1"
  folder="$(mktemp -d "$CLAUDE/$1/$(basename "$2").XXXXXX")"
  mv "$2" "$folder/"
}

# Copies files of one part into a folder. If one of them is there with other content, it asks once
# for the part. After a no, it copies nothing, so a part is never half new.
copy_part() {
  local label="$1" dest="$2" f other=""
  shift 2
  for f in "$@"; do
    local to="$dest/$(basename "$f")"
    if { [ -e "$to" ] || [ -L "$to" ]; } && ! cmp -s "$f" "$to"; then other="$other $to"; fi
  done
  if [ -n "$other" ]; then
    if ! yes_to "$label: other content in$other. Back it up and replace it?"; then
      echo "$label: skipped, other content in$other"; skipped=$((skipped + 1)); return 0
    fi
    for f in "$@"; do
      local to="$dest/$(basename "$f")"
      if { [ -e "$to" ] || [ -L "$to" ]; } && ! cmp -s "$f" "$to"; then back_up setup-backup "$to"; fi
    done
  fi
  mkdir -p "$dest"
  for f in "$@"; do cmp -s "$f" "$dest/$(basename "$f")" || cp "$f" "$dest/"; done
  echo "$label: $dest"
}

skill() {
  local name="$1" src="$REPO/skills/$1" dest="$CLAUDE/skills/$1"
  mkdir -p "$CLAUDE/skills"
  if [ -L "$dest" ] && [ "$(readlink "$dest")" = "$src" ]; then
    echo "skill: $name (already installed)"; return 0
  fi
  if [ -e "$dest" ] || [ -L "$dest" ]; then
    if ! yes_to "$dest exists. Move it to $CLAUDE/skills-backup and install this one?"; then
      echo "skill: $name (skipped, $dest exists)"; skipped=$((skipped + 1)); return 0
    fi
    back_up skills-backup "$dest"
  fi
  ln -s "$src" "$dest"
  echo "skill: $name"
}

herdr_parts() {
  local app="" cli=""
  [ -d "$APP" ] && app=1
  { command -v herdr >/dev/null 2>&1 || [ -d "$HOME/.config/herdr" ]; } && cli=1
  if [ -z "$app$cli" ]; then echo "herdr: not found, skipped (https://herdr.dev)"; return 0; fi

  # The app needs it too: statusline_wrap.py gives the sidebar the effort and context of each session.
  copy_part "herdr plugin" "$PLUGIN" "$REPO"/herdr/plugin/worktree-label/*.py "$REPO"/herdr/plugin/worktree-label/*.toml
  if [ -n "$cli" ]; then echo "  Herdr CLI: run  herdr plugin link \"$PLUGIN\""; fi
  if [ -n "$app" ]; then
    copy_part "sidebar mod" "$APP/mods/my-agents" "$REPO"/herdr/app/mods/my-agents/{main.js,mod.json,info.py,LICENSE-herdr}
    copy_part "sidebar layout" "$APP/layouts" "$REPO/herdr/app/layouts/my-layout.json"
    echo "  Herdr app: run  herdr-app do layout.switch '{\"name\":\"my-layout\"}'"
  fi
}

# Prints the setting. It does not edit settings.json.
statusline_setting() {
  local cmd="python3 \\\"$STATUSLINE\\\""
  if [ -f "$PLUGIN/statusline_wrap.py" ]; then cmd="python3 \\\"$PLUGIN/statusline_wrap.py\\\" $cmd"; fi
  echo "Add this to $CLAUDE/settings.json, inside the outer braces:"
  printf '  "statusLine": {"type": "command", "command": "%s"}\n' "$cmd"
}

statusline=""
for name in "$@"; do
  case "$name" in
    herdr) herdr_parts ;;
    statusline) statusline=1; copy_part "status line" "$CLAUDE/hooks" "$REPO/statusline/custom-statusline.py" ;;
    *) skill "$name" ;;
  esac
done
# Last, so that it sees the Herdr wrapper also when "statusline" comes first.
if [ -n "$statusline" ] && cmp -s "$REPO/statusline/custom-statusline.py" "$STATUSLINE"; then statusline_setting; fi
[ "$skipped" -eq 0 ] || echo "$skipped skipped. Nothing was replaced there."
