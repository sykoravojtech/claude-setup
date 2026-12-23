#!/usr/bin/env python3
"""Print {terminal address: {model, ctx}} for each live Claude agent. No LLM calls."""
import glob, json, os, subprocess

def hc(*a):
    return json.loads(subprocess.run(["hc", *a, "--json"], capture_output=True, text=True, timeout=10).stdout)

def last_usage(path):
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400_000))
        lines = f.read().decode("utf-8", "replace").splitlines()
    for line in reversed(lines):
        try:
            m = json.loads(line).get("message") or {}
        except ValueError:
            continue
        u = m.get("usage")
        if u and m.get("model") and not str(m["model"]).startswith("<"):
            return m["model"], u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    return None, None

out = {}
for t in hc("ls").get("terminals", []):
    if t.get("agent") != "claude-code":
        continue
    try:
        pid = hc("get", t["address"])["foreground"]["pid"]
        sid = json.load(open(os.path.expanduser(f"~/.claude/sessions/{pid}.json")))["sessionId"]
        path = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{sid}.jsonl"))[0]
        model, ctx = last_usage(path)
        if model:
            out[t["address"]] = {"model": model, "tokens": ctx}
            # effort and ctx % come from the statusline wrapper (appears after the session's next statusline refresh).
            try:
                out[t["address"]].update(json.load(open(os.path.expanduser(f"~/.local/state/herdr-app/claude-sessions/{sid}.json"))))
            except (OSError, ValueError):
                pass
    except Exception:  # shortcut: a terminal without a readable session just shows no model line
        pass
print(json.dumps(out))
