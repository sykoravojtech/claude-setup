#!/usr/bin/env python3
"""Report per-agent model, effort, context %, and git branch to the Herdr sidebar."""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time

SOURCE = "worktree-label"
INTERVAL_SECONDS = 6
LOCK_PATH = os.path.expanduser("~/.local/state/herdr/worktree-label.lock")
LOG_PATH = os.path.expanduser("~/.local/state/herdr/worktree-label.log")
CACHE_DIR = os.path.expanduser("~/.local/state/herdr/plugins/worktree-label/statusline")
CLAUDE_PROJECTS = os.path.expanduser("~/.claude/projects")
GROK_SESSIONS = os.path.expanduser("~/.grok/sessions")
WORKTREE_RE = re.compile(
    r"(/[^\s\"']+?/(?:\.claude|\.herdr)/worktrees/[^ \n\"'/]+)"
)
EFFORT_TOKENS = ("e_low", "e_med", "e_high", "e_xhigh", "e_max")
CTX_TOKENS = ("ctx_ok", "ctx_warn", "ctx_hot")
BADGE_TOKENS = ("badge", "badge_ok", "badge_warn", "badge_hot")
TITLE_TOKENS = (
    "title_idle",
    "title_working",
    "title_blocked",
    "title_done",
    "title_unknown",
)
TITLE_KEY = {
    "idle": "title_idle",
    "working": "title_working",
    "blocked": "title_blocked",
    "done": "title_done",
    "unknown": "title_unknown",
}
TITLE_GLYPH = {
    "idle": "○",
    "working": "◐",
    "blocked": "×",
    "done": "✓",
    "unknown": "·",
}
REPORT_TOKENS = ("badge", "branch", "worktree") + CTX_TOKENS + TITLE_TOKENS
EFFORT_KEY = {
    "low": "e_low",
    "medium": "e_med",
    "med": "e_med",
    "high": "e_high",
    "xhigh": "e_xhigh",
    "max": "e_max",
}
def herdr_bin() -> str:
    return os.environ.get("HERDR_BIN_PATH") or "herdr"


def herdr(*args: str) -> dict:
    completed = subprocess.run(
        [herdr_bin(), *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or completed.stdout.strip())
    payload = json.loads(completed.stdout)
    return payload.get("result") or {}


def tail_text(path: str, nbytes: int = 350_000) -> str:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - nbytes))
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return ""


def git_branch(path: str | None) -> str | None:
    if not path:
        return None
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(path):
        path = os.path.dirname(path)
    if not path or not os.path.isdir(path):
        return None
    try:
        branch = subprocess.check_output(
            ["git", "-C", path, "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None
    if not branch or branch == "HEAD":
        return None
    return branch


def short_model(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.lower()
    if "opus" in text:
        return "opus"
    if "sonnet" in text:
        return "sonnet"
    if "haiku" in text:
        return "haiku"
    match = re.search(r"(\d+\.\d+)", text)
    if "grok" in text and match:
        return match.group(1)
    if "grok" in text:
        return "grok"
    return raw.split("/")[-1].split("[")[0][:16]


def effort_token(raw: str | None) -> tuple[str, str] | None:
    if not raw:
        return None
    key = EFFORT_KEY.get(raw.lower().strip())
    if not key:
        return None
    return key, raw.lower().strip()


AUTO_COMPACT_BUFFER_PCT = 16.5


def ctx_token(pct: int | None) -> tuple[str, str] | None:
    if pct is None:
        return None
    pct = max(0, min(100, int(pct)))
    if pct < 50:
        name = "ctx_ok"
    elif pct < 80:
        name = "ctx_warn"
    else:
        name = "ctx_hot"
    return name, f"{pct}%"


def used_from_remaining(remaining) -> int | None:
    if remaining is None:
        return None
    try:
        remaining = float(remaining)
    except (TypeError, ValueError):
        return None
    usable = max(
        0.0,
        ((remaining - AUTO_COMPACT_BUFFER_PCT) / (100.0 - AUTO_COMPACT_BUFFER_PCT))
        * 100.0,
    )
    return max(0, min(100, round(100.0 - usable)))


def used_from_raw_pct(used) -> int | None:
    if used is None:
        return None
    try:
        used = float(used)
    except (TypeError, ValueError):
        return None
    return max(
        0,
        min(100, round(used / (100.0 - AUTO_COMPACT_BUFFER_PCT) * 100.0)),
    )


def claude_jsonl_path(session_id: str, cwd: str | None) -> str | None:
    encoded = (cwd or "").replace("/", "-").lstrip("-")
    candidates = []
    if encoded:
        candidates.append(os.path.join(CLAUDE_PROJECTS, encoded, f"{session_id}.jsonl"))
        candidates.append(
            os.path.join(CLAUDE_PROJECTS, f"-{encoded}", f"{session_id}.jsonl")
        )
    if os.path.isdir(CLAUDE_PROJECTS):
        for name in os.listdir(CLAUDE_PROJECTS):
            path = os.path.join(CLAUDE_PROJECTS, name, f"{session_id}.jsonl")
            if os.path.isfile(path):
                return path
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def ctx_from_usage(usage, model: str | None) -> int | None:
    if not isinstance(usage, dict):
        return None
    used = 0
    for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            used += value
    if used <= 0:
        return None
    model_text = str(model or "").lower()
    window = 1_000_000 if "1m" in model_text else 200_000
    if used > window:
        window = 1_000_000
    usable_window = window * (100.0 - AUTO_COMPACT_BUFFER_PCT) / 100.0
    return max(0, min(100, int(round(100 * used / usable_window))))


def parse_claude_jsonl(path: str) -> dict:
    out: dict = {}
    worktree = None
    last_cwd = None
    last_usage = None
    for line in tail_text(path).splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue

        def walk(node, depth=0):
            nonlocal worktree, last_cwd, last_usage
            if not isinstance(node, dict) or depth > 5:
                return
            model = node.get("modelId") or node.get("model")
            if isinstance(model, str) and "claude" in model.lower():
                out["model"] = model
            if isinstance(node.get("effort"), str):
                out["effort"] = node["effort"]
            cwd = node.get("cwd")
            if isinstance(cwd, str) and cwd.startswith("/"):
                last_cwd = cwd
                if node.get("isWorktree") is True or "/.claude/worktrees/" in cwd:
                    worktree = cwd
            window = node.get("context_window")
            if isinstance(window, dict):
                remaining = used_from_remaining(window.get("remaining_percentage"))
                raw = used_from_raw_pct(window.get("used_percentage"))
                if remaining is not None:
                    out["ctx"] = remaining
                elif raw is not None:
                    out["ctx"] = raw
            usage = node.get("usage")
            if isinstance(usage, dict) and (
                "input_tokens" in usage or "cache_read_input_tokens" in usage
            ):
                last_usage = usage
            for value in node.values():
                if isinstance(value, dict):
                    walk(value, depth + 1)
                elif isinstance(value, list) and depth < 3:
                    for item in value[:8]:
                        if isinstance(item, dict):
                            walk(item, depth + 1)

        walk(obj)
    if out.get("ctx") is None:
        estimated = ctx_from_usage(last_usage, out.get("model"))
        if estimated is not None:
            out["ctx"] = estimated
    chosen = worktree or last_cwd
    branch = git_branch(chosen)
    if branch:
        out["branch"] = branch
    return out


def grok_session_dir(session_id: str, cwd: str | None) -> str | None:
    if not session_id:
        return None
    if cwd:
        from urllib.parse import quote

        encoded = quote(cwd, safe="")
        path = os.path.join(GROK_SESSIONS, encoded, session_id)
        if os.path.isdir(path):
            return path
    if not os.path.isdir(GROK_SESSIONS):
        return None
    for name in os.listdir(GROK_SESSIONS):
        path = os.path.join(GROK_SESSIONS, name, session_id)
        if os.path.isdir(path):
            return path
    return None


def parse_grok_session(path: str) -> dict:
    out: dict = {}
    summary_path = os.path.join(path, "summary.json")
    signals_path = os.path.join(path, "signals.json")
    try:
        summary = json.load(open(summary_path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        summary = {}
    model = summary.get("current_model_id")
    if model:
        out["model"] = model
    effort = summary.get("reasoning_effort")
    if effort:
        out["effort"] = effort
    try:
        signals = json.load(open(signals_path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        signals = {}
    usage = signals.get("contextWindowUsage")
    used = signals.get("contextTokensUsed")
    window = signals.get("contextWindowTokens")
    if isinstance(usage, (int, float)):
        out["ctx"] = max(0, min(99, int(round(usage))))
    elif isinstance(used, (int, float)) and isinstance(window, (int, float)) and window:
        out["ctx"] = max(0, min(99, int(round(100 * used / window))))
    text = tail_text(os.path.join(path, "updates.jsonl"), 200_000)
    matches = WORKTREE_RE.findall(text)
    for match in reversed(matches):
        branch = git_branch(match)
        if branch:
            out["branch"] = branch
            break
    return out


def load_statusline_cache(pane_id: str) -> dict:
    path = os.path.join(CACHE_DIR, f"{pane_id.replace(':', '_')}.json")
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if data.get("ctx_v") != 2:
        data.pop("ctx", None)
    return data


def tokens_from_info(info: dict) -> dict[str, str | None]:
    tokens = {name: None for name in REPORT_TOKENS}
    model = short_model(info.get("model"))
    effort = effort_token(info.get("effort"))
    ctx = ctx_token(info.get("ctx") if isinstance(info.get("ctx"), int) else None)
    parts = []
    kind = (info.get("kind") or "").strip()
    if kind:
        parts.append(kind)
    if model:
        parts.append(model)
    if effort:
        parts.append(effort[1])
    badge = " ".join(parts) or None
    if badge:
        tokens["badge"] = badge
    if ctx:
        tokens[ctx[0]] = ctx[1]
    else:
        for name in CTX_TOKENS:
            tokens.pop(name, None)
    branch = info.get("branch")
    if branch:
        tokens["branch"] = branch
    title = (info.get("title") or "").strip()
    if title:
        status = (info.get("status") or "unknown").lower()
        glyph = TITLE_GLYPH.get(status, TITLE_GLYPH["unknown"])
        tokens[TITLE_KEY.get(status, "title_unknown")] = f"{glyph} {title}"
    else:
        for name in TITLE_TOKENS:
            tokens.pop(name, None)
    return tokens


def report(pane_id: str, tokens: dict[str, str | None]) -> None:
    args = ["pane", "report-metadata", pane_id, "--source", SOURCE]
    for name, value in tokens.items():
        if value:
            args.extend(["--token", f"{name}={value}"])
        else:
            args.extend(["--clear-token", name])
    subprocess.run(
        [herdr_bin(), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def tab_labels() -> dict[str, str]:
    labels: dict[str, str] = {}
    for workspace in herdr("workspace", "list").get("workspaces") or []:
        workspace_id = workspace.get("workspace_id")
        if not workspace_id:
            continue
        for tab in herdr("tab", "list", "--workspace", workspace_id).get("tabs") or []:
            tab_id = tab.get("tab_id")
            label = tab.get("label")
            if tab_id and label:
                labels[tab_id] = label
    return labels


def collect(agent: dict, labels: dict[str, str]) -> dict[str, str | None]:
    pane_id = agent.get("pane_id") or ""
    kind = agent.get("agent") or ""
    session_id = (agent.get("agent_session") or {}).get("value")
    cwd = agent.get("foreground_cwd") or agent.get("cwd")
    info: dict = {
        "kind": kind,
        "title": (
            labels.get(agent.get("tab_id") or "")
            or (agent.get("terminal_title_stripped") or "").strip()
            or kind
            or pane_id
        ),
        "status": agent.get("agent_status"),
    }
    if kind == "claude" and session_id:
        path = claude_jsonl_path(session_id, cwd)
        if path:
            info.update(parse_claude_jsonl(path))
    elif kind == "grok" and session_id:
        path = grok_session_dir(session_id, cwd)
        if path:
            info.update(parse_grok_session(path))
    cache = load_statusline_cache(pane_id)
    for key in ("model", "effort", "ctx", "branch"):
        if cache.get(key) not in (None, ""):
            info[key] = cache[key]
    if not info.get("branch"):
        info["branch"] = git_branch(cwd)
    return tokens_from_info(info)


def sync(state: dict[str, dict[str, str | None]]) -> None:
    agents = herdr("agent", "list").get("agents") or []
    labels = tab_labels()
    live: set[str] = set()
    for agent in agents:
        pane_id = agent.get("pane_id")
        if not pane_id:
            continue
        live.add(pane_id)
        tokens = collect(agent, labels)
        if state.get(pane_id) == tokens:
            continue
        report(pane_id, tokens)
        state[pane_id] = tokens
    for pane_id in list(state):
        if pane_id not in live:
            state.pop(pane_id, None)


def daemonize() -> None:
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    if os.fork() > 0:
        os._exit(0)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    log_fd = os.open(LOG_PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    null_fd = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null_fd, 0)
    os.dup2(log_fd, 1)
    os.dup2(log_fd, 2)
    os.close(null_fd)
    if log_fd > 2:
        os.close(log_fd)


def acquire_lock():
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    handle = open(LOCK_PATH, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "once"
    state: dict[str, dict[str, str | None]] = {}
    if mode == "once":
        sync(state)
        return 0
    if mode != "watch":
        print(f"usage: {sys.argv[0]} [once|watch]", file=sys.stderr)
        return 2
    daemonize()
    lock = acquire_lock()
    if lock is None:
        return 0
    misses = 0
    try:
        while True:
            try:
                sync(state)
                misses = 0
            except Exception:
                misses += 1
                if misses >= 8:
                    return 1
            time.sleep(INTERVAL_SECONDS)
    finally:
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
