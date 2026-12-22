---
name: draft-pull-requests
description: Open every pull request as a draft, and mark it ready only when the user says so
metadata:
  type: feedback
---

Open pull requests as drafts. Mark one ready only when the user says so.

**Why:** a ready pull request asks other people for a review. The user wants to look first.

**How to apply:** use `gh pr create --draft`. Use `gh pr ready` only after a clear yes.
