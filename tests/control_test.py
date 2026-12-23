"""Tests for the idle button actions."""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from control import standby_action
import display
import entity


class StandbyActionTests(unittest.TestCase):
    def test_double_press_starts_without_changing_language(self) -> None:
        self.assertEqual(standby_action("e", "ja"), ("start", "ja"))

    def test_long_press_toggles_between_japanese_and_english(self) -> None:
        self.assertEqual(standby_action("i", "ja"), ("toggle_language", "en"))
        self.assertEqual(standby_action("p", "en"), ("toggle_language", "ja"))

    def test_unrelated_key_keeps_standby(self) -> None:
        self.assertEqual(standby_action("o", "ja"), ("wait", "ja"))

    def test_long_press_hint_uses_the_target_language(self) -> None:
        self.assertIn("Long press to switch to English.", entity.STANDBY["ja"])
        self.assertIn("長押しで日本語に切り替える。", display.unmarked(entity.STANDBY["en"]))

    def test_standby_orientation_is_forced_by_language(self) -> None:
        self.assertTrue(display.is_vertical(entity.STANDBY["ja"], True))
        self.assertFalse(display.is_vertical(entity.STANDBY["en"], False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
