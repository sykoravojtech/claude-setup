---
name: away
description: Use when the user says "away", "/away", "I'm going out", "take control", "back in an hour", or returns with "/back" or "I'm back". Runs the session, the overwatch leader and its followers on full autonomy while the user is out, then reports.
---

# Away mode

The user leaves for 1 to 2 hours. Work on alone. Decide what is safe. Queue what belongs to the user. Never idle.
State file: `~/.overwatch/away.json`. It works for one session, and for a leader with followers (see the `overwatch` skill).

## /away (start)
1. Write away.json: `{"on": true, "since": "<ISO UTC>", "in_flight": ["<one line per open work item>"], "decided": [], "waiting": []}`.
2. If you are the overwatch leader, send each follower: `hc send <hc> "[overwatch-board] away mode on since <HH:MM>. Apply the away skill."` Never use `--force`.
3. If you are a follower, read away.json at each decision point. If `on` is true, apply this skill.
4. Reply in one line: "Away mode on. Working on: <items>."

## Decide (while away)
1. In scope or already approved: do it. No question.
2. Unsure, but safe to undo: run the `outside-voice` skill. Take the majority. Append to `decided`:
   `{"at": "<ISO>", "by": "<session>", "question": "...", "votes": {"gemini": "...", "grok": "...", "claude": "..."}, "decision": "...", "undo": "<exact steps>"}`
   With overwatch, also append the entry to `decisions_taken` in your own state file. The board then shows it under "Answered without you".
3. Reserved for the user: do NOT do it. This means anything hard to reverse, anything that leaves the machine (sends, posts, merges without an existing approval), production data, secrets, money, or a matter about people. Skip the panel if the answer is plainly "reserved". If the panel splits, the answer is also "reserved".
4. Queue each reserved item as a question. With overwatch, use the question shape of follower.md and add `"away": true`. Write for a reader with no knowledge of the work. Then append `{"what": "<one line>", "session": "<name>"}` to `waiting` in away.json.
5. Move to other work at once. If nothing else is left, say so in the report. Do not poll for the user.
6. A refusal or a permission prompt is final. Do not use another tool, script or subagent to pass it. Queue the exact command instead.

## Standing rules (still apply)
- Messages to other people are drafts. Send only if the user said "send".
- Show no secrets in output.
- Merge only on the word of the user or an existing approval.

## /back (end)
Trigger: `/back`, "I'm back", or the first message of the user while `on` is true.
1. Set `on` to false and add `ended`.
2. If you are the leader, collect `decided` and `waiting` from away.json and from the follower state files.
3. Send one short report, in this order:
   - Done: one line each.
   - Decided without you: question, votes, decision, how to undo.
   - Waiting for you: each with full context (what, why, options, risk, recommendation).
   - In progress: one line each.
4. Waiting items stay open. The user can override each decided item.
5. If the user returns with a question, answer it after the report.
