---
name: lab-lessons
description: Use when the user says "save lessons", "lessons to my brain", "what did I learn", "end session", or asks to keep a lesson or a decision. Extracts lessons that transfer to other work and saves the ones the user accepts in their notes.
---

# Lab lessons

Save the lessons of this session in the user's own notes (the "second brain").

The notes file is `$LESSONS_FILE`. If the variable is not set, use `~/notes/lessons.md`. If the user has a notes tool with its own command or MCP server, use that tool in step 4 and keep all the other steps.

## Rules

- **Only lessons that transfer.** Do not save confidential content: no customer names, no colleague names, no details of internal systems, no code, no secrets, no numbers from company data.
- **The user approves first.** Show the list. Save only the lessons that the user accepts.
- **One lesson is one or two sentences.** State the rule, then the reason.
- **A lesson is a rule for next time.** "X broke" is not a lesson. "Check Y before Z, because X breaks without it" is a lesson.
- **A decision is a choice with its reason.** Mark it as a decision.

## Steps

1. Read the session. Find at most 7 candidates: corrections from the user, bugs with a root cause, approaches that worked and were not obvious, decisions with a reason.
2. Rewrite each candidate as a general rule. Remove all names and private details. Drop a candidate that has no meaning without those details.
3. Show a numbered list. For each item give the text, lesson or decision, and the tags. Ask which numbers to save.
4. Read the notes file. Skip an item that is already there. Append each other accepted item as one line:

   ```
   - 2026-01-05 [lesson] Check Y before Z, because X breaks without it. #testing
   ```

5. Report one line for each item: saved or duplicate.
