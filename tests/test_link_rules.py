"""link-rules.sh edits the user's own instruction files, so it may only ever touch its own block."""

import os
import subprocess
import unittest

from support import REPO, Sandbox

START, END = "<!-- t3-dayboard:start -->", "<!-- t3-dayboard:end -->"


class LinkRules(Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.claude = self.root / "CLAUDE.md"
        self.codex = self.root / "AGENTS.md"

    def link(self, action: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, T3_DAYBOARD_CLAUDE_FILE=str(self.claude), T3_DAYBOARD_CODEX_FILE=str(self.codex))
        return subprocess.run([str(REPO / "link-rules.sh"), action], env=env, capture_output=True, text=True)

    def test_adding_twice_then_removing_leaves_the_user_s_text_as_it_was(self) -> None:
        self.claude.write_text("# Mine\n\nMy own rule.\n")
        self.assertEqual(self.link("add").returncode, 0)
        self.assertEqual(self.link("add").returncode, 0)
        text = self.claude.read_text()
        self.assertEqual((text.count(START), text.count(END)), (1, 1))
        self.assertIn("rules.md", text)
        self.assertIn("rules.md", self.codex.read_text())
        self.assertEqual(self.link("remove").returncode, 0)
        self.assertEqual(self.claude.read_text(), "# Mine\n\nMy own rule.\n")
        self.assertEqual(self.codex.read_text(), "")

    def test_a_block_with_a_missing_end_marker_is_refused_and_nothing_changes(self) -> None:
        damaged = f"# Mine\n\n{START}\nold line\n\nMy own rule, written after the damaged block.\n"
        self.claude.write_text(damaged)
        for action in ("add", "remove"):
            self.assertNotEqual(self.link(action).returncode, 0)
            self.assertEqual(self.claude.read_text(), damaged)


if __name__ == "__main__":
    unittest.main()
