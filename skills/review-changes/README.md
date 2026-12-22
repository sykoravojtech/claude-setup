# review-changes

Review Claude's proposed edits to an HTML page on localhost, one change at a time. Each change has a bar on the left and a card on the right with Accept, Reject and a thread. You can also pin a comment on any text or block. Claude reads your decisions and comments, answers in the threads and builds the page again. The page refreshes by itself. Nothing is published until you say so.

You need Python 3.9 or newer and a browser.

## Try the demo (one minute)

```sh
cd ~/.claude/skills/review-changes
python3 scripts/review.py build demo/page.html demo/edits.json --dir /tmp/rv-demo
python3 scripts/review.py serve /tmp/rv-demo
```

Open the URL that it prints. Then:
- **Accept** or **Reject** a change.
- Select text and click **Comment**, or Alt-click any block.
- **General** in the top bar: a comment on the whole page.
- **Result** in the top bar: the page with your decisions.

## Use it with Claude

Tell Claude Code: "Propose your changes to `page.html` with review-changes." Claude writes the edits, builds the page, serves it and listens. When you are done, Claude writes the result with only the accepted changes.

## Tests

`python3 tests/test_review.py`, and `node tests/e2e.mjs` (Node 22 or newer and Google Chrome).
