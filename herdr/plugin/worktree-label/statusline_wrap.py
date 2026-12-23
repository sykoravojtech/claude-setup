#!/usr/bin/env python3
"""Claude statusLine wrapper: report model/effort/ctx/branch, then run the real statusline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

CACHE_DIR = os.path.expanduser("~/.local/state/herdr/plugins/worktree-label/statusline")
SESSION_DIR = os.path.expanduser("~/.local/state/herdr-app/claude-sessions")
SOURCE = "worktree-label"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def used_from_window(window: dict) -> int | None:
    """Percent of the full context of the model (used_percentage counts against the auto-compact window)."""
    tokens, size = window.get("total_input_tokens"), window.get("context_window_size")
    if not isinstance(tokens, (int, float)) or not size:
        return None
    return max(0, min(100, round(tokens / size * 100)))


def git_branch(path: str | None) -> str | None:
    if not path:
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
    return raw.split("[")[0][:16]


def main() -> int:
    payload = sys.stdin.read()
    pane_id = os.environ.get("HERDR_PANE_ID")
    herdr = os.environ.get("HERDR_BIN_PATH") or "herdr"
    try:
        data = json.loads(payload) if payload.strip() else {}
    except json.JSONDecodeError:
        data = {}

    # The Herdr app has no HERDR_PANE_ID: key the same facts by Claude session for its sidebar mod.
    if data.get("session_id"):
        try:
            os.makedirs(SESSION_DIR, exist_ok=True)
            window = data.get("context_window") or {}
            with open(os.path.join(SESSION_DIR, f"{data['session_id']}.json"), "w", encoding="utf-8") as handle:
                json.dump({
                    "effort": ((data.get("effort") or {}).get("level") or "").lower() or None,
                    "ctx": used_from_window(window if isinstance(window, dict) else {}),
                }, handle)
        except OSError:
            pass

    if pane_id and data:
        model = short_model(
            ((data.get("model") or {}).get("display_name"))
            or ((data.get("model") or {}).get("id"))
        )
        effort = ((data.get("effort") or {}).get("level") or "").lower() or None
        window = data.get("context_window") or {}
        ctx = used_from_window(window if isinstance(window, dict) else {})
        workspace = data.get("workspace") or {}
        branch = git_branch(workspace.get("git_worktree") or workspace.get("current_dir"))
        os.makedirs(CACHE_DIR, exist_ok=True)
        cache_path = os.path.join(CACHE_DIR, f"{pane_id.replace(':', '_')}.json")
        cache = {
            "ts": time.time(),
            "kind": "claude",
            "model": model,
            "effort": effort,
            "ctx": ctx,
            "ctx_v": 2,
            "branch": branch,
        }
        previous = {}
        try:
            previous = json.load(open(cache_path, encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}
        try:
            with open(cache_path, "w", encoding="utf-8") as handle:
                json.dump(cache, handle)
        except OSError:
            pass
        changed = {k: cache.get(k) for k in ("model", "effort", "ctx", "branch")} != {
            k: previous.get(k) for k in ("model", "effort", "ctx", "branch")
        }
        if changed:
            try:
                from report_worktree import tokens_from_info, report

                report(pane_id, tokens_from_info(cache))
            except Exception:
                args = [herdr, "pane", "report-metadata", pane_id, "--source", SOURCE]
                if model:
                    args.extend(["--token", f"model={model}"])
                subprocess.run(args, check=False, capture_output=True, text=True)

    rest = sys.argv[1:]
    if not rest:
        return 0
    completed = subprocess.run(rest, input=payload, text=True)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
