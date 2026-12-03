#!/bin/sh
# Point the agents' own instruction files at T3 Dayboard's rules (~/.t3-dayboard/rules.md), so every session reads
# them. Only a short block between t3-dayboard markers is written; nothing else in those files changes.
#
#   ./link-rules.sh show [claude] [codex]     the block each agent would get, and where (show it to the user first)
#   ./link-rules.sh add [claude] [codex]      write or refresh the block in those agents' files
#   ./link-rules.sh remove [claude] [codex]   take the block out again
#
# Without names it acts on every agent found on this Mac.
# Agents: Claude Code (~/.claude/CLAUDE.md, which loads the rules with an @ import) and Codex
# ($CODEX_HOME/AGENTS.md, default ~/.codex, which is told to read them). An agent counts as present when its folder
# exists. T3_DAYBOARD_CLAUDE_FILE and T3_DAYBOARD_CODEX_FILE are for tests.
set -eu
HOME_DIR="${T3_DAYBOARD_HOME:-$HOME/.t3-dayboard}"
ACTION="${1:-show}"
[ $# -gt 0 ] && shift
exec /usr/bin/python3 - "$ACTION" "$HOME_DIR" "$@" <<'PY'
import os, re, sys
from pathlib import Path

action, home_dir, wanted = sys.argv[1], Path(sys.argv[2]), set(sys.argv[3:])
home = Path.home()
rules = home_dir / "rules.md"
short = "~/" + str(rules.relative_to(home)) if rules.is_relative_to(home) else str(rules)
START, END = "<!-- t3-dayboard:start -->", "<!-- t3-dayboard:end -->"

agents = []
claude_dir = home / ".claude"
codex_dir = Path(os.environ.get("CODEX_HOME") or home / ".codex")
if os.environ.get("T3_DAYBOARD_CLAUDE_FILE") or claude_dir.is_dir():
    agents.append(("Claude Code", Path(os.environ.get("T3_DAYBOARD_CLAUDE_FILE") or claude_dir / "CLAUDE.md"),
                   f"T3 Dayboard (day plan and dashboard for T3 Code): follow these rules in every session.\n@{short}"))
if os.environ.get("T3_DAYBOARD_CODEX_FILE") or codex_dir.is_dir():
    agents.append(("Codex", Path(os.environ.get("T3_DAYBOARD_CODEX_FILE") or codex_dir / "AGENTS.md"),
                   f"T3 Dayboard (day plan and dashboard for T3 Code): at the start of every session, read {rules} "
                   "and follow it."))
if wanted:
    unknown = wanted - {"claude", "codex"}
    if unknown:
        sys.exit(f"link-rules.sh: unknown agent {', '.join(sorted(unknown))} (claude, codex).")
    agents = [a for a in agents if {"Claude Code": "claude", "Codex": "codex"}[a[0]] in wanted]
if not agents:
    if action == "remove":
        sys.exit(0)  # nothing to take out
    sys.exit("link-rules.sh: found neither Claude Code (~/.claude) nor Codex (~/.codex).")

pattern = re.compile(re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.S)
for name, path, body in agents:
    block = f"{START}\n{body}\n{END}\n"
    text = path.read_text() if path.exists() else ""
    if action == "show":
        print(f"{name}: {path}\n{block}")
        continue
    if text.count(START) != text.count(END):
        # A marker without its pair: replacing "from start to end" could take the user's own text with it.
        sys.exit(f"link-rules.sh: {path} has a t3-dayboard marker without its pair; fix that by hand, then run again.")
    if action == "add":
        if pattern.search(text):
            new = pattern.sub(lambda _: block, text, count=1)
        else:
            new = text + ("\n" if text and not text.endswith("\n") else "") + ("\n" if text else "") + block
    elif action == "remove":
        new = pattern.sub("", text).rstrip("\n") + "\n" if pattern.search(text) else text
        if not new.strip():
            new = ""
    else:
        sys.exit(f"link-rules.sh: unknown action {action!r} (show, add, remove).")
    if new != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new)
        print(f"{name}: {path} {'updated' if action == 'add' else 'cleaned'}")
    else:
        print(f"{name}: {path} unchanged")
PY
