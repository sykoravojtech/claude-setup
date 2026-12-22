---
name: reading-up
description: Use when the user says "read up on", "get up to speed on" or "brief me on" a project, a component, an issue or a feature before work starts. Loads the context that the next task needs and answers in a few lines, not with a report.
---

# Reading up

The user is about to give you a task in this area. Collect what you need for it. The result is what you know, not a document.

## 1. Fix the target

- **An issue or PR link:** read it first. Its title, its linked items and its file names are your search words.
- **A loose name** ("the import job"): open the map of the repo (`CLAUDE.md`, `AGENTS.md`, `README.md`, the `docs/` listing) and match the name to a folder. If two folders fit, ask which one.

## 2. Collect, at the same time

- **The rules:** the docs page and the newest design note of this component.
- **The code:** the entry point, the main data type and one test that shows normal use.
- **The history:** give this to a subagent, because a raw git log fills your context. Ask it for:
  - the commits of the last months that changed behavior in `<paths>`, one line each with the files
  - work that started and did not finish: open PRs, branches, TODO notes
  - the five files that a person must read before a change here

## 3. Check one claim

Docs get old. Take the claim that matters most for a change here and check it in the code. If the docs are wrong, remember that and tell the user.

## 4. Answer in at most 8 lines

```
<Component>: <what it does>, in <path>.
Must stay true: <1 to 3 rules that a change can break>
Open: <unfinished work or a conflict, only if there is one>
Not checked: <what you skipped>
Ready.
```

Then wait. Do not paste the subagent's report, and do not suggest a plan that nobody asked for.
