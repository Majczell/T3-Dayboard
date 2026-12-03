"""Which plan a session gets. A wrong answer here writes one project's work into another project's plan."""

import unittest

from support import Sandbox


class WhichPlan(Sandbox):
    def test_a_project_in_a_subfolder_of_a_repository_keeps_its_own_plan(self) -> None:
        repo = self.t3_project("whole", "repo")
        part = self.t3_project("part", "repo/app")
        self.git(repo, "init", "-q")
        self.git(repo, "commit", "-q", "--allow-empty", "-m", "init")
        self.give_plan(repo, "whole")
        self.give_plan(part, "part")
        self.assertEqual(self.owner(repo), "whole")
        self.assertEqual(self.owner(part), "part")

        worktree = self.root / "worktree"
        self.git(repo, "worktree", "add", "-q", str(worktree), "-b", "feature")
        (worktree / "app").mkdir()
        self.assertEqual(self.owner(worktree), "whole")
        self.assertEqual(self.owner(worktree / "app"), "part")

    def test_a_folder_outside_every_project_gets_no_plan_and_changes_nothing(self) -> None:
        self.give_plan(self.t3_project("one", "one"), "one")
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        code, said = self.run_plan(elsewhere, "add", "--section", "main", "--key", "task", "--text", "Task")
        self.assertEqual(code, 3)
        self.assertIn("Change nothing in the plan", said)

    def test_a_new_project_in_a_moved_project_s_old_folder_does_not_take_its_plan(self) -> None:
        old = self.t3_project("first", "old")
        self.give_plan(old, "first")
        new = self.t3_project("first", "new")  # T3 moved the project
        self.t3_project("second", "old")       # and another one was created where it used to be
        self.assertIsNone(self.owner(old))
        self.assertEqual(self.owner(new), "first")

    def test_a_project_added_to_t3_again_gets_its_plan_back(self) -> None:
        folder = self.t3_project("before", "work")
        self.give_plan(folder, "work")
        self.t3_project("before", "work", deleted=True)
        self.assertIsNone(self.owner(folder))
        self.t3_project("after", "work")
        self.assertEqual(self.owner(folder), "work")

    def test_one_unreadable_project_file_leaves_the_other_projects_working(self) -> None:
        good = self.t3_project("good", "good")
        self.give_plan(good, "good")
        for name, content in (("no-root", '{"name": "No root"}'), ("not-json", "[1")):
            (self.home / "projects" / name).mkdir()
            (self.home / "projects" / name / "project.json").write_text(content)
        self.assertEqual(self.owner(good), "good")
        code, _ = self.run_plan(good, "show")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
