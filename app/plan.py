"""T3 Dayboard's day plan, for agents. Every read and change of the plan goes through this script.

The plan is the one of the project this session runs in (from its folder; worktrees count as their repository).
Each project has its own plan, so nothing here can reach another project's.

  plan.py project                              this session's project: name, language, sections, dashboard page
  plan.py project init --daily yes|no [--name N] [--slug S] [--tracker T] [--reports standup,update|none]
                       [--language L]          give the T3 project of this folder a plan (only when the user asks)
  plan.py day-thread [set THREAD_ID]           today's day thread of this project (empty when it has none today)

  plan.py show [--day D] [--history]           the plan with item numbers, keys and states
  plan.py add --section S --key K --text T     a new item (--day D for a later day; --parent REF for a step;
              [--who --waiting-for --after]     who and what it waits for, and what comes after; --info for a note)
  plan.py done REF [--result R]                tick it
  plan.py note REF TEXT                        an answer, decision or fact about the item, into its history
  plan.py edit REF [--text --section --day --key --who --waiting-for --after]
  plan.py drop REF --reason R | reopen REF
  plan.py history REF | count [--day D] | upcoming | threads
  plan.py day [--day D] [--focus F] [--sources S] [--built]
  plan.py carry --to D                         move every open item planned before D to D
  plan.py report draft|show standup|update [--day D]   the live draft from the plan, or the saved text
  plan.py report set standup|update [--day D] < text   save the text (from stdin) the dashboard shows

  plan.py theme                                the dashboard's colours: the theme in use and those available
  plan.py theme sync [T3_THEME]                T3's environment theme (the "current" of t3_theme_read), used when the
                                               app itself has no theme chosen; the app's choice is read on its own
  plan.py theme set ID | follow                the user's own choice, kept until `follow` hands it back to T3 Code

  plan.py language missing [LANG]              dictionary keys a language still lacks (as JSON, English texts)
  plan.py language path [LANG]                 where the user's dictionary for a language goes

REF is an item number (#12) or a key (ABC-123: its open item). D is YYYY-MM-DD, 'today' or 'next' (the next
working day). Sections are the project's (`plan.py project` lists them). Add --by "<thread title>" to any change so
its history says who made it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n  # noqa: E402
import plandb as db  # noqa: E402
import themes  # noqa: E402

MARK = {"todo": "[ ]", "done": "[x]", "dropped": "[-]"}
FIELD_LABELS = (("text", "text"), ("who", "who"), ("waiting_for", "waiting for"), ("after", "after"))


def event_text(ev: Dict[str, Any]) -> str:
    """An event as agents read it: notes as written, the code's own events in English."""
    code, text = ev["code"], ev["text"] or ""
    if not code:
        return text
    if code in ("edited", "carried"):
        try:
            data = json.loads(text)
        except ValueError:
            return f"{code}: {text}"
        if code == "carried":
            return f"carried from {data.get('from')} to {data.get('to')}"
        return "edited: " + "; ".join(f"{k}: {v if v is not None else '(empty)'}" for k, v in data.items())
    return code + (f": {text}" if text else "")


def fmt_item(item: Dict[str, Any], depth: int, history: bool, out: List[str]) -> None:
    pad = "  " * depth
    if item["kind"] == "info":
        out.append(f"{pad}- (info #{item['id']}) {item['text']}")
    else:
        key = f"{item['key']} " if item["key"] else ""
        line = f"{pad}- {MARK[item['status']]} #{item['id']} {key}{item['text']}"
        if item["result"]:
            line += f" -> {item['result']}"
        out.append(line)
    for label, field in (("who", "who"), ("waiting for", "waiting_for"), ("after", "after")):
        if item.get(field):
            out.append(f"{pad}    {label}: {item[field]}")
    events = item["events"] if history else [e for e in item["events"] if not db.quiet_event(e["code"])][-2:]
    for ev in events:
        by = f" ({ev['by']})" if ev["by"] else ""
        out.append(f"{pad}    {ev['at'][5:16].replace('T', ' ')}{by}: {event_text(ev)}")
    for child in item["children"]:
        fmt_item(child, depth + 1, history, out)


def cmd_show(conn: Any, args: argparse.Namespace) -> None:
    day = db.parse_day(args.day)
    plan = db.day_plan(conn, day, events_per_item=1000 if args.history else 6)
    if plan is None:
        print(f"No plan for {day}.")
        return
    built = f" (built {plan['built_at'].replace('T', ' ')[:16]})" if plan["built"] else " (only items planned ahead, not built)"
    out = [f"Plan {day}: {plan['done']}/{plan['total']}{built}"]
    if plan["focus"]:
        out.append(f"Focus: {plan['focus']}")
    for sec in plan["sections"]:
        if not sec["items"]:
            continue
        counter = f" {sec['done']}/{sec['total']}" if sec["counted"] else ""
        out.append(f"\n## {sec['id']}: {sec['title']}{counter}")
        for item in sec["items"]:
            if item["status"] == "dropped" and not args.history:
                continue
            fmt_item(item, 0, args.history, out)
    later = db.upcoming(conn, day)
    if later:
        out.append("\n## Later days")
        out.extend(f"- #{i['id']} {i['day']} {i['key'] or ''} {i['text']}" for i in later)
    print("\n".join(out))


def cmd_add(conn: Any, args: argparse.Namespace) -> None:
    with db.Tx(conn):
        parent = db.resolve(conn, args.parent) if args.parent else None
        item_id = db.add_item(
            conn,
            text=args.text,
            section=args.section,
            key=args.key,
            day=db.parse_day(args.day) if args.day else None,
            parent=parent,
            kind="info" if args.info else "task",
            who=args.who,
            waiting_for=args.waiting_for,
            after=args.after,
            by=args.by,
        )
    print(f"#{item_id}")


def cmd_done(conn: Any, args: argparse.Namespace) -> None:
    with db.Tx(conn):
        item = db.resolve(conn, args.ref)
        if item["kind"] != "task":
            raise db.PlanError(f"#{item['id']} is a note, not a task.")
        if item["status"] == "done":  # a second tick must not move the day it was done on
            print(f"#{item['id']} was done already")
            return
        db.touch(conn, item["id"], status="done", result=args.result or item["result"], done_at=db.now())
        db.log(conn, item["id"], args.result or "", args.by, code="done")
    print(f"#{item['id']} done")


def cmd_reopen(conn: Any, args: argparse.Namespace) -> None:
    with db.Tx(conn):
        item = db.resolve(conn, args.ref)
        if item["parent_id"] is None and item["key"]:
            clash = db.open_with_key(conn, item["key"], exclude=item["id"])
            if clash is not None:
                raise db.PlanError(f"The key {item['key']} already has an open item, #{clash['id']}.")
        db.touch(conn, item["id"], status="todo", done_at=None)
        db.log(conn, item["id"], args.reason or "", args.by, code="reopened")
    print(f"#{item['id']} reopened")


def cmd_drop(conn: Any, args: argparse.Namespace) -> None:
    with db.Tx(conn):
        item = db.resolve(conn, args.ref)
        db.touch(conn, item["id"], status="dropped")
        db.log(conn, item["id"], args.reason, args.by, code="dropped")
    print(f"#{item['id']} dropped")


def cmd_note(conn: Any, args: argparse.Namespace) -> None:
    with db.Tx(conn):
        item = db.resolve(conn, args.ref)
        db.touch(conn, item["id"])
        db.log(conn, item["id"], args.text.strip(), args.by)
    print(f"#{item['id']} noted")


def subtree(conn: Any, item_id: int) -> List[int]:
    ids, frontier = [item_id], [item_id]
    while frontier:
        marks = ",".join("?" * len(frontier))
        frontier = [r[0] for r in conn.execute(f"SELECT id FROM items WHERE parent_id IN ({marks})", frontier)]
        ids += frontier
    return ids


def move(conn: Any, item: Any, day: str, section: str) -> None:
    """Steps follow their item."""
    position = db.next_position(conn, day, section, None) if item["parent_id"] is None else item["position"]
    db.touch(conn, item["id"], day=day, section=section, position=position)
    for child in subtree(conn, item["id"])[1:]:
        db.touch(conn, child, day=day, section=section)


def cmd_edit(conn: Any, args: argparse.Namespace) -> None:
    with db.Tx(conn):
        item = db.resolve(conn, args.ref)
        changes: Dict[str, Any] = {}
        said: Dict[str, Any] = {}
        for field, _ in FIELD_LABELS:
            value = getattr(args, field)
            if value is not None and value != item[field]:
                if field == "text" and not value.strip():
                    raise db.PlanError("Empty text.")
                changes[field] = value.strip() or None
                said[field] = changes[field]
        if args.key is not None and args.key != item["key"]:
            db.check_key(args.key)
            clash = db.open_with_key(conn, args.key, exclude=item["id"])
            if clash is not None and item["status"] == "todo":
                raise db.PlanError(f"The key {args.key} already has an open item, #{clash['id']}.")
            changes["key"] = said["key"] = args.key
        if changes:
            db.touch(conn, item["id"], **changes)
        day = db.parse_day(args.day) if args.day else item["day"]
        section = db.check_section(conn, args.section) if args.section else item["section"]
        if (day, section) != (item["day"], item["section"]):
            if item["parent_id"] is not None:
                raise db.PlanError("A step moves with its item: edit the parent.")
            move(conn, item, day, section)
            if day != item["day"]:
                said["day"] = day
            if section != item["section"]:
                said["section"] = section
        if not said:
            print("No change.")
            return
        db.log(conn, item["id"], json.dumps(said, ensure_ascii=False), args.by, code="edited")
    print(f"#{item['id']} changed")


def cmd_history(conn: Any, args: argparse.Namespace) -> None:
    item = db.resolve(conn, args.ref)
    print(f"#{item['id']} {item['key'] or ''} {item['text']} [{item['status']}, {item['day']}, {item['section']}]")
    for ev in conn.execute("SELECT * FROM events WHERE item_id = ? ORDER BY at, id", (item["id"],)):
        print(f"  {ev['at'].replace('T', ' ')}{' (' + ev['by'] + ')' if ev['by'] else ''}: {event_text(dict(ev))}")


def cmd_count(conn: Any, args: argparse.Namespace) -> None:
    plan = db.day_plan(conn, db.parse_day(args.day))
    print(f"{plan['done']}/{plan['total']}" if plan else "0/0")


def cmd_upcoming(conn: Any, args: argparse.Namespace) -> None:
    for i in db.upcoming(conn, db.today()):
        print(f"#{i['id']} {i['day']} [{i['section']}] {i['key'] or ''} {i['text']}")


def cmd_threads(conn: Any, args: argparse.Namespace) -> None:
    for t in db.visible_threads(conn, db.today()):
        snooze = f" snoozed until {t['snoozed_until']}" if t["snoozed_until"] else ""
        print(
            f"{t['updated_at'][5:16].replace('T', ' ')} {t['group']:8} {t['title'] or t['id']}"
            f"{' [' + t['item_key'] + ']' if t['item_key'] else ''}{snooze}\n"
            f"    {t['link']}\n    step: {t['step'] or '-'} | next: {t['next'] or '-'} | waiting on: {t['waiting_on'] or '-'}"
        )


def cmd_report(conn: Any, args: argparse.Namespace) -> None:
    day = db.parse_day(args.day)
    if args.kind not in conn.project.reports:
        raise db.PlanError(f"This project keeps no {args.kind} (`plan.py project` lists its reports).")
    if args.action == "draft":
        print(f"(facts only; write the {args.kind} in: {conn.project.report_language(args.kind)})\n"
              + db.draft_text(db.draft(conn, day, args.kind)))
        return
    if args.action == "show":
        report = db.latest_report(conn, day, args.kind)
        if report is None:
            print(f"No {args.kind} text for {day}.")
            return
        print(f"{args.kind} {day}, written {report['created_at'][11:16]} ({report['by'] or '-'}),"
              f" plan changes since: {report['changes_since']}\n\n{report['text']}")
        return
    text = sys.stdin.read()
    with db.Tx(conn):
        db.save_report(conn, day, args.kind, text, args.by)
    print(f"{args.kind} {day} saved")


def cmd_day(conn: Any, args: argparse.Namespace) -> None:
    day = db.parse_day(args.day)
    with db.Tx(conn):
        conn.execute("INSERT OR IGNORE INTO days(day) VALUES (?)", (day,))
        if args.focus is not None:
            conn.execute("UPDATE days SET focus = ? WHERE day = ?", (args.focus.strip(), day))
        if args.sources is not None:
            conn.execute("UPDATE days SET sources = ? WHERE day = ?", (args.sources.strip(), day))
        if args.built:
            conn.execute("UPDATE days SET built_at = ? WHERE day = ?", (db.now(), day))
    print(f"{day} saved")


def cmd_carry(conn: Any, args: argparse.Namespace) -> None:
    day = db.parse_day(args.to)
    with db.Tx(conn):
        rows = conn.execute(
            "SELECT * FROM items WHERE day < ? AND parent_id IS NULL AND status = 'todo' AND kind = 'task'"
            " ORDER BY day, position",
            (day,),
        ).fetchall()
        for item in rows:
            move(conn, item, day, item["section"])
            db.log(conn, item["id"], json.dumps({"from": item["day"], "to": day}), args.by, code="carried")
    print(f"Carried to {day}: {len(rows)}")


def cmd_project(project: Any, args: argparse.Namespace) -> None:
    c = project.config
    reports = ", ".join(f"{k} ({project.report_language(k)})" for k in project.reports) or "none"
    print(f"{project.name} ({project.slug}), {project.root}")
    print(f"  language: {project.language} (write plan texts, notes, rows and reports in it)")
    print(f"  daily: {'yes' if c.get('daily') else 'no'}; tracker: {c.get('tracker') or 'none'}; reports: {reports}")
    print("  sections: " + ", ".join(f"{s[0]} ({s[1]}{', counted' if s[0] in project.counted else ''})"
                                     for s in project.sections) + f"; waiting on others: {project.waiting}")
    print(f"  dashboard: {project.url}")
    print(f"  today's day thread: {db.day_thread(project) or 'none'}")
    print(f"  data: {project.dir}")


def cmd_init(args: argparse.Namespace) -> None:
    reports = [] if args.reports in (None, "none", "") else [r.strip() for r in args.reports.split(",")]
    project = db.init_project(os.getcwd(), name=args.name, slug=args.slug, daily=args.daily == "yes",
                              tracker=args.tracker, reports=reports, language=args.language)
    print(f"Plan created: {project.name} ({project.slug}), language {project.language}. Dashboard: {project.url}")


def cmd_theme(args: argparse.Namespace) -> None:
    current = db.settings()
    if args.action == "sync":
        if not current["theme_follows_t3"]:
            print(f"Theme: {current['theme']} (the user's choice; not following T3 Code)")
            return
        db.save_settings(theme=args.theme_id or themes.DEFAULT_THEME)
    elif args.action == "set":
        if args.theme_id not in themes.available():
            raise db.PlanError(f"Unknown theme {args.theme_id!r}: {', '.join(themes.available())}.")
        db.save_settings(theme=args.theme_id, theme_follows_t3=False)
    elif args.action == "follow":
        db.save_settings(theme_follows_t3=True)
    current = db.settings()
    shown = themes.active(current)
    print(f"Appearance: {shown['appearance']}" + (" (follows the browser)" if shown["appearance"] == "system" else ""))
    if shown["source"] == "app":
        print(f"Theme: {shown['id']}, the one chosen in the T3 Code app")
    else:
        note = "" if shown["id"] == current["theme"] else f" (not found, showing {shown['id']})"
        print(f"Theme: {current['theme']}{note}; {'follows T3 Code' if current['theme_follows_t3'] else 'set by the user'}")
    if not args.action:
        print("Available: " + ", ".join(themes.available()))


def cmd_language(args: argparse.Namespace) -> None:
    lang = args.lang or db.settings()["language"]
    if args.action == "path":
        print(i18n.user_dir() / f"{lang}.json")
        return
    english = i18n.load("en")
    print(json.dumps({k: english[k] for k in i18n.missing(lang)}, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="plan.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def with_by(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("--by", help="the thread making the change, for the history")
        return p

    p = sub.add_parser("show"); p.add_argument("--day"); p.add_argument("--history", action="store_true")
    p = with_by(sub.add_parser("add"))
    p.add_argument("--text", required=True); p.add_argument("--section"); p.add_argument("--key"); p.add_argument("--day")
    p.add_argument("--parent"); p.add_argument("--info", action="store_true")
    p.add_argument("--who"); p.add_argument("--waiting-for"); p.add_argument("--after")
    p = with_by(sub.add_parser("done")); p.add_argument("ref"); p.add_argument("--result")
    p = with_by(sub.add_parser("reopen")); p.add_argument("ref"); p.add_argument("--reason")
    p = with_by(sub.add_parser("drop")); p.add_argument("ref"); p.add_argument("--reason", required=True)
    p = with_by(sub.add_parser("note")); p.add_argument("ref"); p.add_argument("text")
    p = with_by(sub.add_parser("edit")); p.add_argument("ref")
    for name in ("--text", "--section", "--day", "--key", "--who", "--waiting-for", "--after"):
        p.add_argument(name)
    p = sub.add_parser("history"); p.add_argument("ref")
    p = sub.add_parser("count"); p.add_argument("--day")
    sub.add_parser("upcoming")
    sub.add_parser("threads")
    p = with_by(sub.add_parser("day")); p.add_argument("--day"); p.add_argument("--focus"); p.add_argument("--sources")
    p.add_argument("--built", action="store_true")
    p = with_by(sub.add_parser("carry")); p.add_argument("--to", required=True)
    p = with_by(sub.add_parser("report"))
    p.add_argument("action", choices=["draft", "show", "set"]); p.add_argument("kind", choices=db.REPORT_KINDS)
    p.add_argument("--day")
    p = sub.add_parser("project"); p.add_argument("action", nargs="?", choices=["init"])
    p.add_argument("--name"); p.add_argument("--slug"); p.add_argument("--daily", choices=["yes", "no"])
    p.add_argument("--tracker"); p.add_argument("--reports"); p.add_argument("--language")
    p = with_by(sub.add_parser("day-thread")); p.add_argument("action", nargs="?", choices=["set"]); p.add_argument("thread_id", nargs="?")
    p = sub.add_parser("language"); p.add_argument("action", choices=["missing", "path"]); p.add_argument("lang", nargs="?")
    p = sub.add_parser("theme"); p.add_argument("action", nargs="?", choices=["sync", "set", "follow"])
    p.add_argument("theme_id", nargs="?")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "language":
            cmd_language(args)
            return 0
        if args.cmd == "theme":
            if args.action == "set" and not args.theme_id:
                raise db.PlanError("Pass the theme's id.")
            cmd_theme(args)
            return 0
        if args.cmd == "project" and args.action == "init":
            if not args.daily:
                raise db.PlanError("Pass --daily yes|no.")
            cmd_init(args)
            return 0
        project, reason = db.current_project()
        if project is None:
            print(f"plan.py: {reason} Change nothing in the plan.")
            return 3
        if args.cmd == "project":
            cmd_project(project, args)
        elif args.cmd == "day-thread":
            if args.action == "set":
                if not args.thread_id:
                    raise db.PlanError("Pass the thread's id.")
                db.set_day_thread(project, args.thread_id)
            print(db.day_thread(project) or "")
        else:
            globals()["cmd_" + args.cmd.replace("-", "_")](db.connect(project), args)
    except db.PlanError as error:
        print(f"plan.py: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
