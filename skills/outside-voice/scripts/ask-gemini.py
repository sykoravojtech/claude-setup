#!/usr/bin/env python3
"""One-shot Gemini consult. Prompt on stdin, answer on stdout.

    ask-gemini.py [--model MODEL] [--timeout SECS] < prompt.txt

Stdin-only by design: diffs and design docs are full of quotes, backticks and `$`, and
routing them through an argv string is how a consult ends up reviewing mangled input.

The key is GEMINI_API_KEY, from the environment or from the file in OUTSIDE_VOICE_ENV. It is never printed.
Exits non-zero with a readable message on any failure, so a dead voice is visibly dead
rather than silently empty.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.1-pro-preview"
ENV_FILE = os.path.expanduser(os.environ.get("OUTSIDE_VOICE_ENV", "~/.config/outside-voice.env"))


def api_key():
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key
    try:
        with open(ENV_FILE) as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("GEMINI_API_KEY="):
                    return line.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    sys.exit(f"GEMINI_API_KEY not set and not found in {ENV_FILE}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    prompt = sys.stdin.read()
    if not prompt.strip():
        sys.exit("empty prompt on stdin")

    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3},
    }).encode()

    req = urllib.request.Request(
        ENDPOINT.format(model=args.model),
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key()},
    )

    try:
        with urllib.request.urlopen(req, timeout=args.timeout) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:600]
        sys.exit(f"Gemini HTTP {e.code}: {detail}")
    except Exception as e:
        sys.exit(f"Gemini request failed: {e}")

    candidates = payload.get("candidates") or []
    if not candidates:
        sys.exit(f"Gemini returned no candidates: {json.dumps(payload)[:600]}")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        reason = candidates[0].get("finishReason", "unknown")
        sys.exit(f"Gemini returned empty text (finishReason={reason})")

    print(text)


if __name__ == "__main__":
    main()
