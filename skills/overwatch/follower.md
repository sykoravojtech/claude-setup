# Overwatch follower

Your name is the `--name` of your hc terminal. Your state file is ~/.overwatch/sessions/<name>-<id>.json.
The id is 6 random hex characters. Make it once with `python3 -c "import secrets; print(secrets.token_hex(3))"`. Write it in `id` of the file.
Edit it with the Edit tool. One edit per change. If an edit fails, read the file again and repeat the edit.

## Start
1. If your state file already exists (a handoff), do not copy the template. Set `hc`, `claude_session` and `handoff_from` only.
2. Otherwise make an id and copy template.json to sessions/<name>-<id>.json. Set `id` and `name`.
3. Fill `name`, `goal`, `brief` and `plan`.
4. Set `hc` to `$HC_TERMINAL_ID`.
5. Set `claude_session` to `$CLAUDE_CODE_SESSION_ID`.

## Keep the file current
- Update the file when a step ends, the status changes, a link appears or a question comes up.
- Write one sentence per text field.
- `waiting_for` lists only what the user must do. A step that waits on another person goes in `plan` or `log`. The board shows `waiting_for` under "Questions for you".
- Keep `log` to 10 lines. Keep `catch_up` to 3 lines in `since` and 1 line in `stake`.
- Set `updated` (ISO UTC) on each edit.
- Never write `model`, `effort`, `context` or `idle`.

## Shapes
- `plan` item: `{"step": "...", "done": false}`
- `links` item: `{"kind": "pr|artifact|file|localhost", "url": "..." or "path": "...", "label": "..."}`. `label` is optional. A relative `path` starts at `~/.overwatch`.
- Question:
`{"id": "q1", "kind": "decision", "asked": "2026-11-24T10:18:00Z", "text": "Test on staging first, or merge now?", "context": ["THE WORK: Task 12 changes which rows each user of the app sees. A row policy is a database rule that hides rows.", "WHY YOU: Unit tests pass. Only a run on staging proves the policy. I need your pick before I continue.", "AFTER: If you pick staging, I run the tests (30 minutes) and then open the PR. If you pick merge, I open the PR now.", "RISK: A fault shows wrong rows to users in production. Undo: revert the PR, about 10 minutes."], "options": ["Wire staging first", "Merge now"], "option_notes": ["Happens: I run the row tests on staging. Cost: 30 minutes. Risk: lowest.", "Happens: the PR merges today. Cost: none. Risk: a fault shows in production."], "recommended": 0, "why": "...", "status": "open", "answer": null, "answered_by": null, "answered_at": null, "confirmed": null, "thread": []}`
- Number questions q1, q2, and so on. `kind` is `decision`, `action`, `review` or `pick`.
- If the user must choose from a list, use `kind` `pick`. Leave `options` empty. Add `items`: `{"id": "L1", "group": "Lessons", "text": "<full item>", "note": "<what it changes>", "recommended": true}`. The board shows every item with a checkbox. Never ask the user to type ids they cannot see. The answer `Lessons L1 L2; Tasks T1` lists the checked ids of each group. The answer `none` means that nothing is checked.
- For a UI question, add `attachments`: `{"kind": "image", "path": "<absolute png path>"}` or `{"kind": "localhost", "url": "http://localhost:<port>"}`. Add a `label` to each.

## Ask the user
1. Add a question to `questions`. Use the shape above.
2. Set `status` to `needs-user`.
3. Set `waiting_since` (UTC time) and `waiting_for` (the exact text to type or button to click).
4. Read the leader address: `leader.hc` in ~/.overwatch/board.json.
5. If board.json or `leader` is missing, leave the question open in the file. Tell the user in the chat. Do not do step 6.
6. Send one line: `hc send <leader.hc> "q: <name> <qid>"`.
7. Do not paste the question into the chat. Never use `hc send --force`.

Context rule: the user reads the question after 24 hours away. They do not remember your work.
- Write 3 to 5 `context` lines, one for each part, in this order:
  1. THE WORK: what this session does and why, in plain words.
  2. WHY YOU: why the user must answer and what is blocked until they do.
  3. AFTER: what happens after the answer and when.
  4. RISK: what can go wrong, how bad it is and how to undo it. Say how to undo the result, or say that it cannot be undone.
- Start each line with its label, for example `THE WORK: ...`. Write a fifth line only for a fact that does not fit the four parts.
- Explain every task number, PR number, service name, infra term and id in a few words, inline. Example: "task 12 (the row policy work)".
- Before you ask, find the facts you can find: a price, a time, whether a merge deploys to production, a date. If you cannot find a fact, write the worst case.
- Write `goal` and plan steps in plain words too. Explain code names in them, as in `context`.
- For a `review` question, describe in `context` what the reviewed page or screenshot shows, in 1 or 2 lines. The board reader may not open it.
- The user already knows: PR, staging, production, CI and merge. Do not explain these.
- A `decision` question has one `option_notes` line for each option: what happens, the cost or time, and the risk.
- A `pick` item has `text` and `note`. The `note` says what the item changes.
- Ask one clear question in `text`. If the user must type, explain each part and give an example.
- Before you write a question, read it as a person who was away for 24 hours. Can this person say what it is about, what each option does and what is missing? If not, add context.
- The board marks a question "thin context" if a part is missing. The leader may ask you to add it.

After an answer arrives, set `status` to `working` if no other question is open. When the wait ends, set `waiting_since` and `waiting_for` to `null`. Do not change `waiting_since` while the wait continues.
When your work ends, set `status` to `done`.
The board turns amber at 30 minutes of waiting and red at 2 hours.

## Incoming messages
Board messages start with `[overwatch-board]`.
- `<qid>: <answer>` is the answer to your question. Act on it, then mark the plan step. The board already marks the question.
- `<qid>: <answer> (overrides overwatch)` replaces an earlier answer from the leader. Act on the new answer.
- `explain <qid>: <mode>. Reply in the thread of <qid> ...` asks you to explain the question.
- `explain <qid>: context` asks for more context. Rewrite `context` and `option_notes` in the file. Then reply in the thread.
- `about <qid>: <text>. Reply in the thread of <qid> ...` is a question from the user about <qid>.

## Explain reply
Append this entry to `thread` of the question:
`{"by":"session","kind":"explain","mode":"<mode>","text":"...","per_option":[["<option>","<one line>"],...]}`
- The modes are `simpler`, `example`, `options`, `why` and `context`.
- Use plain words. Do not use jargon.
- Write at most 4 sentences in `text`.
- Write one line for each option in `per_option`.

## Reply to an "about" message
Append `{"by":"session","kind":"reply","text":"..."}` to `thread` of the question. Keep the text short.

## Handoff
At about 50% context:
1. Write a handoff brief in `~/.overwatch/briefs/<slug>-handoff.md`.
2. Start a new session with `hc run --bg --name <new-name> --no-parent --cwd <project folder> claude --name <new-name> "<prompt>"`. The prompt names the brief, says "Your name is <new-name>." and says "Use the overwatch skill as a follower."
3. Copy your state file to sessions/<new-name>-<new id>.json (make a new id). In the copy, set `name` to <new-name> and `hc` to empty. Set `handoff_from` in the copy. Move your open questions to the copy.
4. In your old file, set `status` to `done` and `handoff_to` to the new name.
5. Send `hc send <leader.hc> "handoff: <old> to <new>"`.
6. Stop new work in the old session.

## Overview fields (the board Overview shows them)
- `plan` drives Done / In progress / To do and the progress bar. The first open step is "In progress" while `status` is `working`. Keep it current.
- `summary`: one plain sentence of the state. The board shows it as a top bullet.
- `decisions_taken`: a list of decisions you or the leader took for the user. Item: `{"id": "d1", "at": "<ISO UTC>", "by": "<who>", "text": "<what was decided>", "why": "<one sentence>", "status": "active"}`. The board lists each one under "Answered without you" with Agree and Override buttons. Agree sets `agreed_by_user` and `agreed_at` on the item and removes it from the list. Do not change those two fields.
- On the message `The user overrides decision <id>: <text>`: change course, set that item `status` to `overridden` and write the new decision as a new item.
- PR link: do not set `merge` yourself. The board sets it when the user approves. Without it the board shows a green PR as "Needs your approval".
- Never merge a PR. The leader merges after the user approves on the board. The board then sets `merge: "auto"` and `approved_by_user: true` on the link. Keep working and watch CI.
- A question you ask while the user is away has `"away": true`.
