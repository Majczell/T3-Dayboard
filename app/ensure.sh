#!/bin/sh
# Make sure T3 Dayboard's dashboard answers. launchd keeps it running (local.t3-dayboard); this restarts it there,
# and starts it directly only if launchd cannot.
APP="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${T3_DAYBOARD_HOME:-$(dirname "$APP")}"
LABEL="${T3_DAYBOARD_LABEL:-local.t3-dayboard}"
PORT="$(/usr/bin/python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("port", 4777))' "$HOME_DIR/config.json" 2>/dev/null || echo 4777)"
URL="http://127.0.0.1:$PORT/health"
up() { curl -sf -m 1 "$URL" >/dev/null 2>&1; }
wait_up() { for _ in 1 2 3 4 5 6 7 8 9 10; do up && return 0; sleep 0.3; done; return 1; }

up && exit 0
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
if [ -f "$PLIST" ]; then
  launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null
  launchctl kickstart -k "gui/$(id -u)/$LABEL" 2>/dev/null
  wait_up && exit 0
fi
T3_DAYBOARD_HOME="$HOME_DIR" /usr/bin/python3 "$APP/server.py" --daemon >> "$HOME_DIR/server.log" 2>&1
wait_up && exit 0
echo "The dashboard did not start. End of $HOME_DIR/server.log:" >&2
tail -5 "$HOME_DIR/server.log" >&2
exit 1
