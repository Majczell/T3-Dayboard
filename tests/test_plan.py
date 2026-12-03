"""The changes agents make to a plan all day: add, tick, carry over."""

import datetime as dt
import sqlite3
import unittest
from typing import Any, List

from support import Sandbox


class PlanChanges(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.folder = self.t3_project("work", "work")
        self.project = self.give_plan(self.folder, "work")

    def plan(self, *argv: str) -> str:
        code, said = self.run_plan(self.folder, *argv)
        self.assertEqual(code, 0, said)
        return said

    def rows(self, sql: str) -> List[Any]:
        conn = sqlite3.connect(str(self.project.db_path))
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def test_a_key_has_one_open_item_at_a_time(self) -> None:
        self.plan("add", "--section", "main", "--key", "ABC-1", "--text", "First")
        code, said = self.run_plan(self.folder, "add", "--section", "main", "--key", "ABC-1", "--text", "Again")
        self.assertEqual(code, 2)
        self.assertIn("exists already", said)
        self.plan("done", "ABC-1")
        self.plan("add", "--section", "main", "--key", "ABC-1", "--text", "A follow-up")
        self.assertEqual(self.rows("SELECT status FROM items ORDER BY id"), [("done",), ("todo",)])

    def test_ticking_an_item_twice_keeps_the_first_result_and_time(self) -> None:
        self.plan("add", "--section", "main", "--key", "task", "--text", "Task")
        self.plan("done", "task", "--result", "merged")
        before = self.rows("SELECT done_at, result FROM items")
        self.assertIn("done already", self.plan("done", "#1", "--result", "something else"))
        self.assertEqual(self.rows("SELECT done_at, result FROM items"), before)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM events WHERE code = 'done'"), [(1,)])

    def test_a_step_cannot_have_steps_of_its_own(self) -> None:
        self.plan("add", "--section", "main", "--key", "task", "--text", "Task")
        self.plan("add", "--parent", "task", "--text", "Step")
        code, _ = self.run_plan(self.folder, "add", "--parent", "#2", "--text", "Step of a step")
        self.assertEqual(code, 2)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM items"), [(2,)])

    def test_carrying_moves_open_items_with_their_steps_and_leaves_done_ones(self) -> None:
        last_week = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        today = dt.date.today().isoformat()
        self.plan("add", "--section", "main", "--key", "open", "--text", "Still open", "--day", last_week)
        self.plan("add", "--parent", "open", "--text", "Its step")
        self.plan("add", "--section", "main", "--key", "closed", "--text", "Finished", "--day", last_week)
        self.plan("done", "closed")
        self.assertIn("Carried to " + today + ": 1", self.plan("carry", "--to", "today"))
        self.assertEqual(self.rows("SELECT key, day FROM items WHERE parent_id IS NULL ORDER BY id"),
                         [("open", today), ("closed", last_week)])
        self.assertEqual(self.rows("SELECT day FROM items WHERE parent_id IS NOT NULL"), [(today,)])
        self.assertEqual(self.plan("count").strip(), "0/1")


if __name__ == "__main__":
    unittest.main()
