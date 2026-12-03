"""T3 Dayboard's dashboard: one page per project (/p/<project>) with today's plan and its threads' rows, from that
project's own plan.db (see plandb.py). The page of one project never reads another's.

Serves on 127.0.0.1 only, to requests addressed to that address, and never edits a plan: agents do that through
plan.py and row.py.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import i18n  # noqa: E402
import plandb as db  # noqa: E402
import themes  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("T3_DAYBOARD_PORT") or db.settings()["port"])


def find_project(slug: str) -> Optional[db.Project]:
    return next((p for p in db.load_projects() if p.slug == slug), None)


def projects_state() -> Dict[str, Any]:
    t3 = db.t3_projects()
    lang = db.settings()["language"]
    return {
        "page_version": page_version(),
        "language": lang,
        "strings": i18n.load(lang),
        "theme": themes.active(db.settings(), wait=False),
        "projects": [dict(p.public(), url=f"/p/{p.slug}") for p in db.load_projects(t3) if p.status == "active"],
        "without_plan": [p["title"] for p in db.unconfigured_t3_projects(t3)],
    }


def page_version() -> str:
    """Lets an open page reload itself when the page or a dictionary changes."""
    files = [HERE / "index.html", *i18n.SHIPPED.glob("*.json"), *i18n.user_dir().glob("*.json")]
    return str(max(int(f.stat().st_mtime) for f in files if f.exists()))


def state(project: db.Project) -> Dict[str, Any]:
    now = dt.datetime.now()
    day = now.date()
    strings = i18n.load(project.language)
    result: Dict[str, Any] = {
        "date": day.isoformat(),
        "server_time": now.isoformat(timespec="seconds"),
        "page_version": page_version(),
        "strings": strings,
        "theme": themes.active(db.settings(), wait=False),
        "user_name": db.settings()["user_name"],
        "project": project.public(),
        "plan": None,
        "plan_error": None,
    }
    if project.status != "active":
        result["plan_error"] = i18n.t(strings, f"error.project_{project.status}", path=str(project.dir))
        return result
    try:
        conn = db.connect(project)
        try:
            result["plan"] = db.day_plan(conn, day.isoformat())
            result["upcoming"] = db.upcoming(conn, day.isoformat())
            result["threads"] = db.visible_threads(conn, day.isoformat())
            result["updated_at"] = db.last_change(conn)
            result["reports"] = {
                kind: {"saved": db.latest_report(conn, day.isoformat(), kind), "draft": db.draft(conn, day.isoformat(), kind)}
                for kind in project.reports
            }
        finally:
            conn.close()
        if result["plan"] is None:
            result["plan_error"] = i18n.t(strings, "error.no_plan_today")
            result["no_plan"] = True  # an ordinary morning, not a failure
    except Exception as error:  # the page shows it instead of going blank
        result["plan_error"] = i18n.t(strings, "error.db", error=str(error))
    return result


THREAD_LINK = re.compile(r"^t3-thread://v2/([A-Za-z0-9_%:-]+)/([A-Za-z0-9_%:-]+)$")


def open_thread(link: str) -> Optional[str]:
    """Switch the T3 window to a thread. The page itself cannot: a browser asks before any non-web link,
    and T3 accepts only its registered t3code://threads/<environment>/<thread> form from the system."""
    match = THREAD_LINK.match(link)
    if not match:
        return "bad_link"
    result = subprocess.run(["open", f"t3code://threads/{match.group(1)}/{match.group(2)}"], capture_output=True, timeout=5)
    return None if result.returncode == 0 else "not_opened"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def addressed_here(self) -> bool:
        """Whether the request names this server. A web page whose own name was pointed at 127.0.0.1 would
        otherwise read the plans as if it were the dashboard."""
        if (self.headers.get("Host") or "").lower() in (f"{HOST}:{PORT}", f"localhost:{PORT}"):
            return True
        self.send_json({"error": "forbidden"}, 403)
        return False

    def do_GET(self) -> None:
        if not self.addressed_here():
            return
        url = urlsplit(self.path)
        path = url.path
        page = re.match(r"^/p/([a-z0-9-]+)/?$", path)
        api = re.match(r"^/api/p/([a-z0-9-]+)/state$", path)
        if path in ("/", "/index.html"):
            # With one project there is nothing to choose: go straight to its page.
            active = [p for p in db.load_projects() if p.status == "active"]
            if len(active) == 1:
                self.send_response(302)
                self.send_header("Location", f"/p/{quote(active[0].slug)}" + (f"?{url.query}" if url.query else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_page()
        elif page:
            self.send_page()
        elif path == "/api/projects":
            self.send_json(projects_state())
        elif api:
            project = find_project(api.group(1))
            if project is None:
                self.send_json({"error": "no_project"}, 404)
            else:
                self.send_json(state(project))
        elif path == "/health":
            self.send_json({"ok": True})
        else:
            self.send_json({"error": "not found"}, 404)

    def send_page(self) -> None:
        body = (HERE / "index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if not self.addressed_here():
            return
        if self.path != "/api/open":
            self.send_json({"error": "not found"}, 404)
            return
        # Only the dashboard page itself may act; a cross-site form post carries a foreign Origin.
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            self.send_json({"error": "forbidden"}, 403)
            return
        try:
            length = min(max(int(self.headers.get("Content-Length", "0")), 0), 4096)
            payload = json.loads(self.rfile.read(length) or b"{}")
            error = open_thread(str(payload["link"]))
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
            error = "failed"
        self.send_json({"error": error} if error else {"ok": True}, 409 if error else 200)


def daemonize(log_path: Path) -> None:
    """Detach from the agent session that started us, which kills its process group when it ends.
    launchd keeps the server running; this is the fallback when it cannot."""
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    if os.fork() > 0:
        os._exit(0)
    os.chdir(str(db.HOME))
    devnull = os.open(os.devnull, os.O_RDONLY)
    log = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(devnull, 0)
    os.dup2(log, 1)
    os.dup2(log, 2)


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    if "--daemon" in sys.argv:
        daemonize(db.HOME / "server.log")
    server.serve_forever()
