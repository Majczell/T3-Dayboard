"""A scratch installation for the tests: its own home folder and its own copy of T3 Code's project list."""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Iterator, Optional, Tuple
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "app"))

import plan  # noqa: E402
import plandb as db  # noqa: E402


class Sandbox(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        (self.home / "projects").mkdir(parents=True)
        self.t3_db = self.root / "t3.sqlite"
        conn = sqlite3.connect(str(self.t3_db))
        conn.execute("CREATE TABLE projection_projects(project_id TEXT PRIMARY KEY, title TEXT, workspace_root TEXT,"
                     " deleted_at TEXT, archived_at TEXT)")
        conn.commit()
        conn.close()
        for patch in (
            mock.patch.object(db, "HOME", self.home),
            mock.patch.object(db, "PROJECTS_DIR", self.home / "projects"),
            mock.patch.object(db, "T3_STATE_DB", self.t3_db),
            mock.patch.dict(os.environ, {"T3_DAYBOARD_HOME": str(self.home)}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def t3_project(self, project_id: str, folder: str, deleted: bool = False) -> Path:
        """Add a project to T3's list (or move, delete or restore the one with this id); returns its folder."""
        path = self.root / folder
        path.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.t3_db))
        conn.execute("INSERT OR REPLACE INTO projection_projects VALUES (?, ?, ?, ?, NULL)",
                     (project_id, project_id, str(path), "2026-01-01" if deleted else None))
        conn.commit()
        conn.close()
        return path

    def git(self, folder: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(folder), "-c", "user.name=test", "-c", "user.email=test@example.com", *args],
                       check=True, capture_output=True)

    def give_plan(self, folder: Path, slug: str) -> db.Project:
        return db.init_project(str(folder), name=None, slug=slug, daily=False, tracker=None, reports=[], language="en")

    def owner(self, folder: Path) -> Optional[str]:
        """The slug of the plan a session in this folder gets, or None."""
        project, _ = db.current_project(str(folder))
        return project.slug if project else None

    def run_plan(self, folder: Path, *argv: str) -> Tuple[int, str]:
        """plan.py as a session in the folder runs it: the exit code and everything it printed."""
        out = io.StringIO()
        with chdir(folder), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = plan.main(list(argv))
        return code, out.getvalue()


@contextlib.contextmanager
def chdir(folder: Path) -> Iterator[None]:
    before = os.getcwd()
    os.chdir(str(folder))
    try:
        yield
    finally:
        os.chdir(before)
