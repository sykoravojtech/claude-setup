---
name: red-team-review
description: Use when the user asks to "red team" a codebase, asks "can this be hacked", or names an attacker goal such as "can a signed-out person read invoices". Reviews the user's own code from the attacker's side and proposes fixes. Describes attacks in words and never writes a working exploit.
---

# Red team review

Look at the user's own system as an attacker would, then help to close the holes. Work only on code that the user owns or may test. Describe an attack in words. Do not write a payload, an attack script or anything that runs against a live system.

## 1. Agree on who attacks and what they want

Write two short lists and let the user correct them:
- **Who:** a stranger on the internet, a signed-in user with the lowest role, a user of another customer, a person with a leaked link or token.
- **What:** read private data, change or delete data, act as another person, get a higher role, spend the owner's money.

Each pair (who, what) is one question for the review. Rank the pairs by damage. A review with no question becomes a list of general advice.

## 2. Draw the doors

List every way in: routes, webhooks, jobs, uploads, OAuth callbacks, admin tools, public links. For each door write three facts from the code, with `file:line`:
1. How does it know who calls?
2. Where does it check what the caller may do?
3. What does it trust that the caller can change (ids, headers, redirect targets, file names)?

A door with an empty cell is where you start.

## 3. Walk each question backwards

Start at the thing the attacker wants. Ask which code hands it out, then what must be true to reach that code, until you arrive at something the attacker controls. Look hard at these places:
- The check is on one object and the action is on another (the folder is checked, the file is returned).
- A list, a search, an export or a notification shows what the detail page hides.
- An id from the request is used without a check that it belongs to the caller.
- A token works for longer, for more people or for more actions than its purpose needs.
- A GET request changes state.
- A sign-in or consent step finishes with no action by the person.
- Two requests at the same time pass a check that one request does not pass.
- An error message or a response time shows that something exists.

Read the code of each step. "The middleware checks this" counts only when you saw the line.

## 4. Write each finding

```
<Title: who can do what>
Severity: critical | high | medium | low, because <damage> and <what the attacker needs>
Path: 1. ... 2. ... 3. ...      (words, each step with file:line)
Cause: <the mistake in the design or the code>
Fix: <the change that closes it alone, and where>
Also: <a second layer, only if it helps when the first one fails>
Test: <the negative test that fails today and passes after the fix>
```

- A fix that depends on a person who reads a warning is not a fix. Put the check on the server.
- Say what the fix breaks for normal users.
- Walk the path again with the fix in place. If it still works, the fix is wrong.

## 5. Hand over

1. The findings, worst first, with the effort for each (hours or days).
2. The questions from step 1 that you could not break, with the check that stopped you.
3. What you did not look at.

Do not open public issues for unfixed holes. Ask the user where the report goes.
