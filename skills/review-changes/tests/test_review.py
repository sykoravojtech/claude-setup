"""Self-test for review.py: build marks every kind of change, apply keeps only accepted edits. Run: python3 tests/test_review.py"""
import json
import subprocess
import urllib.request
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "scripts" / "review.py"
SRC = """<!doctype html><html><head><title>t</title><style>main { max-width: 900px; }</style></head><body><main>
<p>The poem is short and isn't sweet.</p>
<table><tbody>
<tr><td>A</td><td>one</td></tr>
<tr class="x"><td>B</td><td>two</td></tr>
</tbody></table>
<p>Keep this <code>code</code> line.</p>
<h2>End</h2>
<p>alpha</p><p>beta</p>
</main></body></html>
"""
EDITS = {"title": "test", "edits": [
    {"id": "inline", "old": "is short and isn't sweet.", "new": "ends with forty bees.", "why": "Stale."},
    {"id": "row", "old": '<tr class="x"><td>B</td><td>two</td></tr>',
     "new": '<tr class="x"><td>B</td><td>two</td></tr>\n<tr><td>C</td><td>three</td></tr>'},
    {"id": "append", "old": "Keep this <code>code</code> line.", "new": "Keep this <code>code</code> line. And more."},
    {"id": "block", "old": "<h2>End</h2>", "new": "<h2>End</h2>\n<p>A new paragraph.</p>"},
    {"id": "cut", "old": "<tr><td>A</td><td>one</td></tr>", "new": ""},
    {"id": "multi", "parts": [{"old": "<p>alpha</p>", "new": "<p>ALPHA</p>"}, {"old": "<p>beta</p>", "new": "<p>BETA</p>"}]},
]}


def run(*args):
    r = subprocess.run([sys.executable, "-I", str(TOOL), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / "page.html").write_text(SRC)
    run("build", str(t / "page.html"), str(t / "e.json") if (t / "e.json").write_text(json.dumps({"edits": [{"id": "css", "old": "max-width: 900px;", "new": "max-width: 1200px;"}]})) else "", "--dir", str(t / "css"))
    css = (t / "css" / "index.html").read_text()
    assert "<style>main { max-width: 1200px; }</style>" in css, "an edit inside <style> must stay valid CSS (no <ins>/<del>)"
    (t / "edits.json").write_text(json.dumps(EDITS))
    run("build", str(t / "page.html"), str(t / "edits.json"), "--dir", str(t / "rv"))
    page = (t / "rv" / "index.html").read_text()
    # inline: only the changed words are marked, the shared head stays plain
    assert 'The poem <del class="rv" data-c="inline">is short and isn\'t sweet.</del>' in page, page
    assert '<ins class="rv" data-c="inline">ends with forty bees.</ins>' in page
    # row: the new row is tagged, the old row is untouched
    assert '<tr class="rv-row" data-c="row"><td>C</td>' in page
    assert '<tr class="x"><td>B</td>' in page
    assert ' <ins class="rv" data-c="append">And more.</ins>' in page
    assert '<div class="rv-add" data-c="block"><p>A new paragraph.</p></div>' in page
    assert '<tr class="rv-delrow" data-c="cut"><td>A</td>' in page
    assert page.count('data-c="multi"') == 4, page  # two parts, each a del and an ins
    assert [c["id"] for c in json.loads((t / "rv" / "meta.json").read_text())["changes"]].count("multi") == 1
    assert page.count('<link rel="icon" href="review-icon.svg">') == 1 and (t / "rv" / "review-icon.svg").is_file()
    assert page.count('<link rel="stylesheet" href="overlay.css">') == 1 and 'src="overlay.js"' in page
    # a bad edit is refused
    (t / "bad.json").write_text(json.dumps({"edits": [{"old": "<td>", "new": "x"}]}))
    r = subprocess.run([sys.executable, "-I", str(TOOL), "build", str(t / "page.html"), str(t / "bad.json"), "--dir", str(t / "rv2")],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "occurs 4 times" in r.stderr, r.stderr
    # decisions: accept inline + row, reject block, a stale decision on append (old format), cut undecided
    meta = json.loads((t / "rv" / "meta.json").read_text())
    h = {c["id"]: c["h"] for c in meta["changes"]}
    (t / "rv" / "decisions.json").write_text(json.dumps({"changes": {
        "inline": {"decision": "accept", "h": h["inline"], "comment": "ok"},
        "append": {"decision": "accept", "h": "old-version"},
    }, "general": "looks fine"}))
    # the server: ops go through one lock; the CLI reply lands in the same file
    srv = subprocess.Popen([sys.executable, "-I", str(TOOL), "serve", str(t / "rv"), "--port", "0"], stdout=subprocess.PIPE, text=True)
    try:
        url = srv.stdout.readline().split()[-1]

        def post(o, code=200):
            req = urllib.request.Request(url + "api/op", json.dumps(o).encode(), {"content-type": "application/json"})
            try:
                with urllib.request.urlopen(req) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                assert e.code == code, (e.code, e.read())
                return None
        post({"op": "decide", "id": "row", "decision": "accept"})
        post({"op": "decide", "id": "block", "decision": "reject"})
        post({"op": "decide", "id": "multi", "decision": "accept"})
        post({"op": "decide", "id": "nope", "decision": "accept"}, 400)
        made = post({"op": "note", "text": "Say how many bees.", "anchor": {"kind": "text", "quote": "Keep this", "q": "Keepthis", "pre": "", "post": "code"}})["made"]
        assert made == "c1", made
        post({"op": "note", "text": "", "anchor": {"q": "x"}}, 400)
        st = post({"op": "say", "target": "inline", "text": "Use the exact date."})
        assert [m["who"] for m in st["changes"]["inline"]["thread"]] == ["user", "user"], st  # the old comment became the first message
        # wait returns once the user wrote and then paused; it marks Claude as listening, then working
        import time
        w = subprocess.Popen([sys.executable, "-I", str(TOOL), "wait", str(t / "rv"), "--quiet", "4"], stdout=subprocess.PIPE, text=True)
        time.sleep(1.5)  # still inside the quiet window, so it is listening
        with urllib.request.urlopen(url + "api/state") as r:
            assert json.loads(r.read())["claude"] == "listening"
        out_w, _ = w.communicate(timeout=20)  # c1 and inline already wait, so it returns after the quiet second
        assert "waiting for Claude: inline, c1" in out_w, out_w
        with urllib.request.urlopen(url + "api/state") as r:
            assert json.loads(r.read())["claude"] == "working"
        run("reply", str(t / "rv"), "c1", "Added the number.", "--done")
        run("reply", str(t / "rv"), "general", "Thanks.")
        with urllib.request.urlopen(url + "api/state") as r:
            st = json.loads(r.read())
        assert st["notes"][0]["status"] == "done" and st["notes"][0]["thread"][-1]["who"] == "claude", st
        assert [m["who"] for m in st["general"]["thread"]] == ["user", "claude"], st
    finally:
        srv.terminate()
    out = run("status", str(t / "rv"))
    assert "[accept] inline" in out and "[reject] block" in out and "[undecided, edit changed since] append" in out, out
    assert "c1 [done] on text" in out and "claude" in out and "waiting for Claude: inline" in out, out
    run("apply", str(t / "rv"))
    run("export", str(t / "rv"), "--to-version", "2")
    rec = json.loads((t / "rv" / "changes.json").read_text())
    assert [c["id"] for c in rec["applied"]] == ["inline", "row", "multi"], rec["applied"]
    assert {c["id"]: c["decision"] for c in rec["not_applied"]} == {"append": "undecided", "block": "reject", "cut": "undecided"}, rec["not_applied"]
    assert rec["applied"][0]["parts"][0]["added"] == "ends with forty bees." and len(rec["applied"][2]["parts"]) == 2
    assert "thread" not in json.dumps(rec) and rec["to_version"] == 2
    res = (t / "rv" / "result.html").read_text()
    assert "ends with forty bees." in res and "short" not in res
    assert "<p>ALPHA</p><p>BETA</p>" in res, res
    assert "<td>C</td>" in res and "And more." not in res and "A new paragraph." not in res and "<td>A</td>" in res
    assert (t / "page.html").read_text() == SRC  # the source is never touched
print("ok")
