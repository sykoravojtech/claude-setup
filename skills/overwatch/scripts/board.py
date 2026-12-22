#!/usr/bin/env python3
"""Overwatch board server: HTTP + SSE on 127.0.0.1, joins session files with live herdr data."""
import json, mimetypes, os, pathlib, queue, re, signal, subprocess, sys, threading, time, urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ow_live, ow_state  # noqa: E402

ASSETS = HERE.parent / "assets"
if os.environ.get("OW_CTX_DIR"):
    ow_live.CTX_DIR = pathlib.Path(os.environ["OW_CTX_DIR"])
if os.environ.get("OW_PROJECTS_DIR"):
    ow_live.PROJECTS_DIR = pathlib.Path(os.environ["OW_PROJECTS_DIR"])
PLACEHOLDER = b"<!doctype html><title>Overwatch</title><p>Board page not installed yet."
NAME_RE = re.compile(r"^[\w.\-]+$")
ADDR_RE = re.compile(r"^\w[\w.\-]*(/\w[\w.\-]*)?$")  # starts with a word char: no "..", no "-x"
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
TEXT_EXT = {".md", ".txt", ".json", ".log", ".py", ".csv", ".yml", ".yaml", ".toml", ".js", ".ts", ".tsx", ".css", ".sh", ".sql", ".diff", ".patch"}
DEBOUNCE = 0.2
GH_EVERY = 60
WAIT_AMBER_S = 1800   # 30 min
WAIT_RED_S = 7200     # 2 h
DIALOG_FOR = "Blocked on a dialog: open it in herdr"


def _valid(ts):
    return isinstance(ts, str) and ow_state._ts(ts).year < 9999


def _wait(s, status, status_ms, now):
    """Wait on the user: since (ISO), source, level by age, and what the user must do."""
    since = src = qfor = None
    if s is not None and s.get("status") == "done":
        s = None
        status = None
    qs = [q for q in ow_state._items(s or {}, "questions")
          if isinstance(q, dict) and q.get("status") == "open" and _valid(q.get("asked"))]
    if qs:
        q = min(qs, key=lambda x: ow_state._ts(x["asked"]))
        opts = q.get("options") if isinstance(q.get("options"), list) else []
        rec = q.get("recommended")
        qfor = str(q.get("text") or "") + (f" \u2192 {opts[rec]}" if isinstance(rec, int) and 0 <= rec < len(opts) else "")
    if s and _valid(s.get("waiting_since")):
        since, src = s["waiting_since"], "waiting_since"
    elif qs:
        since, src = q["asked"], "question"
    elif status == "blocked" and isinstance(status_ms, (int, float)):
        since = datetime.fromtimestamp(status_ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        src = "dialog"
    if src is None:
        return {"since": None, "source": None, "level": "none", "for": None}
    wf = s.get("waiting_for") if s else None
    fr = wf if isinstance(wf, str) and wf else qfor or (DIALOG_FOR if src == "dialog" else None)
    age = (now - ow_state._ts(since)).total_seconds()
    return {"since": since, "source": src, "for": fr,
            "level": "red" if age >= WAIT_RED_S else "amber" if age >= WAIT_AMBER_S else "none"}


def put_latest(q, item):
    """Put on a bounded queue; when it is full, drop the oldest item first."""
    while True:
        try:
            q.put_nowait(item)
            return
        except queue.Full:
            try:
                q.get_nowait()
            except queue.Empty:
                pass


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _read_json(path):
    try:
        d = json.loads(pathlib.Path(path).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def ui_version():
    """Changes when board.html or board.css change, so an open page can reload itself."""
    try:
        return "%d-%d" % (( ASSETS / "board.html").stat().st_mtime_ns, (ASSETS / "board.css").stat().st_mtime_ns)
    except OSError:
        return None


def finished_today():
    """Sessions archived today (local date), full file, newest first. A session that is back in sessions/ is left out."""
    root = ow_state._root()
    try:
        lines = (root / "events.log").read_text().splitlines()[-3000:]
    except OSError:
        return []
    today, seen, out = datetime.now().astimezone().date(), set(), []
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
            ts = datetime.strptime(e["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
        except (ValueError, KeyError, TypeError):
            continue
        n = e.get("session")
        if e.get("kind") != "archive" or ts.date() != today or not isinstance(n, str) or not NAME_RE.match(n) or n in seen:
            continue
        seen.add(n)
        if (root / "sessions" / f"{n}.json").exists():
            continue
        d = _read_json(root / "archive" / (e.get("file") or f"{n}.json"))
        if d:
            d["label"], d["id"] = ow_state.identity(n, d)
            d["name"] = n
            d["archived_at"] = e["ts"]
            out.append(d)
    return out


class Board:
    def __init__(self):
        self.lock = threading.Lock()      # guards the fields below
        self.act_lock = threading.Lock()  # one /act at a time (double-click guard)
        self.terminals = {}
        self.clients = []                 # queue.Queue per /stream client
        self.chats = []                   # {"q", "path", "addr"} per chat client
        self.outbox = {}                  # address -> [(text, name, qid)] waiting for a blocked terminal
        self.prs = {}
        self.timer = None
        self.ctx_watched = set()
        self.gh_wake = threading.Event()
        self.halt = threading.Event()
        self.watcher = ow_live.Watcher(self.on_file)
        self.events = ow_live.HcEvents(self.on_terminals)

    # ---- start / stop ----
    def start(self):
        root = ow_state._root()
        (root / "sessions").mkdir(parents=True, exist_ok=True)
        self.watcher.add(root / "sessions")
        self.watcher.add(ow_live.CTX_DIR)
        self.requeue()
        self.sync_watch()
        self.watcher.start()
        self.events.start()
        threading.Thread(target=self.gh_loop, daemon=True).start()
        threading.Thread(target=self.ui_loop, daemon=True).start()

    def stop(self):
        self.halt.set()
        self.gh_wake.set()
        self.events.stop()
        self.watcher.stop()

    def sync_watch(self):
        for f in (ow_state._root() / "sessions").glob("*.json"):
            self.watcher.add(f)  # add is a no-op for known paths
        # herdr rewrites ctx files in place, so the CTX_DIR watch misses them: watch each file
        want = {str(ow_live.CTX_DIR / f"{s['claude_session']}.json") for s in ow_state.load_all()
                if isinstance(s.get("claude_session"), str) and NAME_RE.match(s["claude_session"])}
        for p in want - self.ctx_watched:
            self.watcher.add(p)
        for p in self.ctx_watched - want:
            self.watcher.remove(p)
        self.ctx_watched = want

    def requeue(self):
        """After a restart the outbox is empty: put every queued answer back."""
        for s in ow_state.load_all():
            hc = s.get("hc")
            if not (isinstance(hc, str) and ADDR_RE.match(hc)):
                continue
            for q in ow_state._items(s, "questions"):
                if isinstance(q, dict) and q.get("delivery") == "queued" and isinstance(q.get("id"), str):
                    self.outbox.setdefault(hc, []).append(
                        (f"[overwatch-board] {q['id']}: {q.get('answer')}", s["name"], q["id"]))

    # ---- snapshot ----
    def snapshot(self):
        now = datetime.now(timezone.utc)
        with self.lock:
            terms = dict(self.terminals)
            prs = dict(self.prs)
        loaded = ow_state.load_all()
        sessions, leader, followed = [], None, set()
        for s in loaded:
            if s.get("hc"):
                followed.add(s["hc"])
            t = terms.get(s.get("hc")) or {}
            ms = t.get("status_ms")
            ctx = ow_live.read_ctx(s["claude_session"]) if isinstance(s.get("claude_session"), str) else None
            s["live"] = {"status": t.get("status"), "msg": t.get("msg"),
                         "idle_s": max(0, int(now.timestamp() - ms / 1000)) if isinstance(ms, (int, float)) else None,
                         "model": None, "effort": (ctx or {}).get("effort"),
                         "ctx": (ctx or {}).get("ctx"), "records": t.get("records") or []}
            s["wait"] = _wait(s, t.get("status"), ms, now)
            for qq in ow_state._items(s, "questions"):
                if isinstance(qq, dict):
                    qq["_gaps"] = ow_state.context_gaps(qq)
            if s.get("role") == "leader":
                leader = s
            else:
                sessions.append(s)
        nf, dismissed = [], self.dismissed()
        for a, t in terms.items():
            if t.get("claude") and t.get("state") == "live" and a not in followed and a not in dismissed:
                ms = t.get("status_ms")
                title = t["title"] if isinstance(t.get("title"), str) and len(t["title"]) >= 3 else None
                nf.append({"name": t.get("name") or title or a, "hc": a,
                           "where": t["labels"].get("herdr.space") or t["labels"].get("machine"),
                           "title": t.get("title"), "status": t.get("status"), "msg": t.get("msg"),
                           "idle_s": max(0, int(now.timestamp() - ms / 1000)) if isinstance(ms, (int, float)) else None,
                           "wait": _wait(None, t.get("status"), ms, now)})
        rows = [(x["name"], x["wait"]) for x in sessions + ([leader] if leader else []) + nf]
        waits = sorted(([n, w["level"], w["since"]] for n, w in rows if w["level"] != "none"),
                       key=lambda r: ow_state._ts(r[2]))
        archived = []
        for f in sorted((ow_state._root() / "archive").glob("*.json")):
            d = _read_json(f)
            archived.append({"name": f.stem, "label": ow_state.identity(f.stem, d)[0], "goal": d.get("goal"), "updated": d.get("updated")})
        return {"now": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "leader": leader, "sessions": sessions,
                "not_followed": nf, "order": [list(x) for x in ow_state.rank(loaded, now)],
                "prs": prs, "archived": archived, "waits": waits,
                "away": _read_json(ow_state._root() / "away.json"), "ui": ui_version(), "finished": finished_today()}

    def snapshot_json(self):
        return json.dumps(self.snapshot(), default=str)

    def push_soon(self):
        with self.lock:
            if self.timer is None:
                self.timer = threading.Timer(DEBOUNCE, self.push)
                self.timer.daemon = True
                self.timer.start()

    def push(self):
        with self.lock:
            self.timer = None
            if not self.clients:
                return
        try:
            data = self.snapshot_json()
        except Exception as e:  # never let a bad file stop pushes
            print("snapshot failed:", e, file=sys.stderr)
            return
        with self.lock:
            for q in self.clients:
                put_latest(q, ("snapshot", data))

    # ---- hc events ----
    def on_terminals(self, terms):
        with self.lock:
            old, self.terminals = self.terminals, terms
        self.flush_outbox()
        for c in list(self.chats):
            if c["addr"] and old.get(c["addr"]) != terms.get(c["addr"]):
                threading.Thread(target=self.send_screen, args=(c,), daemon=True).start()
        self.push_soon()

    def flush_outbox(self):
        ready = []
        with self.lock:
            for addr in list(self.outbox):
                t = self.terminals.get(addr)
                if t is None or t.get("state") == "finished":
                    for _, name, qid in self.outbox.pop(addr):
                        threading.Thread(target=self.mark, args=(name, qid, "not_delivered"), daemon=True).start()
                elif t.get("status") != "blocked":
                    ready += [(addr, *x) for x in self.outbox.pop(addr)]  # popped once: sent once
        for addr, text, name, qid in ready:
            ok = self.hc_send(addr, text)
            self.mark(name, qid, "delivered" if ok else "not_delivered")

    def mark(self, name, qid, delivery):
        if not (name and qid):
            return
        try:
            ow_state.write_answer(name, qid, {"delivery": delivery})
        except Exception as e:
            print("delivery mark failed:", e, file=sys.stderr)

    # ---- files ----
    def on_file(self, path):
        for c in list(self.chats):
            if c["path"] and str(c["path"]) == path and not c.get("timer"):
                c["timer"] = t = threading.Timer(DEBOUNCE, self.send_transcript, args=(c,))
                t.daemon = True
                t.start()
        self.sync_watch()
        self.push_soon()

    # ---- sending ----
    def hc_send(self, addr, text):
        try:
            r = subprocess.run(["hc", "send", "--", addr, text], capture_output=True, text=True, timeout=30)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def deliver(self, addr, text, name=None, qid=None):
        """Send now, queue while blocked, or report not_delivered. Never forces."""
        with self.lock:
            t = self.terminals.get(addr) if addr else None
            if t is None or t.get("state") == "finished":
                return "not_delivered"
            if t.get("status") == "blocked":
                # mark under the lock, before enqueueing: a flush cannot mark "delivered" first
                self.mark(name, qid, "queued")
                self.outbox.setdefault(addr, []).append((text, name, qid))
                return "queued"
        return "delivered" if self.hc_send(addr, text) else "not_delivered"

    # ---- /act ----
    def session_file(self, name):
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ValueError("bad session name")
        d = _read_json(ow_state._root() / "sessions" / f"{name}.json")
        if not d:
            raise ValueError(f"{name}: no readable session file")
        return d

    def leader_hc(self):
        v = _read_json(ow_state._root() / "board.json").get("leader")
        hc = v.get("hc") if isinstance(v, dict) else None
        return hc if isinstance(hc, str) and ADDR_RE.match(hc) else None

    def act(self, b):
        op, name = b.get("op"), b.get("session")
        with self.act_lock:
            try:
                out = self._act(op, name, b)
            except ow_state.Conflict:
                return {"ok": False, "error": "not saved, try again"}
            except (ValueError, KeyError) as e:
                return {"ok": False, "error": str(e) or type(e).__name__}
        ow_state.log_event("act", op=op, session=name, qid=b.get("qid"), text=b.get("text"),
                           delivery=out.get("delivery"), ok=out["ok"])
        self.push_soon()
        return out

    def kill_terminal(self, addr):
        """End the terminal's program. False when hc fails, for example when it already ended."""
        if not (isinstance(addr, str) and ADDR_RE.match(addr)):
            return False
        try:
            return subprocess.run(["hc", "kill", "--", addr], capture_output=True, text=True, timeout=30).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def dismissed(self):
        v = _read_json(ow_state._root() / "dismissed.json").get("hc")
        return set(v) if isinstance(v, list) else set()

    def _act(self, op, name, b):
        if op == "dismiss":  # hide a not-followed terminal from the board; the terminal itself is untouched
            if not (isinstance(name, str) and ADDR_RE.match(name)):
                raise ValueError("bad terminal address")
            killed = self.kill_terminal(name)
            p = ow_state._root() / "dismissed.json"
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(json.dumps({"hc": sorted(self.dismissed() | {name})}, indent=1))
            os.replace(tmp, p)
            return {"ok": True, "killed": killed}
        if op == "archive":  # move a followed session file to archive/; the terminal itself is untouched
            if not (isinstance(name, str) and NAME_RE.match(name)):
                raise ValueError("bad session name")
            sf = self.session_file(name)
            if sf.get("role") == "leader":
                raise ValueError("the leader cannot be archived")
            killed = self.kill_terminal(sf.get("hc"))
            try:
                dest = ow_state.archive(name)
            except OSError as e:
                raise ValueError(f"cannot archive {name}: {e}") from e
            ow_state.log_event("archive", session=name, file=dest.name, killed=killed)
            return {"ok": True, "killed": killed}
        try:
            sess = self.session_file(name)
        except ValueError:
            if op != "message" or not (isinstance(name, str) and ADDR_RE.match(name)):
                raise
            sess = {"hc": name}  # a not-followed terminal is addressed by its hc address
        hc, qid, text = sess.get("hc"), b.get("qid"), b.get("text")
        opt = b.get("option")
        for label, v in (("text", text), ("qid", qid), ("mode", b.get("mode"))):
            if v is not None and not isinstance(v, str):
                raise ValueError(f"{label} must be a string")
        if opt is not None and (isinstance(opt, bool) or not isinstance(opt, (int, str))):
            raise ValueError("option must be an index or a string")
        if hc is not None and not (isinstance(hc, str) and ADDR_RE.match(hc)):
            raise ValueError("bad terminal address in the session file")
        if op == "decagree":  # the user read a decision taken for them and agrees: it leaves "Answered without you"
            did = b.get("id")
            if not (isinstance(did, str) and did):
                raise ValueError("bad decision id")
            ow_state._modify_decision(name, did, lambda d: d.update(agreed_by_user=True, agreed_at=iso_now()))
            return {"ok": True}
        if op == "prapprove":
            url = b.get("url")
            if not (isinstance(url, str) and url.startswith("https://github.com/") and "/pull/" in url):
                raise ValueError("bad pr url")
            lead = self.leader_hc()
            if not lead:
                raise ValueError("no leader address in board.json")
            ow_state._modify_links(name, url, lambda ln: ln.update(merge="auto", approved_by_user=True, approved_at=iso_now()))
            ref = re.sub(r"^https://github\.com/([^/]+/[^/]+)/pull/(\d+).*$", r"\1#\2", url)
            return {"ok": True, "delivery": self.deliver(lead, f"[overwatch-board] The user approved {ref} on the board")}
        if op == "message":
            if not text:
                raise ValueError("text is required")
            return {"ok": True, "delivery": self.deliver(hc, text)}
        qs = [x for x in sess.get("questions") or [] if isinstance(x, dict) and x.get("id") == qid]
        if not qs:
            raise KeyError(f"no question {qid}")
        q, status, stamp = qs[0], qs[0].get("status"), iso_now()
        if op in ("explain", "ask"):
            if op == "explain" and b.get("mode") not in ("simpler", "example", "options", "why", "context"):
                raise ValueError("bad mode")
            if op == "ask" and not text:
                raise ValueError("text is required")
            entry = {"by": "user", "kind": op, "at": stamp}
            entry.update(mode=b["mode"]) if op == "explain" else entry.update(text=text)
            ow_state.append_thread(name, qid, entry)
            rewrite = (f' Rewrite context of {qid} as THE WORK, WHY YOU, AFTER, RISK, and one option_notes line '
                       f'per option. Explain every code name.' if b.get("mode") == "context" else "")
            msg = (f'[overwatch-board] explain {qid}: {b["mode"]}. Reply in the thread of {qid} in your state file '
                   f'(kind "explain", mode "{b["mode"]}", text, per_option).{rewrite}' if op == "explain" else
                   f"[overwatch-board] about {qid}: {text}. Reply in the thread of {qid} in your state file.")
            return {"ok": True, "delivery": self.deliver(hc, msg)}
        if op == "confirm":
            if status != "answered-by-overwatch":
                raise ValueError("question is not answered by overwatch")
            ow_state.write_answer(name, qid, {"confirmed": True})
            return {"ok": True, "delivery": "saved"}
        if op in ("answer", "override"):
            if sess.get("status") == "done":
                raise ValueError("session is done")
            resend = status == "answered-by-user" and q.get("delivery") == "not_delivered"
            if op == "answer" and status != "open" and not resend:
                raise ValueError("question is not open")
            if op == "override" and status != "answered-by-overwatch":
                raise ValueError("question is not answered by overwatch")
            if "picks" in b:
                text = self.pick_text(q, b["picks"])
            opts = q.get("options") or []
            if not text and isinstance(opt, int) and not isinstance(opt, bool) and 0 <= opt < len(opts):
                text = str(opts[opt])
            elif not text and isinstance(opt, str):
                text = opt
            if not text:
                raise ValueError("an answer is required")
            old = {"by": "overwatch", "kind": "answer", "text": q.get("answer")} if op == "override" else None
            ow_state.write_answer(name, qid, {"status": "answered-by-user", "answer": text,
                                              "answered_by": "user", "answered_at": stamp}, old)
            msg = f"[overwatch-board] {qid}: {text}" + (" (overrides overwatch)" if op == "override" else "")
            delivery = self.deliver(hc, msg, name, qid)
            if delivery != "queued":  # deliver() already marked it
                self.mark(name, qid, delivery)
            lh = self.leader_hc()
            if lh:
                self.deliver(lh, f"[overwatch-board] The user answered {name} {qid}: {text}")
            return {"ok": True, "delivery": delivery}
        raise ValueError(f"unknown op {op}")

    @staticmethod
    def pick_text(q, picks):
        """Answer text for a pick question: checked ids per group, in item order. Unknown ids raise."""
        items = [i for i in ow_state._items(q, "items") if isinstance(i, dict) and isinstance(i.get("id"), str)]
        bad = lambda s: not isinstance(s, str) or ";" in s or "\n" in s or "\r" in s
        if any(bad(i["id"]) or not isinstance(i.get("text"), str) or (i.get("group") is not None and bad(i["group"])) for i in items):
            raise ValueError("pick items need a text and no ; or newline in an id or a group")
        if q.get("kind") != "pick" or not isinstance(picks, list) or not all(isinstance(x, str) for x in picks):
            raise ValueError("picks must be a list of ids of a pick question")
        if set(picks) - {i["id"] for i in items}:
            raise ValueError("unknown item id")
        groups = {}
        for i in items:
            if i["id"] in picks:
                groups.setdefault(i.get("group") if isinstance(i.get("group"), str) and i["group"] else "Items", []).append(i["id"])
        return "; ".join(f"{g} {' '.join(v)}" for g, v in groups.items()) or "none"

    def open_in_herdr(self, name):
        try:
            hc = self.session_file(name).get("hc")
        except ValueError:
            hc = name  # a not-followed terminal is addressed by its hc address
        if not (isinstance(hc, str) and ADDR_RE.match(hc)):
            return {"ok": False, "error": "no terminal address"}
        try:
            r = subprocess.run(["herdr-app", "do", "agent.focus", "--terminal", hc],
                               capture_output=True, text=True, timeout=15)
            if r.returncode == 0:
                return {"ok": True}
        except (OSError, subprocess.SubprocessError):
            pass
        return {"ok": False, "copy": f"hc attach {hc}"}

    # ---- chat ----
    def find_transcript(self, s):
        cs = s.get("claude_session")
        if not isinstance(cs, str) or not NAME_RE.match(cs):
            return None
        return next(iter(sorted(ow_live.PROJECTS_DIR.glob(f"*/{cs}.jsonl"))), None)

    def open_chat(self, key):
        """Return a chat client for a session name or a not-followed hc address."""
        c = {"q": queue.Queue(maxsize=2), "path": None, "addr": None}
        try:
            s = self.session_file(key)
            c["path"] = self.find_transcript(s)
            hc = s.get("hc")
        except ValueError:
            hc = key
        if "/" in (hc or ""):  # remote terminal: its transcript is not local
            c["path"] = None
        if c["path"] is None:
            c["addr"] = hc
        self.chats.append(c)
        if c["path"]:
            self.watcher.add(c["path"])
            self.send_transcript(c)
        else:
            self.send_screen(c)
        return c

    def close_chat(self, c):
        if c in self.chats:
            self.chats.remove(c)
        p = c["path"]
        if p and not any(x["path"] == p for x in self.chats):
            self.watcher.remove(p)

    def send_transcript(self, c):
        c["timer"] = None
        put_latest(c["q"], ("chat", json.dumps({"mode": "transcript", "items": ow_live.read_chat(c["path"])})))

    def send_screen(self, c):
        if not (isinstance(c["addr"], str) and ADDR_RE.match(c["addr"])):
            put_latest(c["q"], ("chat", json.dumps({"mode": "screen", "text": "no terminal to read"})))
            return
        try:
            r = subprocess.run(["hc", "read", "--lines", "200", "--", c["addr"] or ""], capture_output=True,
                               text=True, timeout=15)
            text = r.stdout if r.returncode == 0 else f"hc read failed: {r.stderr.strip()}"
        except (OSError, subprocess.SubprocessError) as e:
            text = f"hc read failed: {e}"
        put_latest(c["q"], ("chat", json.dumps({"mode": "screen", "text": text})))

    # ---- gh ----
    def ui_loop(self):
        last = ui_version()
        while not self.halt.wait(1):
            v = ui_version()
            if v != last:
                last = v
                self.push_soon()

    def gh_loop(self):
        while not self.halt.is_set():
            self.gh_wake.wait(GH_EVERY)
            self.gh_wake.clear()
            with self.lock:
                if not self.clients:
                    continue
                known = dict(self.prs)
            urls = set()
            for s in ow_state.load_all():
                for l in s.get("links") if isinstance(s.get("links"), list) else []:
                    if isinstance(l, dict) and l.get("kind") == "pr" and isinstance(l.get("url"), str):
                        urls.add(l["url"])
            changed = False
            for u in sorted(urls):
                if (known.get(u) or {}).get("color") in ("merged", "closed") or self.halt.is_set():
                    continue
                r = ow_live.pr_status(u)
                if r and r != known.get(u):
                    with self.lock:
                        self.prs[u] = r
                    changed = True
            if changed:
                self.push_soon()


BOARD = Board()


class Handler(BaseHTTPRequestHandler):
    server_version = "overwatch"

    def log_message(self, *a):
        pass

    def send_bytes(self, code, body, ctype, sandbox=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("X-Content-Type-Options", "nosniff")
        if sandbox:  # a served page gets an opaque origin: it cannot call this board
            self.send_header("Content-Security-Policy", "sandbox allow-scripts")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _trusted(self, post=False):
        """403 unless Host and Origin are this server on loopback (stops CSRF and DNS rebinding)."""
        ok_hosts = {f"127.0.0.1:{self.server.server_address[1]}", f"localhost:{self.server.server_address[1]}"}
        origin = self.headers.get("Origin")
        ok = (self.headers.get("Host") in ok_hosts
              and (origin is None or origin in {"http://" + h for h in ok_hosts})
              and (not post or (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() == "application/json"))
        if not ok:
            self.send_bytes(403, b"forbidden", "text/plain")
        return ok

    def do_GET(self):
        if not self._trusted():
            return
        p = self.path.split("?")[0]
        if p == "/":
            f = ASSETS / "board.html"
            self.send_bytes(200, f.read_bytes() if f.is_file() else PLACEHOLDER, "text/html; charset=utf-8")
        elif p.startswith("/assets/"):
            try:
                f = (ASSETS / p[8:]).resolve()
                ok = ASSETS.resolve() in f.parents and f.is_file()
            except (ValueError, OSError):  # null byte, bad name
                ok = False
            if ok:
                self.send_bytes(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "application/octet-stream")
            else:
                self.send_bytes(404, b"not found", "text/plain")
        elif p == "/attachment":
            self.attachment(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query))
        elif p == "/file":
            self.file_link(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query))
        elif p == "/stream":
            self.stream(None)
        elif p.startswith("/chat/") and p.endswith("/stream"):
            self.stream(p[6:-7])
        else:
            self.send_bytes(404, b"not found", "text/plain")

    def attachment(self, qs):
        """Serve an image listed in the session file. The path comes from the file, never from the URL."""
        f = None
        try:
            name, qid, i = (qs[k][0] for k in ("session", "qid", "i"))
            sess = BOARD.session_file(name)
            q = next(x for x in ow_state._items(sess, "questions") if isinstance(x, dict) and x.get("id") == qid)
            a = ow_state._items(q, "attachments")[int(i)] if int(i) >= 0 else None
            p = pathlib.Path(a["path"]) if isinstance(a, dict) and a.get("kind") == "image" and isinstance(a.get("path"), str) else None
            if p and p.is_absolute() and p.suffix.lower() in IMG_TYPES and p.is_file():
                f, body = p, p.read_bytes()
        except (KeyError, ValueError, StopIteration, IndexError, TypeError, OSError):
            f = None
        if f is None:
            return self.send_bytes(404, b"not found", "text/plain")
        self.send_bytes(200, body, IMG_TYPES[f.suffix.lower()])

    def file_link(self, qs):
        """Serve the file of a session link with kind "file". The path comes from the file, never from the URL."""
        f = None
        try:
            name, i = (qs[k][0] for k in ("session", "i"))
            a = ow_state._items(BOARD.session_file(name), "links")[int(i)] if int(i) >= 0 else None
            if a and a.get("kind") == "file" and isinstance(a.get("path"), str) and a["path"]:
                p = ow_state._root() / pathlib.Path(a["path"]).expanduser()  # a relative path starts at the state root
                if p.is_file():
                    f, body = p, p.read_bytes()
        except (KeyError, ValueError, IndexError, TypeError, AttributeError, OSError, RuntimeError):
            pass
        if f is None:
            return self.send_bytes(404, b"not found", "text/plain")
        ext = f.suffix.lower()
        ctype = ("text/html; charset=utf-8" if ext in (".html", ".htm") else IMG_TYPES.get(ext) or
                 ("image/svg+xml" if ext == ".svg" else "text/plain; charset=utf-8" if ext in TEXT_EXT else "application/octet-stream"))
        self.send_bytes(200, body, ctype, sandbox=ext in (".html", ".htm", ".svg"))

    def stream(self, chat_key):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        b = BOARD
        q, chat = queue.Queue(maxsize=2), None
        try:
            if chat_key is None:
                with b.lock:
                    b.clients.append(q)
                b.gh_wake.set()
                q.put(("snapshot", b.snapshot_json()))
            else:
                chat = b.open_chat(chat_key)
                q = chat["q"]
            while True:
                try:
                    name, data = q.get(timeout=15)
                    self.wfile.write(f"event: {name}\ndata: {data}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except Exception:  # client gone or a failed first push
            pass
        finally:
            if chat is not None:
                b.close_chat(chat)
            elif chat_key is None:
                with b.lock:
                    if q in b.clients:
                        b.clients.remove(q)

    def do_POST(self):
        if not self._trusted(True):
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send_bytes(400, b'{"ok": false, "error": "bad json"}', "application/json")
        if self.path == "/act":
            out = BOARD.act(body)
        elif self.path == "/open":
            out = BOARD.open_in_herdr(body.get("session"))
        else:
            return self.send_bytes(404, b"not found", "text/plain")
        self.send_bytes(200, json.dumps(out).encode(), "application/json")


def serve():
    root = ow_state._root()
    port = int(os.environ.get("OW_PORT", 7878))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    BOARD.start()
    leader = _read_json(root / "board.json").get("leader")
    tmp = root / "board.json.tmp"
    tmp.write_text(json.dumps({"port": port, "pid": os.getpid(), "leader": leader}))
    os.replace(tmp, root / "board.json")
    signal.signal(signal.SIGTERM, lambda *a: threading.Thread(target=srv.shutdown, daemon=True).start())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        BOARD.stop()


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "serve":
        serve()
    elif cmd == "status":
        by = {s["name"]: s for s in ow_state.load_all()}
        for name, qid in ow_state.rank(list(by.values()), datetime.now(timezone.utc)):
            q = next(x for x in by[name]["questions"] if isinstance(x, dict) and x.get("id") == qid)
            print(f"{name} {qid} {q.get('text', '')}")
    elif cmd == "archive" and len(argv) > 2:
        dest = ow_state.archive(argv[2])
        print(dest)
        ow_state.log_event("archive", session=argv[2], file=dest.name)
    else:
        print("usage: board.py serve | status | archive <name>", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
