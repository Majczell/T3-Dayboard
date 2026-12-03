"""Reading T3 Code's theme choice from its storage, and colours from theme files: both are other programs' files,
so neither may break the dashboard or reach its page unchecked."""

import os
import struct
import unittest
from pathlib import Path
from unittest import mock

from support import Sandbox

import t3client
import themes

KEY = b"_app://site" + t3client.KEYS["theme"]


def batch(value: bytes, sequence: int) -> bytes:
    return struct.pack("<QI", sequence, 1) + bytes([1, len(KEY)]) + KEY + bytes([len(value)]) + value


def record(content: bytes) -> bytes:
    return bytes(4) + struct.pack("<HB", len(content), 1) + content


class Storage(Sandbox):
    def choices(self, **files: bytes) -> dict:
        folder = self.root / "leveldb"
        folder.mkdir(exist_ok=True)
        for name, content in files.items():
            (folder / name.replace("_", ".")).write_bytes(content)
        with mock.patch.dict(os.environ, {"T3_DAYBOARD_T3_STORAGE": str(folder)}):
            return t3client.choices()

    def test_the_newest_stored_theme_wins(self) -> None:
        log = record(batch(b"\x01ocean", 7)) + record(batch(b"\x01iris", 9)) + record(batch(b"\x01grove", 8))
        self.assertEqual(self.choices(**{"000003_log": log}), {"theme": "iris"})

    def test_a_record_cut_short_and_a_damaged_table_do_not_hide_the_rest(self) -> None:
        log = record(batch(b"\x01iris", 1)) + record(batch(b"\x01ocean", 2))[:19]
        table = b"not a table" * 10 + t3client.TABLE_MAGIC
        self.assertEqual(self.choices(**{"000003_log": log, "000005_ldb": table}), {"theme": "iris"})

    def test_compressed_blocks_are_unpacked(self) -> None:
        # The length, a literal "abcd", then a copy of the last four bytes.
        self.assertEqual(t3client.unsnappy(bytes([8, 0x0C]) + b"abcd" + bytes([0x01, 4])), b"abcdabcd")
        with self.assertRaises(ValueError):
            t3client.unsnappy(bytes([8, 0x01, 4]))  # a copy from before the start


class ThemeFiles(Sandbox):
    def theme(self, content: str) -> dict:
        folder = self.root / "themes"
        folder.mkdir(exist_ok=True)
        (folder / "mine.json").write_text(content)
        with mock.patch.object(themes, "T3_THEMES_DIR", Path(folder)):
            return themes.resolve("mine")

    def test_only_plain_colours_reach_the_page(self) -> None:
        shown = self.theme('{"appearance": "dark", "canvas": "#101010", "accent": "red; } body { display: none"}')
        self.assertEqual(shown["dark"]["bg"], "#101010")
        self.assertEqual(shown["dark"]["accent"], themes.BUILT_IN[themes.DEFAULT_THEME]["dark"][2])

    def test_a_malformed_number_in_a_colour_is_not_an_error(self) -> None:
        self.assertEqual(self.theme('{"accent": "oklch(0..5 0.1 30)"}')["id"], "mine")


if __name__ == "__main__":
    unittest.main()
