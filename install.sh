#!/bin/sh
# Install or update T3 Dayboard from this repository. Safe to run again: it replaces the code, keeps the data
# (config.json, projects/, i18n/) and restarts the dashboard.
#
#   ./install.sh [--language <code>] [--user-name <name>] [--port <port>]
#
# T3_DAYBOARD_HOME (default ~/.t3-dayboard) and T3_DAYBOARD_LABEL (default local.t3-dayboard) are for
# tests. Prints the dashboard's address and the dictionary keys the language still lacks.
set -eu

REPO="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${T3_DAYBOARD_HOME:-$HOME/.t3-dayboard}"
LABEL="${T3_DAYBOARD_LABEL:-local.t3-dayboard}"
LANGUAGE=""; USER_NAME=""; PORT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --language) LANGUAGE="$2"; shift 2 ;;
    --user-name) USER_NAME="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

fail() { echo "install.sh: $*" >&2; exit 1; }
[ "$(uname)" = "Darwin" ] || fail "T3 Dayboard runs on macOS only (launchd, t3code:// links)."
PYTHON=/usr/bin/python3
[ -x "$PYTHON" ] || PYTHON="$(command -v python3 || true)"
[ -n "$PYTHON" ] || fail "python3 not found."
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail "python3 3.9 or newer is needed."
command -v git >/dev/null || fail "git not found."
[ -d "$HOME/.t3" ] || echo "install.sh: warning: ~/.t3 not found; T3 Dayboard is meant for T3 Code." >&2

# Code: replaced on every run. Data: never touched here.
mkdir -p "$HOME_DIR/projects" "$HOME_DIR/i18n"
rm -rf "$HOME_DIR/app.new"
mkdir "$HOME_DIR/app.new"
(cd "$REPO/app" && tar cf - --exclude __pycache__ .) | (cd "$HOME_DIR/app.new" && tar xf -)
rm -rf "$HOME_DIR/app"
mv "$HOME_DIR/app.new" "$HOME_DIR/app"
chmod +x "$HOME_DIR/app/ensure.sh"
cp "$REPO/rules.md" "$HOME_DIR/rules.md"

# Settings: created on the first run, then only the values passed here change.
"$PYTHON" - "$HOME_DIR/config.json" "$REPO" "$LANGUAGE" "$USER_NAME" "$PORT" <<'PY'
import json, sys
path, repo, language, user_name, port = sys.argv[1:]
try:
    config = json.load(open(path))
except (OSError, ValueError):
    config = {"language": "en", "port": 4777, "user_name": "", "planners": ["planner"]}
config["source"] = repo
if language:
    config["language"] = language
if user_name:
    config["user_name"] = user_name
if port:
    config["port"] = int(port)
with open(path, "w") as f:
    json.dump(config, f, ensure_ascii=False, indent=2)
    f.write("\n")
PY
PORT="$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["port"])' "$HOME_DIR/config.json")"
LANGUAGE="$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["language"])' "$HOME_DIR/config.json")"

# The dashboard server, kept running by launchd.
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents"
"$PYTHON" - "$REPO/launchd.plist.template" "$PLIST" "$LABEL" "$PYTHON" "$HOME_DIR" <<'PY'
import sys
from xml.sax.saxutils import escape
template, plist, label, python, home = sys.argv[1:]
text = open(template).read()
for mark, value in (("@LABEL@", label), ("@PYTHON@", python), ("@HOME_DIR@", home)):
    text = text.replace(mark, escape(value))
open(plist, "w").write(text)
PY
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
pkill -f "$HOME_DIR/app/server.py" 2>/dev/null || true  # one that ensure.sh started outside launchd
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  sleep 1
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1 && fail "port $PORT is taken by another program; run again with --port <another>."
fi
launchctl bootstrap "gui/$(id -u)" "$PLIST"
ok=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -sf -m 1 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then ok=1; break; fi
  sleep 0.5
done
[ -n "$ok" ] || fail "the dashboard did not start; see $HOME_DIR/server.log."

echo "Installed in $HOME_DIR"
echo "Dashboard: http://127.0.0.1:$PORT"
echo "Language: $LANGUAGE"
MISSING="$(T3_DAYBOARD_HOME="$HOME_DIR" "$PYTHON" "$HOME_DIR/app/plan.py" language missing "$LANGUAGE")"
if [ "$MISSING" = "{}" ]; then
  echo "Dictionary: complete"
else
  echo "Dictionary: keys to translate into $LANGUAGE, write them to $HOME_DIR/i18n/$LANGUAGE.json:"
  echo "$MISSING"
fi
