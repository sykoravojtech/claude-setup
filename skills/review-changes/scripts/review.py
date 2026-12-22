#!/usr/bin/env python3
"""Review proposed edits to one HTML file in a local overlay.

  build  SOURCE EDITS.json --dir DIR [--icon IMAGE]   write the review page DIR/index.html and DIR/meta.json
  serve  DIR [--port N]                serve DIR on 127.0.0.1; the page saves to DIR/decisions.json
  status DIR                           print every change with its decision and comment
  wait   DIR [--quiet S]               block until the user has written to Claude and paused; print the status (run in the background)
  reply  DIR TARGET TEXT [--done]      add Claude's message to a thread (a change id, a comment id such as c1, or "general")
  apply  DIR [--out FILE]              write the result: accepted edits applied, all others left as they were
  export DIR [--out FILE] [...]        write the change record (JSON): applied changes and the ones not applied, no threads

DIR/decisions.json holds the review: {"changes": {id: {decision, h, thread}}, "notes": [{id, anchor, status, thread}],
"general": {"thread"}}. A thread is a list of {who: "user" | "claude", text, at}. Every write goes through one file lock.
"""
import argparse
import contextlib
import datetime
import fcntl
import functools
import hashlib
import html
import json
import os
import re
import shutil
import time
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
BLOCK_RE = re.compile(r"<(p|div|ul|ol|li|h[1-6]|table|thead|tbody|section|blockquote|pre|details)\b", re.I)
TR_RE = re.compile(r"<tr\b([^>]*)>", re.I)


def fail(msg):
    sys.exit(f"review: {msg}")


def load(source, edits_path):
    """Read the source and the edits. Every 'old' must occur exactly once, and no two edits may overlap."""
    text = Path(source).read_text()
    data = json.loads(Path(edits_path).read_text())
    edits = data["edits"] if isinstance(data, dict) else data
    spans, seen = [], set()
    for n, e in enumerate(edits, 1):
        eid = str(e.get("id") or n)
        if eid in seen:
            fail(f"edit {n}: duplicate id {eid!r}")
        seen.add(eid)
        # One idea can touch several places (a new column touches every row): "parts" holds them, decided together.
        parts = e.get("parts") or [{"old": e.get("old", ""), "new": e.get("new", "")}]
        h = hashlib.sha1("\0\0".join(p.get("old", "") + "\0" + p.get("new", "") for p in parts).encode()).hexdigest()[:10]
        for k, part in enumerate(parts, 1):
            old, new = part.get("old", ""), part.get("new", "")
            where = f"edit {eid}" + (f" part {k}" if len(parts) > 1 else "")
            if not old:
                fail(f"{where}: 'old' is empty. To insert, quote an anchor in 'old' and repeat it in 'new'.")
            if old == new:
                fail(f"{where}: 'old' and 'new' are the same")
            count = text.count(old)
            if count != 1:
                fail(f"{where}: 'old' occurs {count} times in the source; it must occur once: {old[:100]!r}")
            start = text.index(old)
            spans.append(dict(e, id=eid, n=n, start=start, end=start + len(old), h=h, old=old, new=new, part=k))
    spans.sort(key=lambda s: s["start"])
    for a, b in zip(spans, spans[1:]):
        if b["start"] < a["end"]:
            fail(f"edits {a['id']} and {b['id']} overlap in the source")
    return text, spans, data.get("title") if isinstance(data, dict) else None


def splice(text, spans, piece):
    out, pos = [], 0
    for s in spans:
        out += [text[pos:s["start"]], piece(s)]
        pos = s["end"]
    return "".join(out + [text[pos:]])


def trim(old, new):
    """Split into (head, old middle, new middle, tail). Cuts fall on word or tag boundaries, never inside a tag."""
    def cut(a, b, i):  # True when position i splits both strings between two words or at a tag edge
        def at(t):
            return i == 0 or i == len(t) or t[i - 1].isspace() or t[i - 1] == ">" or t[i].isspace() or t[i] == "<"
        return at(a) and at(b)
    lim = min(len(old), len(new))
    i = 0
    while i < lim and old[i] == new[i]:
        i += 1
    while i and not cut(old, new, i):
        i -= 1
    j = 0
    while j < lim - i and old[-1 - j] == new[-1 - j]:
        j += 1
    while j and not (cut(old, old, len(old) - j) and cut(new, new, len(new) - j)):
        j -= 1
    head, tail = old[:i], old[len(old) - j:]
    mo, mn = old[i:len(old) - j], new[i:len(new) - j]
    if not all(s.count("<") == s.count(">") for s in (head, tail, mo, mn)):
        return "", old, new, ""
    return head, mo, mn, tail


def wrap_html(mid, kind, attr):
    if not mid.strip():
        return mid
    core = mid.strip()
    lead, trail = mid[:mid.index(core)], mid[mid.index(core) + len(core):]
    return lead + wrap_core(core, kind, attr) + trail


def wrap_core(mid, kind, attr):
    if mid.lstrip().lower().startswith("<tr"):
        cls = "rv-row" if kind == "ins" else "rv-delrow"

        def tag(m):
            attrs = m.group(1)
            attrs = re.sub(r'class="', f'class="{cls} ', attrs, 1) if 'class="' in attrs else attrs + f' class="{cls}"'
            return f"<tr{attrs} {attr}>"
        return TR_RE.sub(tag, mid)
    if BLOCK_RE.search(mid):
        return f'<div class="rv-{"add" if kind == "ins" else "cut"}" {attr}>{mid}</div>'
    return f'<{kind} class="rv" {attr}>{mid}</{kind}>'


def unmarkable(text, pos):
    """True when pos is in <head>, inside a tag, or in an element whose content is not HTML (style, script, title, textarea)."""
    b = text[:pos].lower()
    if b.rfind("<") > b.rfind(">"):
        return True
    if "<body" not in b and ("<head" in b or "<style" in b):
        return True
    return any(b.rfind("<" + t) > b.rfind("</" + t + ">") for t in ("style", "script", "title", "textarea"))


def summary(s):
    if s.get("title"):
        return s["title"]
    head, mo, mn, tail = trim(s["old"], s["new"])
    plain = lambda t: " ".join(re.sub(r"<[^>]+>", " ", html.unescape(t)).split())
    txt = plain(mn) or plain(mo)
    verb = "Add" if not mo.strip() else "Remove" if not mn.strip() else "Change"
    return f"{verb}: {txt[:70]}{'…' if len(txt) > 70 else ''}"


def build(a):
    src, out = Path(a.source).resolve(), Path(a.dir).resolve()
    if src.suffix.lower() not in (".html", ".htm"):
        fail(f"{src.name}: only HTML files are supported")
    text, spans, title = load(src, a.edits)
    silent = set()

    def mark(s):
        if unmarkable(text, s["start"]):
            silent.add(s["id"])
            return s["new"]  # a mark here would break the CSS, JS, head or tag: preview the new text unmarked
        head, mo, mn, tail = trim(s["old"], s["new"])
        attr = f'data-c="{html.escape(s["id"])}"'
        return head + wrap_html(mo, "del", attr) + wrap_html(mn, "ins", attr) + tail

    marked = splice(text, spans, mark)
    first = {}
    for s in sorted(spans, key=lambda s: (s["n"], s["part"])):
        first.setdefault(s["id"], s)
    changes = [{"id": s["id"], "n": s["n"], "h": s["h"], "title": summary(s), "why": s.get("why", ""), "silent": s["id"] in silent} for s in first.values()]
    title = title or f"Review: {src.name}"
    build_id = f"{time.time():.3f}"
    data = {"title": title, "file": str(src), "changes": changes, "build": build_id}
    out.mkdir(parents=True, exist_ok=True)
    for f in ("overlay.css", "overlay.js"):
        shutil.copyfile(ASSETS / f, out / f)
    icon = Path(a.icon) if a.icon else ASSETS / "favicon.svg"
    if not icon.is_file():
        fail(f"--icon {icon}: no such file")
    shutil.copyfile(icon, out / ("review-icon" + icon.suffix.lower()))
    # the last icon link in <head> wins, so the tab shows the review icon, not the page's own
    head = f'<link rel="stylesheet" href="overlay.css">\n<link rel="icon" href="review-icon{icon.suffix.lower()}">'
    page = marked.replace("</head>", head + "\n</head>", 1) if "</head>" in marked else head + marked
    blob = json.dumps(data).replace("</", "<\\/")  # no backslash inside an f-string: Python 3.9 to 3.11 refuse it
    tail = (f'<script id="rv-data" type="application/json">{blob}</script>\n'
            '<script src="overlay.js"></script>\n')
    page = page.replace("</body>", tail + "</body>", 1) if "</body>" in page else page + tail
    (out / "index.html").write_text(page)
    meta = {"source": str(src), "edits": str(Path(a.edits).resolve()), "title": title, "changes": changes, "build": build_id}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"built {len(changes)} changes into {out / 'index.html'}")




def decisions(d):
    p = Path(d) / "decisions.json"
    return norm(json.loads(p.read_text()) if p.exists() else {})


def norm(st):
    """Fill the shape, and move the first format (one comment string per change) into threads."""
    st.setdefault("changes", {})
    st.setdefault("notes", [])
    g = st.get("general")
    if not isinstance(g, dict):
        st["general"] = {"thread": [{"who": "user", "text": g, "at": ""}] if g else []}
    for c in st["changes"].values():
        if "thread" not in c:
            c["thread"] = [{"who": "user", "text": c["comment"], "at": ""}] if c.get("comment") else []
        c.pop("comment", None)
    for th in [st["general"]["thread"]] + [c["thread"] for c in st["changes"].values()] + [n["thread"] for n in st["notes"]]:
        for m in th:
            if m.get("who") != "claude":
                m["who"] = "user"  # any other name in an old file is the user
    return st


@contextlib.contextmanager
def locked(d):
    """Read, change and write decisions.json under one lock, so the page and the CLI never overwrite each other."""
    d = Path(d)
    with open(d / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        st = decisions(d)
        yield st
        tmp = d / "decisions.json.tmp"
        tmp.write_text(json.dumps(st, indent=2, ensure_ascii=False))
        tmp.replace(d / "decisions.json")


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def find_thread(st, meta, target):
    """The thread holder for a target: "general", a comment id (c1...) or a change id."""
    if target == "general":
        return st["general"]
    note = next((n for n in st["notes"] if n["id"] == target), None)
    if note:
        return note
    if target in {c["id"] for c in meta["changes"]}:
        return st["changes"].setdefault(target, {"thread": []})
    raise ValueError(f"unknown target {target!r}")


def do_op(st, meta, op, who="user"):
    """Apply one operation from the page (who="user") or from the CLI (who="claude")."""
    kind = op.get("op")
    text = str(op.get("text", "")).strip()[:5000]
    if kind == "decide":
        c = next((c for c in meta["changes"] if c["id"] == op.get("id")), None)
        if not c or op.get("decision") not in ("accept", "reject", None):
            raise ValueError("bad decide")
        st["changes"].setdefault(c["id"], {"thread": []}).update(decision=op["decision"], h=c["h"])
    elif kind == "say":
        if not text:
            raise ValueError("empty message")
        find_thread(st, meta, str(op.get("target")))["thread"].append({"who": who, "text": text, "at": now()})
    elif kind == "note":
        a = op.get("anchor")
        if not text or not isinstance(a, dict) or not (a.get("q") or a.get("css")):
            raise ValueError("a comment needs text and an anchor")
        a = {k: str(a[k])[:1000] for k in ("quote", "q", "pre", "post", "css", "kind") if a.get(k)}
        nid = f"c{max([int(n['id'][1:]) for n in st['notes']] + [0]) + 1}"
        st["notes"].append({"id": nid, "anchor": a, "status": "open", "thread": [{"who": who, "text": text, "at": now()}]})
        return nid
    elif kind == "resolve":
        note = next((n for n in st["notes"] if n["id"] == op.get("id")), None)
        if not note or op.get("status") not in ("open", "done"):
            raise ValueError("bad resolve")
        note["status"] = op["status"]
    else:
        raise ValueError(f"unknown op {kind!r}")


def waiting(thread):
    return bool(thread) and thread[-1]["who"] != "claude"


def current(meta, dec):
    """Each change with its live decision. A decision made on an older version of an edit no longer counts."""
    for c in meta["changes"]:
        st = dec["changes"].get(c["id"], {})
        ok = st.get("h") == c["h"]
        yield c, (st.get("decision") if ok else None), st.get("thread", []), (bool(st.get("decision")) and not ok)


def show(thread, pad="       "):
    for m in thread:
        who = "claude" if m["who"] == "claude" else "you"
        print(f"{pad}{who}{' ' + m['at'] if m.get('at') else ''}: " + m["text"].replace("\n", "\n" + pad + "  "))


def status(a):
    meta, dec = json.loads((Path(a.dir) / "meta.json").read_text()), decisions(a.dir)
    counts, wait = {}, []
    print("CHANGES")
    for c, d, thread, stale in current(meta, dec):
        counts[d or "undecided"] = counts.get(d or "undecided", 0) + 1
        print(f"{c['n']:>3}. [{d or 'undecided'}{', edit changed since' if stale else ''}] {c['id']}: {c['title']}")
        show(thread)
        if waiting(thread):
            wait.append(c["id"])
    if dec["notes"]:
        print("COMMENTS ON THE PAGE")
    for n in dec["notes"]:
        a = n["anchor"]
        print(f"  {n['id']} [{n['status']}] on {a.get('kind', 'text')}: \"{a.get('quote', '')[:160]}\"")
        if a.get("css"):
            print(f"       element: {a['css']}")
        show(n["thread"])
        if n["status"] == "open" and waiting(n["thread"]):
            wait.append(n["id"])
    if dec["general"]["thread"]:
        print("GENERAL")
        show(dec["general"]["thread"])
        if waiting(dec["general"]["thread"]):
            wait.append("general")
    print("totals: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print("waiting for Claude: " + (", ".join(wait) or "none"))


def waiting_now(dec):
    """Every thread where the user wrote last, keyed with its length so a new message counts as new."""
    out = {f"{cid}:{len(c['thread'])}" for cid, c in dec["changes"].items() if waiting(c.get("thread", []))}
    out |= {f"{n['id']}:{len(n['thread'])}" for n in dec["notes"] if n["status"] == "open" and waiting(n["thread"])}
    if waiting(dec["general"]["thread"]):
        out.add(f"general:{len(dec['general']['thread'])}")
    return out


def set_presence(d, state):
    (Path(d) / ".claude.json").write_text(json.dumps({"state": state, "pid": os.getpid(), "at": time.time()}))


def presence(d):
    """listening while a wait process is alive; working for 15 minutes after it returns; else away."""
    try:
        p = json.loads((Path(d) / ".claude.json").read_text())
    except (OSError, ValueError):
        return "away"
    if p["state"] == "listening":
        try:
            os.kill(p["pid"], 0)
            return "listening"
        except OSError:
            return "away"
    return "working" if time.time() - p["at"] < 900 else "away"


def wait(a):
    d = Path(a.dir)
    f = d / "decisions.json"
    set_presence(d, "listening")
    last, since = None, 0.0
    while True:
        w = waiting_now(decisions(d))
        stamp = (f.stat().st_mtime if f.exists() else 0, frozenset(w))
        if w and stamp != last:
            last, since = stamp, time.time()
        elif w and time.time() - since >= a.quiet:
            break
        time.sleep(1)
    set_presence(d, "working")
    status(a)


def reply(a):
    meta = json.loads((Path(a.dir) / "meta.json").read_text())
    with locked(a.dir) as st:
        try:
            do_op(st, meta, {"op": "say", "target": a.target, "text": a.text}, who="claude")
            if a.done:
                do_op(st, meta, {"op": "resolve", "id": a.target, "status": "done"})
        except ValueError as e:
            fail(str(e))
    print(f"replied on {a.target}{' and resolved it' if a.done else ''}")


def apply(a):
    d = Path(a.dir)
    meta = json.loads((d / "meta.json").read_text())
    text, spans, _ = load(meta["source"], meta["edits"])
    live = {c["id"]: dec for c, dec, _, _ in current(meta, decisions(d))}
    result = splice(text, spans, lambda s: s["new"] if live.get(s["id"]) == "accept" else s["old"])
    out = Path(a.out) if a.out else d / ("result" + Path(meta["source"]).suffix)
    out.write_text(result)
    ids = {s["id"] for s in spans}
    n = sum(1 for i in ids if live.get(i) == "accept")
    print(f"applied {n} of {len(ids)} edits to {out}; the source is unchanged")


def state_out(root):
    out = decisions(root)
    out["build"] = json.loads((Path(root) / "meta.json").read_text()).get("build")
    out["claude"] = presence(root)
    return out


def export(a):
    """The change record of one review: what was applied and why, and what was not. Threads stay out."""
    d = Path(a.dir)
    meta = json.loads((d / "meta.json").read_text())
    _, spans, _ = load(meta["source"], meta["edits"])
    plain = lambda t: " ".join(re.sub(r"<[^>]+>", " ", html.unescape(t)).split())
    parts = {}
    for s in sorted(spans, key=lambda s: (s["n"], s["part"])):
        head, mo, mn, tail = trim(s["old"], s["new"])
        parts.setdefault(s["id"], []).append({"removed": plain(mo), "added": plain(mn), "before_html": s["old"], "after_html": s["new"]})
    applied, not_applied = [], []
    for c, dec, _, _ in current(meta, decisions(d)):
        row = {"n": c["n"], "id": c["id"], "title": c["title"], "why": plain(c["why"])}
        if dec == "accept":
            applied.append({**row, "parts": parts[c["id"]]})
        else:
            not_applied.append({**row, "decision": dec or "undecided"})
    record = {"title": meta["title"], "source": Path(meta["source"]).name, "artifact": a.artifact, "from_version": a.from_version,
              "to_version": a.to_version, "reviewer": a.reviewer, "exported_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "applied": applied, "not_applied": not_applied}
    out = Path(a.out) if a.out else d / "changes.json"
    out.write_text(json.dumps({k: v for k, v in record.items() if v is not None}, indent=2, ensure_ascii=False))
    print(f"wrote {out}: {len(applied)} applied, {len(not_applied)} not applied")


def serve(a):
    root = Path(a.dir).resolve()
    source_dir = Path(json.loads((root / "meta.json").read_text())["source"]).parent

    class Handler(SimpleHTTPRequestHandler):
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".html": "text/html; charset=utf-8",
                          ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def translate_path(self, path):  # a file not in DIR comes from the source's folder (images, styles)
            p = Path(super().translate_path(path))
            if p.exists():
                return str(p)
            alt = (source_dir / p.relative_to(root)).resolve() if p.is_relative_to(root) else p
            return str(alt) if alt.is_relative_to(source_dir) and alt.exists() else str(p)

        def do_GET(self):
            if self.path.split("?")[0] == "/api/state":
                return self.reply(200, json.dumps(state_out(root)).encode())
            super().do_GET()

        def do_POST(self):
            if self.path != "/api/op":
                return self.reply(404, b'{"error":"not found"}')
            try:
                op = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                meta = json.loads((root / "meta.json").read_text())  # read each time: a rebuild changes it
                with locked(root) as st:
                    made = do_op(st, meta, op)
                out = state_out(root)
                if made:
                    out["made"] = made
                self.reply(200, json.dumps(out).encode())
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                self.reply(400, json.dumps({"error": str(e)}).encode())

        def reply(self, code, body):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=str(root)))
    except OSError:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(root)))
    print(f"review page: http://127.0.0.1:{httpd.server_address[1]}/", flush=True)
    httpd.serve_forever()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("source")
    b.add_argument("edits")
    b.add_argument("--dir", required=True)
    b.add_argument("--icon", help="an image for the browser tab (svg, png or ico); default: a pencil")
    s = sub.add_parser("serve")
    s.add_argument("dir")
    s.add_argument("--port", type=int, default=8790)
    st = sub.add_parser("status")
    st.add_argument("dir")
    w = sub.add_parser("wait")
    w.add_argument("dir")
    w.add_argument("--quiet", type=float, default=8, help="seconds with no new message before it returns")
    r = sub.add_parser("reply")
    r.add_argument("dir")
    r.add_argument("target")
    r.add_argument("text")
    r.add_argument("--done", action="store_true", help="also resolve the comment")
    ap = sub.add_parser("apply")
    ap.add_argument("dir")
    ap.add_argument("--out")
    ex = sub.add_parser("export")
    ex.add_argument("dir")
    ex.add_argument("--out")
    ex.add_argument("--artifact", help="the URL the result was published to")
    ex.add_argument("--from-version", type=int)
    ex.add_argument("--to-version", type=int)
    ex.add_argument("--reviewer", help="who decided")
    a = p.parse_args()
    {"build": build, "serve": serve, "status": status, "wait": wait, "reply": reply, "apply": apply, "export": export}[a.cmd](a)


if __name__ == "__main__":
    main()
