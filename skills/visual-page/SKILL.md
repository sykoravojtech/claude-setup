---
name: visual-page
description: Make a local HTML page that explains something with graphics and few words, such as flows (today vs ideal), the parts of a system, options to choose from, a scale of choices, open questions. Use for "explain this", "eli5 / explain like I'm 10 / 15", "make a visual", "a page for my talk", "show the steps", or any decision or explainer page.
---

# visual-page

A one-file HTML page, opened on localhost, that a person understands in one look. Graphics carry the meaning; text only labels them.

Topic and options: $ARGUMENTS

## Audience level
Pick from the request; default **15**.
- **10**: no jargon at all. Everyday words, one idea per block, an analogy where it helps ("like a key to a building").
- **15** (default): plain words; tool and product names are fine; no internal codes or ids.
- **peer**: the engineer's terms, commands and PR numbers on the page, still few words.

## Page anatomy (use only the blocks the topic needs)
All blocks are in `template.html`, with comments. Copy it, delete what you do not need.
1. **Title + one sentence**: what the page answers, and for whom.
2. **Flow**: a row of icon steps with arrows. Show **Today** next to **Ideal** when something should change.
   - `step pain` + `flag bad`: the step that hurts. `step gain` + `flag good`: the improvement.
   - `step once` + `flag muted` ("first time only"): a step people do once, faded.
   - Merge steps that a person feels as one ("Describe and discuss", not "Describe" then "Answer the plan").
3. **Thing + parts**: a named thing and its parts as cards, each with a status chip (`c-live`, `c-wait`, `c-none`).
4. **Options**: 2 or 3 cards, each with a tiny box diagram and ✓ / ✗ lines.
5. **Levels**: a scale of choices (for example access levels); star the recommended one (`lvl rec`).
6. **To decide**: question tiles, a bold topic and one short question.
7. **Sources** in small print: file:line, PRs, threads.

## Writing rules
- A step or card is a **title plus at most one short line**. If it needs a paragraph, it is two blocks or the wrong block.
- Do not put dates or status flags that will go stale ("broken until the next release") unless the reader asked for history.
- Say what the reader can act on. Lead with the problem, then the ideal, then the decision.
- Every claim on the page traces to a file, a PR, a command output or a message. Do not invent numbers.
- Plain words, short sentences, no em or en dashes.

## Build and check
1. Copy `template.html` to a folder for throwaway pages, for example `~/pages/<name>.html`. Do not put it in a repo. Set `<title>` to a 2 to 4 word name.
2. Keep the theme tokens on `:root` with the dark-mode overrides (already in the template). Add icons to the sprite as `<symbol>`s with stroke paths; no external assets, no CDN.
3. **Check for cut-off text before you show it:** `bash ~/.claude/skills/visual-page/shots.sh <page> <empty-dir>` (1280, 1000, 880, 600 px), then look at every screenshot. Known traps:
   - flags clipped by a row with `overflow` set (the row needs top padding and no overflow);
   - a row too wide at mid widths (steps use `min-width:0`; rows stack under 860 px);
   - commands breaking inside a flag (`--dry-run`): wrap the flag in a `white-space:nowrap` span;
   - a broad rule like `.step span{display:block}` hitting inline spans (use `.step > span:not(.flag)`).
   Headless Chrome cannot render below about 500 px, so say that a phone width was not checked.
4. Open it: `open -a "Google Chrome" <page>`.
5. Iterate with the person. Re-run the screenshots after each change.

