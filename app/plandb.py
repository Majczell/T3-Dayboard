"""T3 Dayboard's store, shared by plan.py, row.py and the dashboard server.

Every project has its own folder under projects/ (project.json, plan.db, day-thread.json) and nothing is shared
between them. A session's project comes from the folder it runs in, never from an argument, so a session can only
read and change its own project's plan.

An item lives once and moves between days (carry), so its history stays with it. Every change writes an event with
the clock's time; nothing here takes a time from the caller.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import i18n

HERE = Path(__file__).resolve().parent
# The installation's folder: app/ (this code), config.json, projects/, i18n/. The environment variable is for tests.
HOME = Path(os.environ.get("T3_DAYBOARD_HOME") or HERE.parent)
PROJECTS_DIR = HOME / "projects"
T3_STATE_DB = Path(os.environ.get("T3_DAYBOARD_T3_DB", str(Path.home() / ".t3/userdata/statev2.sqlite")))

# A new project's sections; their titles come from the dictionary. The first three are the day's own work and make
# the counter, and the first two are what can be started without a thread.
DEFAULT_SECTIONS = ["first", "main", "wrap_up", "waiting", "later"]
DEFAULT_COUNTED = ["first", "main", "wrap_up"]
DEFAULT_STARTABLE = ["first", "main"]
# Events the code writes itself; anything else is a note a session wrote. The first two are bookkeeping, left out
# of the everyday views and kept in the history.
QUIET_CODES = ("added", "carried")
EVENT_CODES = QUIET_CODES + ("done", "reopened", "dropped", "edited")


def read_json(path: Path) -> Dict[str, Any]:
    """A settings file's object; empty when the file is missing or is not a JSON object."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: Dict[str, Any]) -> None:
    """Replace the file in one step, so a reader never sees half of it."""
    draft = path.with_name(path.name + ".new")
    draft.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.replace(draft, path)


def settings() -> Dict[str, Any]:
    """The installation's settings (config.json): language, port, the user's name, the planners' names."""
    data = read_json(HOME / "config.json")
    try:
        port = int(data.get("port") or 4777)
    except (TypeError, ValueError):
        port = 4777
    return {
        "language": data.get("language") or "en",
        "port": port,
        "user_name": data.get("user_name") or "",
        # Sessions that only build the plan; their notes are planning, not progress of the work.
        "planners": data.get("planners") or ["planner"],
        # The dashboard's colours: a theme id (themes.py), and whether it follows the theme chosen in T3 Code.
        "theme": data.get("theme") or "t3-code",
        "theme_follows_t3": data.get("theme_follows_t3", True),
        # "light", "dark" or "system" to set the page's appearance apart from T3 Code's; unset follows T3 Code.
        "appearance": data.get("appearance"),
    }


def save_settings(**changes: Any) -> None:
    data = read_json(HOME / "config.json")
    data.update(changes)
    write_json(HOME / "config.json", data)


def dashboard_url() -> str:
    return f"http://127.0.0.1:{settings()['port']}"


KEY_RE = re.compile(r"^(?:[A-Z][A-Z0-9]*-\d+(?:-[a-z0-9]+)*|[a-z0-9]+(?:-[a-z0-9]+)*)$")
TICKET_RE = re.compile(r"^([A-Z][A-Z0-9]*-\d+)")
THREAD_GROUPS = ("waiting", "working", "done", "stuck")

SCHEMA = """
CREATE TABLE IF NOT EXISTS days (
  day TEXT PRIMARY KEY,
  focus TEXT,
  sources TEXT,
  built_at TEXT
);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  day TEXT NOT NULL,
  section TEXT NOT NULL,
  parent_id INTEGER REFERENCES items(id) ON DELETE CASCADE,
  key TEXT,
  text TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'task' CHECK (kind IN ('task', 'info')),
  status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'done', 'dropped')),
  result TEXT,
  who TEXT,
  waiting_for TEXT,
  after TEXT,
  position REAL NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  done_at TEXT
);
CREATE INDEX IF NOT EXISTS items_day_idx ON items(day);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  at TEXT NOT NULL,
  by TEXT,
  code TEXT,
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_item_idx ON events(item_id);
CREATE TABLE IF NOT EXISTS threads (
  id TEXT PRIMARY KEY,
  link TEXT NOT NULL,
  grp TEXT NOT NULL,
  title TEXT,
  task TEXT,
  step TEXT,
  next TEXT,
  waiting_on TEXT,
  snoozed_until TEXT,
  item_key TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY,
  day TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('standup', 'update')),
  text TEXT NOT NULL,
  by TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_day_idx ON reports(day, kind);
"""


class PlanError(Exception):
    """A refused change; the message is shown to the caller as is."""


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def today() -> str:
    return dt.date.today().isoformat()


# ---- Projects ----------------------------------------------------------------------------------------------------


class Project:
    """One project's folder and settings (project.json)."""

    def __init__(self, folder: Path) -> None:
        self.dir = folder
        self.slug = folder.name
        self.config: Dict[str, Any] = json.loads((folder / "project.json").read_text())
        self.name: str = self.config.get("name") or self.slug
        self.root: str = self.config["root"]
        self.language: str = self.config.get("language") or settings()["language"]
        strings = i18n.load(self.language)
        # A section is an id, or [id, title, short label] for one the dictionary does not name.
        self.sections: List[List[str]] = []
        for entry in self.config.get("sections") or DEFAULT_SECTIONS:
            sid, *names = [entry] if isinstance(entry, str) else entry
            title = names[0] if names else i18n.t(strings, f"section.{sid}.title")
            chip = names[1] if len(names) > 1 else (i18n.t(strings, f"section.{sid}.chip") if not names else title)
            self.sections.append([sid, title, chip])
        self.section_ids = [s[0] for s in self.sections]
        self.counted = [s for s in self.config.get("counted", DEFAULT_COUNTED) if s in self.section_ids]
        self.startable = [s for s in self.config.get("startable", DEFAULT_STARTABLE) if s in self.section_ids]
        # The section of items that wait on others; the reports list it under its title.
        self.waiting = self.config.get("waiting_section", "waiting")
        self.reports: List[str] = self.config.get("reports", [])
        # A report may be written in a language of its own, e.g. a team update in English.
        self.report_languages: Dict[str, str] = self.config.get("report_languages", {})
        self.status = "active"  # or "deleted" / "archived" in T3, set by load_projects

    @property
    def db_path(self) -> Path:
        return self.dir / "plan.db"

    @property
    def url(self) -> str:
        return f"{dashboard_url()}/p/{self.slug}"

    def report_language(self, kind: str) -> str:
        return self.report_languages.get(kind) or self.language

    def save(self) -> None:
        write_json(self.dir / "project.json", self.config)

    def public(self) -> Dict[str, Any]:
        """What the dashboard page needs to know about the project."""
        return {
            "slug": self.slug, "name": self.name, "status": self.status, "reports": self.reports,
            "language": self.language, "daily": bool(self.config.get("daily")), "startable": self.startable,
            "sections": [{"id": s[0], "title": s[1], "chip": s[2]} for s in self.sections],
            "folded": self.config.get("folded", [self.waiting, "later"]),
        }


def t3_projects() -> Optional[List[Dict[str, Any]]]:
    """T3's projects, read-only. None when T3's state cannot be read (then every configured project counts as active)."""
    try:
        conn = sqlite3.connect(f"file:{T3_STATE_DB}?mode=ro", uri=True, timeout=2)
        try:
            rows = conn.execute(
                "SELECT project_id, title, workspace_root, deleted_at, archived_at FROM projection_projects"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return [{"id": r[0], "title": r[1], "root": r[2].rstrip("/"), "deleted": bool(r[3]), "archived": bool(r[4])}
            for r in rows]


def _git(folder: str, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "-C", folder, "rev-parse", *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def session_path(folder: str) -> str:
    """The folder as a path in the main checkout of its repository, so a worktree maps to its project and a
    subfolder keeps its place in it; the folder itself outside git."""
    common = _git(folder, "--path-format=absolute", "--git-common-dir")
    if not common:
        return str(Path(folder).resolve())
    root = Path(common).parent if Path(common).name == ".git" else Path(common)
    return str(root / (_git(folder, "--show-prefix") or "")).rstrip("/")


def _contains(root: str, path: str) -> bool:
    return path == root or path.startswith(root + "/")


def load_projects(t3: Optional[List[Dict[str, Any]]] = None, unreadable: Optional[List[Path]] = None) -> List[Project]:
    """Every configured project, with its state in T3. A project deleted or archived in T3 keeps its folder. One
    whose project.json cannot be read is left out, and listed in `unreadable` when the caller passes a list."""
    t3 = t3_projects() if t3 is None else t3
    out = []
    if not PROJECTS_DIR.is_dir():
        return out
    for folder in sorted(PROJECTS_DIR.iterdir()):
        if not (folder / "project.json").is_file():
            continue
        try:
            project = Project(folder)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            if unreadable is not None:
                unreadable.append(folder / "project.json")
            continue
        if t3 is not None:
            mine = [p for p in t3 if p["id"] == project.config.get("t3_project_id") or p["root"] == project.root]
            live = [p for p in mine if not p["deleted"] and not p["archived"]]
            if live:
                project.status = "active"
            elif any(p["archived"] and not p["deleted"] for p in mine):
                project.status = "archived"
            else:
                project.status = "deleted"
        out.append(project)
    return out


def current_project(folder: Optional[str] = None) -> Tuple[Optional[Project], str]:
    """The project a session in this folder belongs to, or None and why. The owner is the T3 project with the
    longest root that holds the session's folder, so a project inside another project's folder stays its own."""
    path = session_path(folder or os.getcwd())
    t3 = t3_projects()
    unreadable: List[Path] = []
    projects = load_projects(t3, unreadable)
    broken = f" Unreadable, so left out: {', '.join(map(str, unreadable))}." if unreadable else ""
    if t3 is None:
        owners = sorted((p for p in projects if _contains(p.root, path)), key=lambda p: len(p.root), reverse=True)
        return (owners[0], "") if owners else (None, "This session is in no project with a plan." + broken)
    active = [p for p in t3 if not p["deleted"] and not p["archived"]]
    live = sorted((p for p in active if _contains(p["root"], path)), key=lambda p: len(p["root"]), reverse=True)
    if not live:
        return None, "This session is in no active T3 project, so it has no plan."
    owner = live[0]
    # The plan made for this T3 project; else one left in this folder by a T3 project that is gone (re-added
    # under a new id). A plan whose own T3 project is still active elsewhere is never taken over by its old folder.
    active_ids = {p["id"] for p in active}
    project = next((p for p in projects if p.config.get("t3_project_id") == owner["id"]), None) or next(
        (p for p in projects if p.root == owner["root"] and p.config.get("t3_project_id") not in active_ids), None)
    if project is not None:
        _rebind(project, owner)
        return project, ""
    return None, (f"The T3 project \"{owner['title']}\" has no plan. `plan.py project init` gives it one, when the "
                  f"user asks.{broken}")


def _rebind(project: Project, owner: Dict[str, Any]) -> None:
    """Follow T3 when a project was re-added (new id, same folder) or moved (same id, new folder)."""
    if project.config.get("t3_project_id") != owner["id"] or project.root != owner["root"]:
        project.config["t3_project_id"] = owner["id"]
        project.config["root"] = project.root = owner["root"]
        project.save()
    project.status = "active"


def unconfigured_t3_projects(t3: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    t3 = t3_projects() if t3 is None else t3
    if t3 is None:
        return []
    projects = load_projects(t3)
    taken = {p.config.get("t3_project_id") for p in projects} | {p.root for p in projects}
    scratch = str(Path.home() / ".t3/scratch")
    return [p for p in t3 if not p["deleted"] and not p["archived"] and p["root"] != scratch
            and p["id"] not in taken and p["root"] not in taken]


def slugify(text: str) -> str:
    # Letters with marks lose them ("Zażółć" gives "zazolc"); the stroke of "ł" is not a mark, so it is named.
    plain = unicodedata.normalize("NFKD", text.lower().replace("ł", "l")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "project"


def init_project(folder: str, *, name: Optional[str], slug: Optional[str], daily: bool, tracker: Optional[str],
                 reports: List[str], language: Optional[str]) -> Project:
    path = session_path(folder)
    project, reason = current_project(folder)
    if project is not None:
        raise PlanError(f"This project already has a plan: {project.slug} ({project.dir}).")
    t3 = t3_projects() or []
    live = sorted((p for p in t3 if not p["deleted"] and not p["archived"] and _contains(p["root"], path)),
                  key=lambda p: len(p["root"]), reverse=True)
    if not live:
        raise PlanError(reason)
    owner = live[0]
    slug = slugify(slug or name or owner["title"])
    target = PROJECTS_DIR / slug
    if target.exists():
        raise PlanError(f"{target} exists already; pass another --slug.")
    for kind in reports:
        if kind not in REPORT_KINDS:
            raise PlanError(f"Unknown report {kind!r}: {', '.join(REPORT_KINDS)}.")
    target.mkdir(parents=True)
    config = {"name": name or owner["title"], "t3_project_id": owner["id"], "root": owner["root"], "daily": daily,
              "tracker": tracker or None, "reports": reports, "created_at": now()}
    if language:
        config["language"] = language
    write_json(target / "project.json", config)
    project = Project(target)
    connect(project).close()
    return project


def day_thread(project: Project) -> Optional[str]:
    """Today's day thread of the project, or None when it has none today."""
    data = read_json(project.dir / "day-thread.json")
    return data.get("threadId") if data.get("day") == today() else None


def set_day_thread(project: Project, thread_id: str) -> None:
    write_json(project.dir / "day-thread.json", {"day": today(), "threadId": thread_id})


# ---- The store ---------------------------------------------------------------------------------------------------


class PlanConn(sqlite3.Connection):
    """A connection to one project's plan; the functions below read the project's sections from it."""

    project: Project


def connect(project: Project) -> PlanConn:
    conn = sqlite3.connect(str(project.db_path), timeout=10, isolation_level=None, factory=PlanConn)
    conn.project = project
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.executescript(SCHEMA)
    return conn


class Tx:
    """BEGIN IMMEDIATE ... COMMIT, so two sessions never interleave a read and a write."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, kind: Any, *_: Any) -> None:
        self.conn.execute("ROLLBACK" if kind else "COMMIT")


def quiet_event(code: Optional[str]) -> bool:
    return code in QUIET_CODES


def parse_day(value: Optional[str]) -> str:
    if not value or value == "today":
        return today()
    if value == "next":
        return next_working_day(dt.date.today()).isoformat()
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError:
        raise PlanError(f"Bad date {value!r}: use YYYY-MM-DD, 'today' or 'next' (the next working day).")


def previous_working_day(day: dt.date) -> dt.date:
    day -= dt.timedelta(days=1)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day


def next_working_day(day: dt.date) -> dt.date:
    day += dt.timedelta(days=1)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def check_key(key: str) -> str:
    if not KEY_RE.match(key):
        raise PlanError(
            f"Bad key {key!r}: a ticket (ABC-123), a PR (PR-45), either with a suffix (ABC-123-alert), "
            "or a short lowercase name (empty-stacks)."
        )
    return key


def check_section(conn: PlanConn, section: str) -> str:
    ids = conn.project.section_ids
    if section not in ids:
        raise PlanError(f"Unknown section {section!r}: {', '.join(ids)}.")
    return section


def log(conn: sqlite3.Connection, item_id: int, text: str, by: Optional[str] = None, code: Optional[str] = None) -> None:
    """A note (no code), or an event the code records: its code, with the reason, result or changes as text."""
    conn.execute("INSERT INTO events(item_id, at, by, code, text) VALUES (?, ?, ?, ?, ?)", (item_id, now(), by, code, text))


def resolve(conn: sqlite3.Connection, ref: str) -> sqlite3.Row:
    """'#12' is an id; anything else a key: its open item, else the newest item with it."""
    ref = ref.strip()
    if ref.startswith("#") and ref[1:].isdigit():
        row = conn.execute("SELECT * FROM items WHERE id = ?", (int(ref[1:]),)).fetchone()
        if row is None:
            raise PlanError(f"No item {ref}.")
        return row
    rows = conn.execute(
        "SELECT * FROM items WHERE key = ? AND parent_id IS NULL ORDER BY (status = 'todo') DESC, id DESC", (ref,)
    ).fetchall()
    if not rows:
        raise PlanError(f"No item with the key {ref!r}. `plan.py show` lists the keys and numbers.")
    return rows[0]


def open_with_key(conn: sqlite3.Connection, key: str, exclude: Optional[int] = None) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM items WHERE key = ? AND parent_id IS NULL AND status = 'todo' AND kind = 'task' AND id IS NOT ?",
        (key, exclude),
    ).fetchone()


def next_position(conn: sqlite3.Connection, day: str, section: str, parent_id: Optional[int]) -> float:
    row = conn.execute(
        "SELECT MAX(position) FROM items WHERE day = ? AND section = ? AND parent_id IS ?", (day, section, parent_id)
    ).fetchone()
    return (row[0] or 0) + 1


def add_item(
    conn: sqlite3.Connection,
    *,
    text: str,
    section: Optional[str] = None,
    key: Optional[str] = None,
    day: Optional[str] = None,
    parent: Optional[sqlite3.Row] = None,
    kind: str = "task",
    who: Optional[str] = None,
    waiting_for: Optional[str] = None,
    after: Optional[str] = None,
    status: str = "todo",
    result: Optional[str] = None,
    by: Optional[str] = None,
    event: str = "added",
) -> int:
    text = text.strip()
    if not text:
        raise PlanError("Empty text.")
    if parent is not None:
        if parent["parent_id"] is not None:
            raise PlanError(f"#{parent['id']} is a step itself; add the step to its item, #{parent['parent_id']}.")
        if key:
            check_key(key)
        section, day = parent["section"], parent["day"]
        parent_id: Optional[int] = parent["id"]
    else:
        parent_id = None
        if not section:
            raise PlanError("Pass --section.")
        check_section(conn, section)
        if kind == "task":
            if not key:
                raise PlanError("An item without a parent needs --key.")
            check_key(key)
            clash = open_with_key(conn, key)
            if clash is not None and status == "todo":
                raise PlanError(
                    f"An open item with the key {key} exists already (#{clash['id']}, {clash['day']}). "
                    "Add a step with --parent, change it with edit, or use the key with a suffix (e.g. ABC-123-alert)."
                )
        elif key:
            check_key(key)
        day = day or today()
    stamp = now()
    cur = conn.execute(
        "INSERT INTO items(day, section, parent_id, key, text, kind, status, result, who, waiting_for, after, position,"
        " created_at, updated_at, done_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            day, section, parent_id, key, text, kind, status, result, who, waiting_for, after,
            next_position(conn, day, section, parent_id), stamp, stamp, stamp if status == "done" else None,
        ),
    )
    item_id = int(cur.lastrowid)
    log(conn, item_id, "", by, code=event)
    return item_id


def touch(conn: sqlite3.Connection, item_id: int, **fields: Any) -> None:
    fields["updated_at"] = now()
    sets = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(f"UPDATE items SET {sets} WHERE id = ?", (*fields.values(), item_id))


# ---- Reading -------------------------------------------------------------------------------------------------------


def item_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {k: row[k] for k in row.keys()}


def day_plan(conn: sqlite3.Connection, day: str, events_per_item: int = 6) -> Optional[Dict[str, Any]]:
    meta = conn.execute("SELECT * FROM days WHERE day = ?", (day,)).fetchone()
    rows = conn.execute("SELECT * FROM items WHERE day = ? ORDER BY position, id", (day,)).fetchall()
    if meta is None and not rows:
        return None
    items = {r["id"]: dict(item_dict(r), children=[], events=[]) for r in rows}
    if items:
        marks = ",".join("?" * len(items))
        for ev in conn.execute(
            f"SELECT * FROM events WHERE item_id IN ({marks}) ORDER BY at, id", tuple(items)
        ).fetchall():
            items[ev["item_id"]]["events"].append({"at": ev["at"], "by": ev["by"], "code": ev["code"], "text": ev["text"]})
        for item in items.values():
            item["events_total"] = len(item["events"])
            item["events"] = item["events"][-events_per_item:]
    sections = []
    for sid, title, *_ in conn.project.sections:
        top = []
        for item in items.values():
            if item["section"] != sid:
                continue
            parent = items.get(item["parent_id"]) if item["parent_id"] else None
            if parent is not None:
                parent["children"].append(item)
            elif item["parent_id"] is None:
                top.append(item)
        tasks = [i for i in top if i["kind"] == "task" and i["status"] != "dropped"]
        sections.append(
            {
                "id": sid,
                "title": title,
                "counted": sid in conn.project.counted,
                "items": top,
                "done": sum(1 for i in tasks if i["status"] == "done"),
                "total": len(tasks),
            }
        )
    counted = [s for s in sections if s["counted"]]
    return {
        "day": day,
        "focus": meta["focus"] if meta else None,
        "sources": meta["sources"] if meta else None,
        "built": bool(meta and meta["built_at"]),
        "built_at": meta["built_at"] if meta else None,
        "sections": sections,
        "done": sum(s["done"] for s in counted),
        "total": sum(s["total"] for s in counted),
    }


def upcoming(conn: sqlite3.Connection, after_day: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM items WHERE day > ? AND parent_id IS NULL AND status = 'todo' ORDER BY day, position",
        (after_day,),
    ).fetchall()
    return [item_dict(r) for r in rows]


def visible_threads(conn: sqlite3.Connection, day: str) -> List[Dict[str, Any]]:
    """Rows touched today, plus unfinished ones from the last week (a waiting thread may stay quiet for days)."""
    week_ago = (dt.date.fromisoformat(day) - dt.timedelta(days=7)).isoformat()
    rows = conn.execute(
        "SELECT * FROM threads WHERE substr(updated_at, 1, 10) = ? OR (grp != 'done' AND updated_at >= ?)"
        " ORDER BY updated_at DESC",
        (day, week_ago),
    ).fetchall()
    out = []
    for r in rows:
        t = item_dict(r)
        t["group"] = t.pop("grp")
        out.append(t)
    return out


def last_change(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT MAX(x) FROM (SELECT MAX(updated_at) AS x FROM items UNION ALL SELECT MAX(at) FROM events"
        " UNION ALL SELECT MAX(updated_at) FROM threads UNION ALL SELECT MAX(created_at) FROM reports)"
    ).fetchone()
    return row[0] or ""


# ---- Stand-up and daily update ---------------------------------------------------------------------------------------

REPORT_KINDS = ("standup", "update")


def save_report(conn: sqlite3.Connection, day: str, kind: str, text: str, by: Optional[str]) -> int:
    if kind not in REPORT_KINDS:
        raise PlanError(f"Unknown report {kind!r}: {', '.join(REPORT_KINDS)}.")
    if not text.strip():
        raise PlanError("Empty text.")
    cur = conn.execute(
        "INSERT INTO reports(day, kind, text, by, created_at) VALUES (?, ?, ?, ?, ?)", (day, kind, text.strip(), by, now())
    )
    return int(cur.lastrowid)


def latest_report(conn: sqlite3.Connection, day: str, kind: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM reports WHERE day = ? AND kind = ? ORDER BY id DESC LIMIT 1", (day, kind)
    ).fetchone()
    if row is None:
        return None
    report = item_dict(row)
    # How much the plan moved after the text was written, so a stale text is visible as such.
    report["changes_since"] = conn.execute(
        "SELECT COUNT(*) FROM events WHERE at > ? AND substr(at, 1, 10) = ?", (report["created_at"], day)
    ).fetchone()[0]
    return report


def _label(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    """The item's key, or its parent's for a step, so a line says what it belongs to."""
    if row["key"]:
        return row["key"]
    if row["parent_id"]:
        parent = conn.execute("SELECT key FROM items WHERE id = ?", (row["parent_id"],)).fetchone()
        return parent["key"] if parent and parent["key"] else ""
    return ""


def shorten(text: Optional[str], limit: int = 120) -> str:
    """The bold lead of an item, else its first sentence: enough to say it at a stand-up."""
    text = (text or "").strip()
    lead = re.match(r"^\*\*(.+?)\*\*", text)
    if lead:
        text = lead.group(1).rstrip(" .:")
    else:
        text = re.split(r"(?<=[.;])\s", text, maxsplit=1)[0].rstrip(" .;")
        if text.count("(") > text.count(")"):  # the cut fell inside a parenthesis: drop the open one
            text = text[: text.rfind("(")].rstrip(" ,:") or text
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _line(conn: sqlite3.Connection, row: sqlite3.Row, extra: Optional[str] = None) -> Dict[str, Any]:
    return {"id": row["id"], "key": _label(conn, row), "text": shorten(row["text"]), "full": row["text"],
            "extra": shorten(extra, 160) if extra else None, "extra_full": extra}


def done_on(conn: sqlite3.Connection, day: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM items WHERE status = 'done' AND kind = 'task' AND substr(done_at, 1, 10) = ? ORDER BY done_at",
        (day,),
    ).fetchall()
    return [_line(conn, r, r["result"]) for r in rows]


def progress_on(conn: sqlite3.Connection, day: str) -> List[Dict[str, Any]]:
    """The newest note a session wrote that day on each item still open: what moved without finishing. Events the
    code records (a change of fields or state) and the planners' notes are not progress of the work."""
    planners = settings()["planners"]
    marks = ",".join("?" * len(planners))
    rows = conn.execute(
        "SELECT i.*, e.text AS note FROM events e JOIN items i ON i.id = e.item_id"
        f" WHERE substr(e.at, 1, 10) = ? AND i.status = 'todo' AND e.code IS NULL"
        f" AND (e.by IS NULL OR e.by NOT IN ({marks})) ORDER BY e.at",
        (day, *planners),
    ).fetchall()
    latest: Dict[int, sqlite3.Row] = {}
    for r in rows:
        latest[r["id"]] = r
    return [_line(conn, r, r["note"]) for r in latest.values()]


def waiting_lines(conn: sqlite3.Connection, day: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM items WHERE day = ? AND section = ? AND status = 'todo' AND kind = 'task'"
        " AND parent_id IS NULL ORDER BY position",
        (day, conn.project.waiting),
    ).fetchall()
    lines = [_line(conn, r, " · ".join(x for x in (r["who"], r["waiting_for"]) if x)) for r in rows]
    listed = {line["key"] for line in lines} | {TICKET_RE.match(k).group(1) for k in
                                                 (line["key"] for line in lines) if TICKET_RE.match(k)}
    for t in visible_threads(conn, day):
        if t["group"] != "stuck":
            continue
        ticket = re.search(r"\b[A-Z][A-Z0-9]*-\d+", t["title"] or "")
        if t["item_key"] in listed or (ticket and ticket.group(0) in listed):
            continue  # the plan already says what this thread waits for
        title = t["title"] or t["task"] or t["id"]
        lines.append({"id": None, "key": t["item_key"] or "", "text": shorten(title), "full": title,
                      "extra": t["waiting_on"], "extra_full": t["waiting_on"]})
    return lines


def open_today(conn: sqlite3.Connection, day: str) -> List[Dict[str, Any]]:
    counted = conn.project.counted
    marks = ",".join("?" * len(counted))
    rows = conn.execute(
        f"SELECT * FROM items WHERE day = ? AND section IN ({marks}) AND status = 'todo'"
        " AND kind = 'task' AND parent_id IS NULL ORDER BY position",
        (day, *counted),
    ).fetchall()
    rows.sort(key=lambda r: counted.index(r["section"]))
    return [_line(conn, r) for r in rows]


def draft(conn: PlanConn, day: str, kind: str) -> Dict[str, Any]:
    """The raw facts for a report, built from the plan with no model: a live draft, never the text that is sent.
    Its headings are in the project's language, like the plan's own texts; only the written report takes the
    report's language."""
    strings = i18n.load(conn.project.language)
    waiting = dict((x[0], x[1]) for x in conn.project.sections).get(conn.project.waiting) or i18n.t(strings, "draft.waiting")
    if kind == "standup":
        prev = previous_working_day(dt.date.fromisoformat(day)).isoformat()
        parts = [
            (i18n.t(strings, "draft.yesterday_done", date=f"{prev[8:10]}.{prev[5:7]}"), done_on(conn, prev)),
            (i18n.t(strings, "draft.yesterday_moved", date=f"{prev[8:10]}.{prev[5:7]}"), progress_on(conn, prev)),
            (i18n.t(strings, "draft.today"), open_today(conn, day)),
            (i18n.t(strings, "draft.blockers"), waiting_lines(conn, day)),
        ]
    else:
        progress = progress_on(conn, day)
        moved = {line["id"] for line in progress}
        parts = [
            (i18n.t(strings, "draft.done_today"), done_on(conn, day)),
            (i18n.t(strings, "draft.in_progress"), progress + [line for line in open_today(conn, day) if line["id"] not in moved]),
            (waiting, waiting_lines(conn, day)),
        ]
    return {"kind": kind, "day": day, "sections": [{"title": t, "lines": lines} for t, lines in parts]}


def draft_text(d: Dict[str, Any]) -> str:
    out = []
    for sec in d["sections"]:
        out.append(f"## {sec['title']}")
        if not sec["lines"]:
            out.append("- (none)")
        for line in sec["lines"]:
            key = f"{line['key']} " if line["key"] else ""
            extra = f" -> {line['extra']}" if line["extra"] else ""
            out.append(f"- {key}{line['text']}{extra}")
        out.append("")
    return "\n".join(out).rstrip()
