"""Overwatch state layer: load, validate, rank and safely write session files."""
import hashlib, json, os, pathlib, re, shutil, time, uuid
from datetime import datetime, timezone

DEFAULT_ROOT = os.path.expanduser("~/.overwatch")
SESSION_ENUMS = {"status": {"working", "blocked", "needs-user", "done"},
                 "role": {"leader", "follower"}}
QUESTION_ENUMS = {"kind": {"decision", "action", "review", "pick"},
                  "status": {"open", "answered-by-overwatch", "answered-by-user"}}
ATTACH_KINDS = {"image", "localhost", "link", "file"}
ANSWER_KEYS = {"status", "answer", "answered_by", "answered_at", "confirmed", "delivery"}
RETRIES = 3
ID_RE = re.compile(r"^(.+)-([0-9a-f]{6})$")


def identity(stem, data):
    """(label, id) of a session file. New files are <name>-<id>.json and hold "id". An old file keeps its name
    and gets a stable id derived from the name, in memory only, so a running follower never loses its path."""
    m = ID_RE.match(stem)
    if m and isinstance(data, dict) and data.get("id") == m.group(2):
        return (data.get("name") if isinstance(data.get("name"), str) and data["name"] else m.group(1)), m.group(2)
    return stem, hashlib.sha1(stem.encode()).hexdigest()[:6]


class Conflict(Exception):
    pass


def _root():
    # Read the env at call time so tests can set OW_ROOT per test.
    return pathlib.Path(os.environ.get("OW_ROOT", DEFAULT_ROOT))


def __getattr__(name):
    if name == "ROOT":
        return _root()
    raise AttributeError(name)


def _check(label, value, allowed):
    ok = value is None or (isinstance(value, str) and value in allowed)
    return [] if ok else [f"{label}: {value if isinstance(value, str) else repr(value)}"]


def _items(data, key):
    v = data.get(key)
    return v if isinstance(v, list) else []


def _load_one(f):
    data = json.loads(f.read_text())
    if not isinstance(data, dict):
        raise ValueError("top level is not an object")
    warns = []
    if not isinstance(data.get("name"), str) or not data["name"]:
        data["name"] = f.stem
        warns.append("name: missing or not a string")
    elif identity(f.stem, data)[0] != data["name"] and data["name"] != f.stem:  # the file name is the identity (a copied file keeps the old name)
        warns.append(f"name: {data['name']} != file {f.stem}")
    data["label"], data["id"] = identity(f.stem, data)
    data["name"] = f.stem
    for k, allowed in SESSION_ENUMS.items():
        warns += _check(k, data.get(k), allowed)
    for k in ("plan", "questions", "links", "log"):
        if data.get(k) is not None and not isinstance(data[k], list):
            warns.append(f"{k}: not a list")
    ws = data.get("waiting_since")
    if ws is not None and (not isinstance(ws, str) or _ts(ws) == datetime.max.replace(tzinfo=timezone.utc)):
        warns.append(f"waiting_since: {ws!r}")
    if data.get("waiting_for") is not None and not isinstance(data["waiting_for"], str):
        warns.append("waiting_for: not a string")
    for i, qq in enumerate(_items(data, "questions")):
        if not isinstance(qq, dict):
            warns.append(f"questions[{i}]: not an object")
            continue
        if not isinstance(qq.get("id"), str):
            warns.append(f"questions[{i}].id: missing or not a string")
        label = qq["id"] if isinstance(qq.get("id"), str) else i
        for k, allowed in QUESTION_ENUMS.items():
            warns += _check(f"{label}.{k}", qq.get(k), allowed)
        strs = lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)
        if qq.get("context") is not None and not strs(qq["context"]):
            warns.append(f"{label}.context: not a list of strings")
        notes = qq.get("option_notes")
        if notes is not None and not (strs(notes) and len(notes) == len(_items(qq, "options"))):
            warns.append(f"{label}.option_notes: not a list of strings matching options")
        if qq.get("kind") == "pick":
            its = qq.get("items")
            ids = [i.get("id") for i in its if isinstance(i, dict)] if isinstance(its, list) else []
            if not (isinstance(its, list) and all(isinstance(i, dict) and isinstance(i.get("id"), str)
                                                  and isinstance(i.get("text"), str) for i in its)):
                warns.append(f"{label}.items: a pick question needs a list of {{id, text}} objects")
            elif len(set(ids)) != len(ids):
                warns.append(f"{label}.items: ids repeat")
        att = qq.get("attachments")
        if att is not None and not (isinstance(att, list) and all(
                isinstance(a, dict) and isinstance(a.get("kind"), str) and a["kind"] in ATTACH_KINDS for a in att)):
            warns.append(f"{label}.attachments: not a list of objects with a valid kind")
        elif att:
            if any(isinstance(a.get("path"), str) and not os.path.isabs(a["path"]) for a in att):
                warns.append(f"{label}.attachments: path must be absolute")
    data["_warnings"] = warns
    return data


def load_all():
    out = []
    for f in sorted((_root() / "sessions").glob("*.json")):
        try:
            data, err = _load_one(f), None
        except Exception as e:  # one bad file must never hide the board
            data, err = {"name": f.stem, "_warnings": []}, str(e) or type(e).__name__
        try:
            data["_mtime"] = f.stat().st_mtime
        except OSError:
            data["_mtime"] = None
        data.update(_file=str(f), _error=err)
        out.append(data)
    return out


def _ts(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)  # naive means UTC
    except ValueError:
        return datetime.max.replace(tzinfo=timezone.utc)


def rank(sessions, now):
    items = []
    for s in sessions:
        if s.get("_error") or s.get("status") == "done" or not isinstance(s.get("name"), str):
            continue
        todo = sum(1 for p in _items(s, "plan") if isinstance(p, dict) and not p.get("done"))
        for qq in _items(s, "questions"):
            if isinstance(qq, dict) and isinstance(qq.get("id"), str) and qq.get("status") == "open":
                items.append((_ts(qq.get("asked")), -todo, s["name"], qq["id"]))
    items.sort()
    return [(n, i) for _, _, n, i in items]


def context_gaps(q):
    """The parts a no-context reader still misses in an open question, as short labels."""
    if q.get("status") != "open":
        return []
    strs = lambda v: [x for x in v if isinstance(x, str) and x.strip()] if isinstance(v, list) else []
    gaps = []
    if len(strs(q.get("context"))) < 3:
        gaps.append("context")
    opts, notes = _items(q, "options"), q.get("option_notes")
    if q.get("kind") == "decision" and opts and not (
            isinstance(notes, list) and len(notes) == len(opts) and len(strs(notes)) == len(opts)):
        gaps.append("option notes")
    if q.get("kind") == "pick" and any(
            not (isinstance(i, dict) and isinstance(i.get("note"), str) and i["note"].strip())
            for i in _items(q, "items")):
        gaps.append("item notes")
    return gaps


def _write_tmp(path, text):
    _tmp(path).write_text(text)


def _tmp(path):
    return path.with_name(path.name + ".tmp")


def _modify(name, qid, fn):
    """Re-read, apply fn to the question, write temp, check mtime, replace. Retry on change."""
    path = _root() / "sessions" / f"{name}.json"
    for _ in range(RETRIES):
        try:
            mtime = path.stat().st_mtime_ns
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as e:
            raise ValueError(f"{name}: cannot read session file: {e}") from e
        qq = next((x for x in _items(data, "questions")
                   if isinstance(x, dict) and x.get("id") == qid), None)
        if qq is None:
            raise KeyError(qid)
        fn(qq)
        tmp = _tmp(path)
        _write_tmp(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        if path.stat().st_mtime_ns == mtime:
            os.replace(tmp, path)
            return qq
        tmp.unlink(missing_ok=True)
    raise Conflict(f"{name}: file kept changing")


def write_answer(name, qid, change, thread_entry=None):
    """Write answer fields; an optional thread entry goes in the same write (a retry cannot double it)."""
    bad = set(change) - ANSWER_KEYS
    if bad:
        raise ValueError(f"not allowed: {sorted(bad)}")

    def fn(qq):
        if thread_entry is not None:
            qq.setdefault("thread", []).append(thread_entry)
        qq.update(change)
    return _modify(name, qid, fn)


def append_thread(name, qid, entry):
    _modify(name, qid, lambda qq: qq.setdefault("thread", []).append(entry))


def archive(name):
    root = _root()
    (root / "archive").mkdir(parents=True, exist_ok=True)
    dest = root / "archive" / f"{name}.json"
    if dest.exists():  # an old file without an id met a file of the same name: keep both
        dest = root / "archive" / f"{name}-{uuid.uuid4().hex[:6]}.json"
    shutil.move(str(root / "sessions" / f"{name}.json"), dest)
    return dest


def log_event(kind, **fields):
    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind, **fields})
    with open(root / "events.log", "a") as f:
        f.write(line + "\n")


def _modify_links(name, url, fn):
    """Like _modify, for the pr link with this url."""
    path = _root() / "sessions" / f"{name}.json"
    for _ in range(RETRIES):
        try:
            mtime = path.stat().st_mtime_ns
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as e:
            raise ValueError(f"{name}: cannot read session file: {e}") from e
        ln = next((x for x in _items(data, "links") if isinstance(x, dict) and x.get("kind") == "pr" and x.get("url") == url), None)
        if ln is None:
            raise KeyError(url)
        fn(ln)
        tmp = _tmp(path)
        _write_tmp(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        if path.stat().st_mtime_ns == mtime:
            os.replace(tmp, path)
            return ln
        tmp.unlink(missing_ok=True)
    raise Conflict(f"{name}: file kept changing")


def _modify_decision(name, did, fn):
    """Like _modify, for the decisions_taken item with this id."""
    path = _root() / "sessions" / f"{name}.json"
    for _ in range(RETRIES):
        try:
            mtime = path.stat().st_mtime_ns
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as e:
            raise ValueError(f"{name}: cannot read session file: {e}") from e
        d = next((x for x in _items(data, "decisions_taken") if isinstance(x, dict) and x.get("id") == did), None)
        if d is None:
            raise KeyError(did)
        fn(d)
        tmp = _tmp(path)
        _write_tmp(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        if path.stat().st_mtime_ns == mtime:
            os.replace(tmp, path)
            return d
        tmp.unlink(missing_ok=True)
    raise Conflict(f"{name}: file kept changing")
