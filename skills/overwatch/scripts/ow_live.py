"""Live sources for the overwatch board: hc events, context files, transcripts, gh, kqueue."""
import json
import os
import pathlib
import select
import subprocess
import threading
import time

CTX_DIR = pathlib.Path.home() / ".local/state/herdr-app/claude-sessions"
PROJECTS_DIR = pathlib.Path.home() / ".claude/projects"


# ---- hc events ----

def _records(raw):
    """Records come as {id: {title, state, ...}}; accept a list too."""
    if isinstance(raw, dict):
        raw = [dict(v, id=k) for k, v in raw.items() if isinstance(v, dict)]
    return [{"id": r.get("id"), "title": r.get("title"), "state": r.get("state")}
            for r in raw or [] if isinstance(r, dict)]


def parse_hc_event(line):
    """One `hc events` JSON line -> {address: terminal summary}. Bad input gives {}."""
    try:
        terms = json.loads(line).get("terminals") or []
    except (ValueError, AttributeError):
        return {}
    if isinstance(terms, dict):
        terms = list(terms.values())
    out = {}
    for t in terms:
        if not isinstance(t, dict) or not t.get("address"):
            continue
        status = t.get("status") or {}
        argv = (t.get("foreground") or {}).get("argv") or []
        out[t["address"]] = {
            "address": t["address"],
            "name": t.get("name"),
            "title": t.get("title"),
            "state": t.get("state"),
            "status": status.get("state"),
            "msg": status.get("msg"),
            "status_ms": t.get("status_ms"),
            "labels": t.get("labels") or {},
            "records": _records(t.get("records")),
            "claude": status.get("app") == "claude-code" or "claude" in argv,
        }
    return out


def _refresh(cmd):
    """First line of `hc events` is a full snapshot: read it, stop the process. {} on failure."""
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return {}
    timer = threading.Timer(5, p.kill)
    timer.start()
    try:
        return parse_hc_event(p.stdout.readline())
    finally:
        timer.cancel()
        p.kill()
        p.stdout.close()
        p.wait()


# `hc ls --json` is a thin summary (no title, msg, labels), so refresh uses an events snapshot.
_RELOAD = {"created", "lost", "restarted", "keep", "finished", "removed", "missed", "title", "labels"}


class HcEvents(threading.Thread):
    """Runs `hc events --json`, keeps the full terminal map, calls on_change(map) when it changes."""

    def __init__(self, on_change, cmd=None, restart_delay=2.0, snap_cmd=None):
        super().__init__(daemon=True)
        self.on_change = on_change
        self.cmd = cmd or ["hc", "events", "--json"]
        self.snap_cmd = snap_cmd or ["hc", "events", "--json"]
        self.terms = {}
        self.restart_delay = restart_delay
        self._halt = threading.Event()
        self._proc = None
        self._plock = threading.Lock()  # makes stop() and Popen atomic

    def run(self):
        while not self._halt.is_set():
            try:
                with self._plock:
                    if self._halt.is_set():
                        break
                    self._proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE,
                                                  stderr=subprocess.DEVNULL, text=True)
                for line in self._proc.stdout:
                    if self._apply(line):
                        self.on_change(dict(self.terms))
                self._proc.stdout.close()
                self._proc.wait()
            except OSError:
                pass  # hc missing for now: try again after the delay
            self._halt.wait(self.restart_delay)

    def _apply(self, line):
        """Update self.terms from one line; True if it changed."""
        try:
            d = json.loads(line)
        except ValueError:
            return False
        if not isinstance(d, dict):
            return False
        if "terminals" in d:  # snapshot: replace the map
            terms = parse_hc_event(line)
            if not terms:
                return False
            self.terms = terms
            return True
        if d.get("method") != "event":
            return False  # heartbeat and other noise
        p = d.get("params") or {}
        typ, addr, data = p.get("type"), p.get("terminal"), p.get("data") or {}
        if typ in ("turn", "size", "doc"):
            return False
        t = self.terms.get(addr)
        if typ == "status" and t is not None and isinstance(data.get("status"), dict):
            st = data["status"]
            t = dict(t, status=st.get("state"), msg=st.get("msg"),
                     status_ms=data.get("status_ms") or int(time.time() * 1000),
                     records=_records(data.get("records")),
                     claude=t["claude"] or st.get("app") == "claude-code")
            self.terms = dict(self.terms, **{addr: t})
            return True
        if typ == "status" or typ in _RELOAD or t is None:
            fresh = _refresh(self.snap_cmd)
            if not fresh:
                return False  # refresh failed: keep the old map
            self.terms = fresh
            return True
        return False

    def stop(self):
        with self._plock:
            self._halt.set()
            p = self._proc
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(2)
            except subprocess.TimeoutExpired:
                p.kill()


# ---- context % ----

def read_ctx(claude_session):
    try:
        d = json.loads((CTX_DIR / f"{claude_session}.json").read_text())
        return {"effort": d.get("effort"), "ctx": d.get("ctx")}
    except (OSError, ValueError, AttributeError):
        return None


# ---- transcripts ----

def transcript_path(claude_session, cwd):
    slug = cwd.replace("/", "-").replace(".", "-")
    return PROJECTS_DIR / slug / f"{claude_session}.jsonl"


def _first_line(v, n=80):
    if isinstance(v, list):
        v = " ".join(b.get("text", "") for b in v if isinstance(b, dict))
    return str(v or "").strip().split("\n")[0][:n]


def _tool_input(inp):
    inp = inp if isinstance(inp, dict) else {}
    for k in ("command", "file_path", "path", "pattern", "url", "description"):
        if inp.get(k):
            return str(inp[k])
    return json.dumps(inp)[:80]


def read_chat(path, limit=50, before=None):
    """Last `limit` chat items (older than `before`, an ISO ts). Tool runs fold into one item."""
    items, calls = [], {}
    try:
        lines = pathlib.Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []

    def add(kind, ts, text=""):
        items.append({"kind": kind, "ts": ts, "text": text, "calls": []})

    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        msg = d.get("message")
        if d.get("type") not in ("user", "assistant") or not isinstance(msg, dict) or d.get("isSidechain"):
            continue
        ts = d.get("timestamp")
        kind = "you" if d["type"] == "user" else "claude"
        content = msg.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text" and (b.get("text") or "").strip():
                add(kind, ts, b["text"])
            elif t == "tool_use":
                if not items or items[-1]["kind"] != "tools":
                    add("tools", ts)
                call = {"tool": b.get("name"), "input": _tool_input(b.get("input")), "result": ""}
                items[-1]["calls"].append(call)
                calls[b.get("id")] = call
            elif t == "tool_result":
                call = calls.get(b.get("tool_use_id"))
                if call is None:  # result without its call in view
                    if not items or items[-1]["kind"] != "tools":
                        add("tools", ts)
                    call = {"tool": "?", "input": "", "result": ""}
                    items[-1]["calls"].append(call)
                call["result"] = _first_line(b.get("content"))
    if before:
        items = [i for i in items if i["ts"] and i["ts"] < before]
    return items[-limit:]


# ---- gh ----

def pr_status(url):
    """{"color", "title"} for a PR, or None if gh fails."""
    try:
        r = subprocess.run(["gh", "pr", "view", url, "--json",
                            "state,statusCheckRollup,mergeStateStatus,title"],
                           capture_output=True, text=True, timeout=30, check=True)
        d = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if d.get("state") == "MERGED":
        color = "merged"
    elif d.get("state") == "CLOSED":
        color = "closed"  # closed without merge: grey, never green
    else:
        bad = pend = False
        for c in d.get("statusCheckRollup") or []:
            if c.get("__typename") == "StatusContext":
                s = c.get("state")
                bad |= s in ("FAILURE", "ERROR")
                pend |= s in ("PENDING", "EXPECTED")
            else:
                bad |= c.get("conclusion") in ("FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "CANCELLED", "ACTION_REQUIRED")
                pend |= c.get("status") != "COMPLETED"
        bad |= d.get("mergeStateStatus") == "DIRTY"
        if bad:
            color = "red"
        elif pend or d.get("mergeStateStatus") == "BEHIND":
            color = "yellow"
        else:
            color = "green"
    return {"color": color, "title": d.get("title", "")}


# ---- kqueue watcher ----

O_EVTONLY = 0x8000  # macOS: open for events only, does not block unmount
_FFLAGS = (select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_ATTRIB
           | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME)
_GONE = select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME


class Watcher(threading.Thread):
    """kqueue vnode watch on files and directories. on_change(path) gets the path as a str."""

    def __init__(self, on_change, tick=0.5):
        super().__init__(daemon=True)
        self.on_change = on_change
        self.tick = tick
        self.kq = select.kqueue()
        self.lock = threading.Lock()
        self.fds = {}        # path -> fd
        self.pending = set()  # paths that did not exist at last attempt
        self._halt = threading.Event()

    def _open(self, path):
        """Open and register path; False if it does not exist. Caller holds the lock."""
        try:
            fd = os.open(path, O_EVTONLY)
        except OSError:
            return False
        ev = select.kevent(fd, select.KQ_FILTER_VNODE, select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                           _FFLAGS)
        self.kq.control([ev], 0)
        self.fds[path] = fd
        return True

    def _close(self, path):
        fd = self.fds.pop(path, None)
        if fd is not None:
            os.close(fd)  # closing the fd drops its kevent

    def add(self, path):
        path = str(path)
        with self.lock:
            if path not in self.fds and not self._open(path):
                self.pending.add(path)

    def remove(self, path):
        path = str(path)
        with self.lock:
            self.pending.discard(path)
            self._close(path)

    def run(self):
        while not self._halt.is_set():
            try:
                events = self.kq.control(None, 16, self.tick)
            except (OSError, ValueError):
                break
            fired = []
            with self.lock:
                by_fd = {fd: p for p, fd in self.fds.items()}
                for e in events:
                    path = by_fd.get(e.ident)
                    if path is None:
                        continue
                    if e.fflags & _GONE:  # atomic write swapped the inode: reopen the path
                        self._close(path)
                        if not self._open(path):
                            self.pending.add(path)
                    fired.append(path)
                for path in list(self.pending):  # retry paths that appeared since
                    if self._open(path):
                        self.pending.discard(path)
                        fired.append(path)
            for path in dict.fromkeys(fired):
                self.on_change(path)

    def stop(self):
        self._halt.set()
        self.join(self.tick + 1)
        with self.lock:
            for p in list(self.fds):
                self._close(p)
        self.kq.close()
