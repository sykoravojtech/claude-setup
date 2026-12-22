---
name: peekaboo
description: Use when the user asks Claude to see, open, click, type in or control a native Mac app or window (Slack, Finder, System Settings, any app), or to look at what is on the screen. Drives the `peekaboo` CLI through Bash. For web pages, prefer Claude in Chrome (`/chrome`).
---

# Peekaboo: control Mac apps from Claude Code

`peekaboo` is a CLI by Peter Steinberger (`brew install openclaw/tap/peekaboo`, https://github.com/openclaw/Peekaboo). Peekaboo.app in /Applications is the
Bridge host. macOS permissions go to **Peekaboo.app**, not to the terminal.
Check them with `peekaboo bridge status` (SR = Screen Recording, AX = Accessibility).

## The loop

1. Observe one app: `peekaboo see --app Slack --json --path /tmp/pb.png`
2. Pick an element id from the JSON (`--on` takes the opaque id from that output).
3. Act: `peekaboo click --app Slack --on <id>` or `peekaboo type "text" --app Slack`
4. Observe again with `see` and confirm the change. Do not assume that a click worked.

Read the PNG only when the JSON is not enough. Add `--ocr` when an app has a weak accessibility tree.

## Display rules (large or mixed displays)

- Capture one app or window (`--app`, `--window-title`). Never use `--mode screen` or `--mode multi`:
  a very wide image is scaled down until its text cannot be read.
- Click by element id (`--on`), not by pixel coordinates. Ids do not depend on display or scale.
- If you must use coordinates, run `peekaboo screen list --json` first and use `click --global`.

## Visible or quiet

- Default clicks are background input: no cursor moves and no overlay shows.
- Add `--foreground` when the user wants to watch. Peekaboo.app then shows the cursor and click overlay.
- `peekaboo visualizer` runs a demo of the overlays.
- An orange glow around the window that Claude works in comes with [Tandem](https://github.com/sykoravojtech/tandem).
- For typing that must land (address bars, search fields), click the field, then use
  `type "..." --foreground` and `press return --foreground`. Background type and press can be dropped.
- Chrome does not expose web page links in its accessibility tree. For web pages, use Claude in Chrome,
  or navigate through the address bar.

## Safety

- Do not type into password managers, prod consoles or admin pages.
- Before you send a message, submit a form or delete something, ask the user.
