"""Write one T3 thread's row for T3 Dayboard's dashboard.

Usage: python3 row.py --link <t3-thread://v2/env/thread> --group working [--title ...] [--task ...] [--step ...]
                      [--next ...] [--waiting-on ...] [--item <plan key>] [--snoozed-until <ISO time or "">]
Groups: waiting (on the user), working, done, stuck (waiting on anyone or anything but the user: a person, CI, a run, a set time). Fields left out keep
their last value; an empty string clears one. --item ties the thread to a plan item by its key.
The row goes to the plan of the project this session runs in; in a folder without a plan nothing is written.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plandb as db  # noqa: E402

LINK = re.compile(r"^t3-thread://v2/[A-Za-z0-9_%:-]+/([A-Za-z0-9_%:-]+)$")
FIELDS = ("title", "task", "step", "next", "waiting_on", "item_key", "snoozed_until")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--link", required=True)
    parser.add_argument("--group", required=True, choices=db.THREAD_GROUPS)
    for field in ("title", "task", "step", "next", "waiting_on", "snoozed_until"):
        parser.add_argument("--" + field.replace("_", "-"))
    parser.add_argument("--item", dest="item_key")
    args = parser.parse_args()

    match = LINK.match(args.link)
    if not match:
        print("row.py: --link must be the thread's t3-thread://v2/<env>/<thread> link", file=sys.stderr)
        return 2
    if args.item_key:
        try:
            db.check_key(args.item_key)
        except db.PlanError as error:
            print(f"row.py: {error}", file=sys.stderr)
            return 2

    project, reason = db.current_project()
    if project is None:
        print(f"row.py: {reason} Nothing written.")
        return 0
    conn = db.connect(project)
    with db.Tx(conn):
        conn.execute(
            "INSERT INTO threads(id, link, grp, updated_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET link = excluded.link, grp = excluded.grp, updated_at = excluded.updated_at",
            (match.group(1), args.link, args.group, db.now()),
        )
        for field in FIELDS:
            value = getattr(args, field)
            if value is not None:
                conn.execute(f"UPDATE threads SET {field} = ? WHERE id = ?", (value.strip() or None, match.group(1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
