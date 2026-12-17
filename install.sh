#!/bin/sh
# herdr-session-viewer: installs the "sessions" mod into Herdr.
#
#   curl -fsSL https://raw.githubusercontent.com/yigitkonur/herdr-session-viewer/main/install.sh | sh
#   curl -fsSL …/install.sh | sh -s -- --key ctrl-shift-o   # flags through a pipe
#   ./install.sh                      # from a clone
#   ./install.sh --uninstall          # take it out again (add --purge to drop the search index)
#
# Flags:
#   --key <combo>   bind this shortcut instead of the default (cmd-o on macOS)
#   --no-key        don't touch keys.json
#   --force         replace a different mod that already uses the name "sessions" (it is backed up)
#   --uninstall     remove the mod and the shortcut this installer added
#   --purge         with --uninstall: also delete the search index (~/.cache/herdr-sessions)
#
# Env:
#   HERDR_APP_HOME  Herdr's home (default ~/.config/herdr-app)
#   HSV_REF         branch or tag to download when not run from a clone (default main)
set -eu

REPO="yigitkonur/herdr-session-viewer"
REF="${HSV_REF:-main}"
APP_HOME="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
NAME="sessions"
DEST="$APP_HOME/mods/$NAME"
BACKUPS="${XDG_DATA_HOME:-$HOME/.local/share}/herdr-session-viewer/backups"
ACTION="mod.open:$NAME"
MARKER='Sessions for the Herdr "sessions" mod'

usage() {
  cat <<'USAGE'
herdr-session-viewer: installs the "sessions" mod into Herdr.

  curl -fsSL https://raw.githubusercontent.com/yigitkonur/herdr-session-viewer/main/install.sh | sh
  curl -fsSL …/install.sh | sh -s -- --key ctrl-shift-o   # flags through a pipe
  ./install.sh                      # from a clone
  ./install.sh --uninstall          # take it out again (add --purge to drop the search index)

Flags:
  --key <combo>   bind this shortcut instead of the default (cmd-o on macOS)
  --no-key        don't touch keys.json
  --force         replace a different mod that already uses the name "sessions" (it is backed up)
  --uninstall     remove the mod and the shortcut this installer added
  --purge         with --uninstall: also delete the search index (~/.cache/herdr-sessions)

Env:
  HERDR_APP_HOME  Herdr's home (default ~/.config/herdr-app)
  HSV_REF         branch or tag to download when not run from a clone (default main)
USAGE
}

KEY=""
NO_KEY=0
FORCE=0
UNINSTALL=0
PURGE=0
BOUND=""

if [ -t 1 ]; then B="$(printf '\033[1m')"; D="$(printf '\033[2m')"; G="$(printf '\033[32m')"; Y="$(printf '\033[33m')"; R="$(printf '\033[31m')"; N="$(printf '\033[0m')"; else B=""; D=""; G=""; Y=""; R=""; N=""; fi
say()  { printf '%s\n' "$*"; }
ok()   { printf '%s✓%s %s\n' "$G" "$N" "$*"; }
warn() { printf '%s!%s %s\n' "$Y" "$N" "$*"; }
die()  { printf '%s✗%s %s\n' "$R" "$N" "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --key) [ $# -ge 2 ] || die "--key needs a value, like --key cmd-o"; KEY="$2"; shift 2 ;;
    --key=*) KEY="${1#--key=}"; shift ;;
    --no-key|--no-keys) NO_KEY=1; shift ;;
    --force) FORCE=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --purge) PURGE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown flag: $1 (try --help)" ;;
  esac
done

[ -n "$KEY" ] || { [ "$(uname -s)" = "Darwin" ] && KEY="cmd-o"; } || true

ours() { [ -f "$1/scanner.py" ] && grep -qF "$MARKER" "$1/scanner.py" 2>/dev/null; }

backup() {
  stamp="$(date +%Y%m%d-%H%M%S)-$$"
  mkdir -p "$BACKUPS"
  cp -R "$1" "$BACKUPS/$NAME-$stamp"
  say "  ${D}backup: $BACKUPS/$NAME-$stamp${N}"
}

# keys.json edits go through python3 (it is required anyway): add | remove
keys() {
  python3 - "$APP_HOME/keys.json" "$1" "$2" "$ACTION" <<'PY'
import json, sys
path, op, key, action = sys.argv[1:5]
try:
    with open(path) as f:
        data = json.load(f)
except FileNotFoundError:
    print("nofile"); sys.exit(0)
except ValueError:
    print("unreadable"); sys.exit(0)
if not isinstance(data, dict) or not isinstance(data.get("global", {}), dict):
    print("unreadable"); sys.exit(0)
g = data.setdefault("global", {})
if op == "add":
    have = g.get(key)
    if have == action:
        print("same"); sys.exit(0)
    if have is not None:
        print("taken:" + (have if isinstance(have, str) else json.dumps(have))); sys.exit(0)
    g[key] = action
else:
    gone = [k for k, v in g.items() if v == action]
    if not gone:
        print("none"); sys.exit(0)
    for k in gone:
        del g[k]
with open(path + ".tmp", "w") as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
    f.write("\n")
import os
os.replace(path + ".tmp", path)
print("done")
PY
}

# ---------------------------------------------------------------------------------------------
if [ "$UNINSTALL" = 1 ]; then
  say "${B}herdr-session-viewer${N} · uninstall from $APP_HOME"
  if [ -d "$DEST" ]; then
    ours "$DEST" || die "$DEST isn't this mod; leaving it alone"
    backup "$DEST"
    rm -rf "$DEST"
    ok "removed mods/$NAME"
  else
    warn "mods/$NAME isn't installed"
  fi
  if command -v python3 >/dev/null 2>&1 && [ -f "$APP_HOME/keys.json" ]; then
    case "$(keys remove "" || true)" in
      done) ok "removed the shortcut from keys.json" ;;
    esac
  fi
  if [ "$PURGE" = 1 ]; then rm -rf "$HOME/.cache/herdr-sessions"; ok "deleted this machine's search index (remote machines keep theirs in ~/.cache/herdr-sessions)"; fi
  say "done. bye 👋"
  exit 0
fi

say "${B}herdr-session-viewer${N} · installing into $APP_HOME"

# 1. python3 3.9+ with sqlite fts5: the scanner needs it on every machine you browse
command -v python3 >/dev/null 2>&1 || die "python3 not found. install python 3.9+ and run this again"
python3 - <<'PY' || die "python3 needs to be 3.9+ with sqlite fts5 (python.org and homebrew builds have it)"
import sqlite3, sys
assert sys.version_info >= (3, 9)
sqlite3.connect(":memory:").execute("create virtual table t using fts5(x)")
PY
ok "python3 $(python3 -c 'import platform; print(platform.python_version())') with sqlite fts5"

# 2. Herdr's home
[ -d "$APP_HOME" ] || die "no Herdr home at $APP_HOME. install Herdr (herdr.dev) and open it once, or set HERDR_APP_HOME"
mkdir -p "$APP_HOME/mods"

# 3. where the files come from: this clone, or a fresh download
SRC=""
TMP=""
cleanup() { if [ -n "$TMP" ]; then rm -rf "$TMP"; fi; }
trap cleanup EXIT
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM
# a clone only when this script is a real file (piped through sh, $0 is just "sh")
here=""
if [ -f "$0" ] && [ "$(basename "$0")" = "install.sh" ]; then
  here="$(cd "$(dirname "$0")" 2>/dev/null && pwd -P || true)"
fi
if [ -n "$here" ] && [ -f "$here/mods/$NAME/scanner.py" ] && ours "$here/mods/$NAME"; then
  SRC="$here/mods/$NAME"
  say "  ${D}source: $here${N}"
else
  TMP="$(mktemp -d)"
  if command -v curl >/dev/null 2>&1 && curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$REF" -o "$TMP/src.tgz" 2>/dev/null; then
    tar -xzf "$TMP/src.tgz" -C "$TMP"
  elif command -v git >/dev/null 2>&1 && GIT_TERMINAL_PROMPT=0 git clone -q --depth 1 --branch "$REF" "https://github.com/$REPO.git" "$TMP/repo" 2>/dev/null; then
    :
  else
    die "couldn't download $REPO@$REF. clone it yourself and run ./install.sh from the clone"
  fi
  SRC="$(find "$TMP" -type d -path "*/mods/$NAME" | head -n 1)"
  [ -n "$SRC" ] && ours "$SRC" || die "the download doesn't look like herdr-session-viewer"
  say "  ${D}source: github.com/$REPO@$REF${N}"
fi

if [ -d "$DEST" ] && [ "$(cd "$SRC" && pwd -P)" = "$(cd "$DEST" && pwd -P)" ]; then
  die "the source is the installed copy itself ($DEST); run install.sh from a clone or through curl"
fi

# 4. never clobber someone else's "sessions" mod
if [ -d "$DEST" ]; then
  if ours "$DEST"; then
    backup "$DEST"
    say "  ${D}updating the copy that's already there${N}"
  elif [ "$FORCE" = 1 ]; then
    backup "$DEST"
    warn "replacing a different mod named \"$NAME\" (--force)"
  else
    die "mods/$NAME already exists and isn't this mod. move it, or run again with --force (it gets backed up)"
  fi
fi

# 5. copy: stage next to the target, then swap, so Herdr's hot reload never sees half a mod
STAGE="$APP_HOME/mods/.$NAME.installing"
rm -rf "$STAGE"
cp -R "$SRC" "$STAGE"
rm -rf "$DEST"
mv "$STAGE" "$DEST"
ok "copied mods/$NAME"

# 6. the shortcut
if [ "$NO_KEY" = 1 ]; then
  say "  ${D}skipped keys.json (--no-key)${N}"
elif [ -z "$KEY" ]; then
  say "  ${D}no default shortcut off macOS: pass --key <combo> to bind one, or use the command palette${N}"
else
  r="$(keys add "$KEY")" || r=unreadable
  case "$r" in
    done) ok "bound $KEY to sessions in keys.json"; BOUND="$KEY"
          say "  ${D}heads up: an edited keys.json no longer picks up new default shortcuts on Herdr upgrades${N}" ;;
    same) ok "$KEY already opens sessions"; BOUND="$KEY" ;;
    taken:*) warn "$KEY is already bound to ${r#taken:}; left it alone. pick another: --key <combo>" ;;
    nofile) warn "no keys.json yet (Herdr is on its defaults). add \"$KEY\": \"$ACTION\" under \"global\" yourself; a new file would replace every default" ;;
    unreadable) warn "couldn't parse keys.json; add \"$KEY\": \"$ACTION\" under \"global\" by hand" ;;
  esac
fi

# 7. let Herdr load it once and complain if anything is off
if command -v herdr-app >/dev/null 2>&1; then
  if out="$(HERDR_APP_HOME="$APP_HOME" herdr-app check "$DEST" </dev/null 2>&1)"; then
    ok "herdr-app check passed"
  else
    warn "herdr-app check didn't pass:"
    printf '%s\n' "$out" | sed 's/^/    /'
  fi
else
  say "  ${D}herdr-app isn't on PATH, skipped the load check${N}"
fi

say ""
say "${B}you're set.${N} Herdr hot-reloads mods, no restart needed."
if [ -n "$BOUND" ]; then say "  open it: $BOUND, or the palette → \"Sessions in this space\""; else say "  open it: command palette → \"Sessions in this space\""; fi
say "  first open on a big history takes a few seconds to index, then it's instant."
