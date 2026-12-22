#!/usr/bin/env bash
# Screenshot a local page at several widths to check for cut-off text.
# Usage: shots.sh <page.html> <out-dir> [widths...]   (default 1280 1000 880 600)
# Headless Chrome cannot go below about 500 px, so a phone width is not testable here.
set -euo pipefail
page=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); out=$2; shift 2
C="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
mkdir -p "$out"
for w in "${@:-1280 1000 880 600}"; do for x in $w; do
  "$C" --headless=new --disable-gpu --hide-scrollbars --window-size="$x",2400 --screenshot="$out/shot-$x.png" "file://$page" >/dev/null 2>&1
  echo "$out/shot-$x.png"
done; done
