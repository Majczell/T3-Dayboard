#!/bin/sh
# Remove T3 Dayboard: stops the dashboard and deletes the code. The data (plans, settings, dictionaries) stays
# unless --purge is passed. The references to the rules are removed from the agents' instruction files too.
set -eu
HOME_DIR="${T3_DAYBOARD_HOME:-$HOME/.t3-dayboard}"
LABEL="${T3_DAYBOARD_LABEL:-local.t3-dayboard}"
"$(cd "$(dirname "$0")" && pwd)/link-rules.sh" remove
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
pkill -f "$HOME_DIR/app/server.py" 2>/dev/null || true  # one that ensure.sh started outside launchd
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
rm -rf "$HOME_DIR/app" "$HOME_DIR/rules.md"
if [ "${1:-}" = "--purge" ]; then
  rm -rf "$HOME_DIR"
  echo "Removed T3 Dayboard and its data."
else
  echo "Removed T3 Dayboard. The data stays in $HOME_DIR."
fi
