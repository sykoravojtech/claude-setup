---
name: review-changes
description: Use when Claude proposes or has made changes to an HTML page or document and the user wants to go through them one by one on localhost, accept or reject each and comment, before anything is published, sent or uploaded. Triggers - "review the changes", "show me the changes", "let me approve these", "open it with the changes", "go through your edits".
---

# Review changes

A local helper. The user reviews Claude's proposed edits to one HTML file in their browser. A bar on the left marks each change. A card on the right holds Accept, Reject and a thread. The user can also pin a comment on any selected text, or on any block they Alt-click. Every card keeps a thread: the user writes, Claude answers with what changed. Every click saves to a file that Claude reads back. Nothing goes to any other service during the review: publish once, at the end, and only when the user says so.

Tool: `~/.claude/skills/review-changes/scripts/review.py` (Python 3, standard library only). Run `--help` for its commands.

## Steps

1. **Get the source.** If the page lives remotely (a published page, an export), download it to a local file first. Do not change the source during the review.
2. **Write `edits.json`** in a review folder (the scratchpad, or `~/reviews/<slug>/` when the user wants to keep it):
   ```json
   {"title": "Setup guide: Claude's changes", "edits": [
     {"id": "short-intro", "title": "Shorter first sentence",
      "old": "This guide explains everything about the tool in great detail.",
      "new": "Set up the tool in five minutes.",
      "why": "One or two sentences. HTML is allowed."}
   ]}
   ```
   - `old` is exact text from the source and occurs once. Quote the smallest span that is unique.
   - To insert, quote an anchor in `old` and repeat it at the start or end of `new`. To delete, set `new` to `""`.
   - One idea per edit, so that it can be accepted alone. Edits must not overlap.
   - One idea that touches several places (a new column, a renamed term): give the edit `"parts": [{"old": ..., "new": ...}, ...]` instead of `old` and `new`. The user accepts or rejects all parts together.
   - A new table row: `new` holds whole `<tr>` rows. A new section: `new` holds whole block elements (`<p>`, `<ul>`, `<h3>`, `<div>`).
3. **Build:** `python3 ~/.claude/skills/review-changes/scripts/review.py build SOURCE edits.json --dir DIR`. If it refuses an edit, fix that edit and build again. `--icon IMAGE` sets the tab icon (default: a pencil).
4. **Serve** in the background (`run_in_background`): `python3 ~/.claude/skills/review-changes/scripts/review.py serve DIR`. Give the user the URL that it prints.
5. **Listen** in the background: `python3 ~/.claude/skills/review-changes/scripts/review.py wait DIR`. It returns when the user has written to you and paused for 8 seconds, and prints the status. The page shows "Claude is listening" while it runs. When it returns, do steps 6 to 8, then start `wait` again. Stop listening when the user says they are done. Accept, Reject and Undo need no action from you: they never wake `wait`.
   Without listening (or when the user asks for a summary), read the review with: `python3 ~/.claude/skills/review-changes/scripts/review.py status DIR`. Both list each change with its decision, each pinned comment (`c1`, `c2`...) with its quote, every thread, and the line `waiting for Claude:`.
6. **Act on every thread that waits for you,** one at a time:
   - On a change: revise only that edit in `edits.json`, or remove it. A changed edit goes back to undecided.
   - On a pinned comment: change the text at its quote. Add a new edit to `edits.json` (one per comment), so that the user can accept or reject your fix.
   - Then reply in that thread with what you changed: `review.py reply DIR TARGET "Changed X to Y in edit <id>."` TARGET is the change id, the comment id or `general`. Add `--done` to resolve a pinned comment when the fix fully answers it.
   - If you disagree or need a fact, reply with the question and change nothing.
   - Keep replies short and scannable. Messages render Markdown: `- ` bullets, `1. ` lists, blank lines, `**bold**`, `` `code` ``. Put each option or change on its own bullet.
7. **Rebuild** after the edits (step 3). The page reloads by itself within a few seconds (it waits while the user types) and shows your replies.
8. **Listen again** (step 5). Repeat until nothing waits for you and the user is satisfied.
9. **Apply:** `python3 ~/.claude/skills/review-changes/scripts/review.py apply DIR` writes `DIR/result.html` with the accepted edits only. Tell the user the counts. Copy the result over the source, publish it or send it only when the user says so.
10. **Change record:** `python3 ~/.claude/skills/review-changes/scripts/review.py export DIR --out changes.json [--artifact URL --from-version N --to-version N --reviewer NAME]` writes what was applied (title, why, removed and added text, the HTML before and after) and what was not. Threads stay out.

## Common mistakes

| Mistake | Do this instead |
|---|---|
| Publishing each round | Keep the loop on localhost. Publish once at the end, when the user asks. |
| One edit that holds two ideas | Split it, so that one can be accepted and the other rejected. |
| Changing `result.html` or the source by hand between rounds | Change `edits.json`. `apply` builds from the source and `edits.json`, so hand changes get lost. |
| Reading `decisions.json` directly | Use `status`. A decision on an older version of an edit does not count, and `status` shows that. |
| Writing into `decisions.json` by hand | Use `reply`. The page writes to the same file, and only `reply` takes the lock. |
| Fixing a pinned comment silently | Reply in its thread with what changed, and make the fix a new edit the user can accept. |

The page reads images and styles that the source references by relative path from the source's own folder. Tests: `python3 ~/.claude/skills/review-changes/tests/test_review.py` and `node ~/.claude/skills/review-changes/tests/e2e.mjs` (headless Chrome).
