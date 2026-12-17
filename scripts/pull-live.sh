#!/bin/sh
# dev helper: copy the mod from a live herdr home into this repo (edit live, check, then pull).
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
src="${HERDR_APP_HOME:-$HOME/.config/herdr-app}/mods/sessions"
[ -f "$src/scanner.py" ] || { echo "no sessions mod at $src" >&2; exit 1; }
herdr-app check "$src" </dev/null
rsync -a --delete --exclude jsconfig.json --exclude gpui-kit.d.ts --exclude .DS_Store "$src/" "$here/mods/sessions/"
git -C "$here" status --short mods/sessions
