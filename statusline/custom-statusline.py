#!/usr/bin/env python3
# Claude Code Custom Statusline (Python port of custom-statusline.js)
# Changed from hooks/gsd-statusline.js of get-shit-done (MIT, Copyright (c) 2025 Lex Christopherson),
# https://github.com/gsd-build/get-shit-done. See LICENSE-get-shit-done next to this file.
# Shows: model | current task | directory | context usage bar | 5h% | 7d%

import sys, os, json, time, glob

def fmt_pct(val):
    if val is None:
        return '?%'
    return f'{round(val)}%'

def fmt_countdown(resets_at):
    if resets_at is None:
        return ''
    diff_ms = resets_at * 1000 - time.time() * 1000
    if diff_ms <= 0:
        return ''
    total_min = -(-int(diff_ms) // 60000)  # ceil
    h = total_min // 60
    m = total_min % 60
    return f' {h}h{m:02d}m' if h > 0 else f' {m}m'

def usage_color(pct):
    if pct is None:
        return '\x1b[2m'   # dim
    if pct < 50:
        return '\x1b[32m'  # green
    if pct < 75:
        return '\x1b[33m'  # yellow
    return '\x1b[31m'      # red

def main():
    try:
        input_data = sys.stdin.read()
    except Exception:
        return
    try:
        data = json.loads(input_data)
    except Exception:
        return

    model = (data.get('model') or {}).get('display_name') or 'Claude'
    model = model.replace(' Context)', ')')
    workspace = data.get('workspace') or {}
    dir_ = workspace.get('current_dir')
    window = data.get('context_window') or {}
    tokens, size = window.get('total_input_tokens'), window.get('context_window_size')

    # Used share of the full context of the model. used_percentage counts against the auto-compact window.
    ctx = ''
    if tokens is not None and size:
        used = max(0, min(100, round(tokens / size * 100)))
        full = f'{size // 1_000_000}M' if size >= 1_000_000 else f'{size // 1000}k'
        label = f'{used}% ({tokens // 1000}k/{full})'
        filled = used // 10
        bar = '█' * filled + '░' * (10 - filled)
        if used < 50:
            ctx = f' \x1b[32m{bar} {label}\x1b[0m'
        elif used < 65:
            ctx = f' \x1b[33m{bar} {label}\x1b[0m'
        elif used < 80:
            ctx = f' \x1b[38;5;208m{bar} {label}\x1b[0m'
        else:
            ctx = f' \x1b[5;31m\U0001F480 {bar} {label}\x1b[0m'

    # Current task from todos
    task = ''
    session = data.get('session_id') or ''
    claude_dir = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.claude')
    todos_dir = os.path.join(claude_dir, 'todos')
    if session and os.path.isdir(todos_dir):
        try:
            candidates = [
                f for f in os.listdir(todos_dir)
                if f.startswith(session) and '-agent-' in f and f.endswith('.json')
            ]
            candidates.sort(key=lambda f: os.stat(os.path.join(todos_dir, f)).st_mtime, reverse=True)
            if candidates:
                with open(os.path.join(todos_dir, candidates[0]), 'r', encoding='utf-8') as fh:
                    todos = json.load(fh)
                in_progress = next((t for t in todos if t.get('status') == 'in_progress'), None)
                if in_progress:
                    task = in_progress.get('activeForm') or ''
        except Exception:
            pass

    # Rate limits — read directly from stdin data (Pro/Max only, after first API response)
    rl = data.get('rate_limits') or {}
    five = rl.get('five_hour') or {}
    seven = rl.get('seven_day') or {}
    fh_pct = five.get('used_percentage')
    fh_reset = five.get('resets_at')
    wd = seven.get('used_percentage')
    countdown = fmt_countdown(fh_reset)
    usage_part = (
        f'{usage_color(fh_pct)}{fmt_pct(fh_pct)}\x1b[0m\x1b[2m/5h{countdown}\x1b[0m  '
        f'{usage_color(wd)}{fmt_pct(wd)}\x1b[0m\x1b[2m/7d\x1b[0m'
    )

    # Effort level (from stdin 'effort.level'; absent when the model doesn't
    # support effort). Color-graded by intensity, matching the context bar ramp.
    EFFORT_COLOR = {
        'low':    '\x1b[2m',         # dim gray
        'medium': '\x1b[38;5;39m',   # blue
        'high':   '\x1b[32m',        # green
        'xhigh':  '\x1b[38;5;208m',  # orange
        'max':    '\x1b[31m',        # red
    }
    effort = ''
    level = (data.get('effort') or {}).get('level')
    if level:
        color = EFFORT_COLOR.get(level) or '\x1b[2m'
        effort = f' {color}{level}\x1b[0m'

    # Worktree indicator is intentionally not shown; keep the folder name only.
    meta = ''
    if dir_:
        meta = os.path.basename(dir_)
    meta_block = f'\x1b[2m{meta}\x1b[0m{ctx}'.strip()

    segments = [f'\x1b[2m{model}\x1b[0m{effort}']
    if task:
        segments.append(f'\x1b[1m{task}\x1b[0m')
    if meta_block:
        segments.append(meta_block)
    segments.append(usage_part)
    sys.stdout.write(' │ '.join(segments))

if __name__ == '__main__':
    main()
