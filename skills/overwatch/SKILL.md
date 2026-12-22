---
name: overwatch
description: Use when the prompt says "overwatch", "follower", "leader" or "the board". Defines how followed Claude sessions keep state files and how the overwatch leader runs the board.
---

# Overwatch

Overwatch tracks many Claude sessions on one local board. Each follower keeps one JSON state file. The leader reads the files. The user answers questions on the board.

- Board: http://127.0.0.1:7878 (change the port with `OW_PORT`)
- State root: `~/.overwatch/` (sessions/, archive/, events.log, board.json). Change it with `OW_ROOT`.
- File template: template.json in this folder.

Needs: macOS, Python 3.9 or newer, the `gh` CLI for pull request status, and [Herdr](https://herdr.dev) with its `hc` command. `hc` starts the sessions and carries the messages between them.

Pick your role:
- If your first prompt says "follower", read follower.md in this folder.
- If you are the overwatch session, read leader.md in this folder.
