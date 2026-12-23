"""Tests for the verse on the panel: no marks of prose, and the Japanese haiku."""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import entity
from model_clients import QwenChatClient


class Replies(QwenChatClient):
    """Gives its replies in turn, the last again once they run out, and keeps what it was asked."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.asked: list[list[dict]] = []

    def generate(self, system, history, max_tokens, think=None) -> str:
        self.asked.append(history)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class ProseMarkTests(unittest.TestCase):
    def test_dashes_colons_and_semicolons_are_prose(self) -> None:
        for marked in ("Reach—your voice", "a door – left", "Listen: go", "it deepens; go",
                       "名は――声", "名：声", "go -- now", "go - now"):
            self.assertTrue(entity.PROSE_MARKS_RE.search(marked), marked)

    def test_hyphenated_words_and_the_long_vowel_are_not(self) -> None:
        for plain in ("well-being", "コーヒー", "ドアの向こう", "Go, now."):
            self.assertFalse(entity.PROSE_MARKS_RE.search(plain), plain)

    def test_marks_become_pauses_never_at_a_line_end(self) -> None:
        self.assertEqual(
            entity.unmarked("Speak—your voice is truth.\nListen:\n— and go;", "en"),
            "Speak, your voice is truth.\nListen\nand go",
        )
        self.assertEqual(entity.unmarked("名は――声となる", "ja"), "名は、声となる")

    def test_stanza_breaks_survive(self) -> None:
        self.assertEqual(entity.unmarked("one line\n\nanother", "en"), "one line\n\nanother")


class InscribeTests(unittest.TestCase):
    def test_a_verse_with_a_dash_is_carved_again(self) -> None:
        mind = Replies("Speak—\nyour truth waits.", "Speak\nyour truth waits.")
        self.assertEqual(entity.inscribe(mind, "Speak. Your truth waits for you.", "en"),
                         "Speak\nyour truth waits.")
        self.assertIn("Dashes, colons and semicolons", mind.asked[1][-1]["content"])

    def test_the_last_try_is_kept_with_its_marks_made_pauses(self) -> None:
        mind = Replies("Speak; your truth\nwaits.")
        self.assertEqual(entity.inscribe(mind, "Speak. Your truth waits for you.", "en"),
                         "Speak, your truth\nwaits.")

    def test_more_than_five_lines_is_carved_again(self) -> None:
        mind = Replies("You\nwill\nspeak\nand\nit\nbends.", "You will speak\nand it bends.")
        self.assertEqual(entity.inscribe(mind, "You will speak, and the silence bends.", "en"),
                         "You will speak\nand it bends.")

    def test_the_spoken_words_shown_bear_no_marks(self) -> None:
        mind = Replies("I cannot write a poem of this.")
        self.assertEqual(entity.inscribe(mind, "Reach—your voice is truth; go.", "en"),
                         "Reach, your voice is truth, go.")

    def test_a_poem_too_long_is_carved_rather_than_the_spoken_words(self) -> None:
        # The ritual's: four lines, 33 words, asked three times, never shorter.
        long = ("The path is a thread\nthat binds the restless heart\nto the quiet that "
                "waits beneath your fear and the dark you carry\nwalk it slowly and it will "
                "hold you when the night falls hard")
        spoken = ("The path you seek is not in choosing, but in walking. " * 3).strip()
        mind = Replies(long)
        verse = entity.inscribe(mind, spoken, "en")
        self.assertNotIn("choosing", verse)
        self.assertEqual(verse.split(), long.split())
        self.assertIn(f"{len(long.split())} words", mind.asked[1][-1]["content"])

    def test_the_nearest_poem_is_carved_not_the_last(self) -> None:
        spoken = "The silence bends when you speak, and the door you fear stands open."
        mind = Replies("You\nspeak\nthe\nsilence\nbends\nopen",       # six lines: astray 3
                       "Speak; it bends.",                             # a mark: astray 1
                       "You\nspeak\nthe\nsilence\nbends\nopen")
        self.assertEqual(entity.inscribe(mind, spoken, "en"), "Speak, it bends.")

    def test_lines_too_wide_are_parted_not_carved_again(self) -> None:
        wide = "Silence holds your breath.\nA door stays closed."
        spoken = "Silence holds your breath, and the door stays closed until you knock."
        mind = Replies(wide)
        verse = entity.inscribe(mind, spoken, "en")
        self.assertEqual(len(mind.asked), 1)
        self.assertEqual(entity.too_wide(verse), [])
        self.assertEqual(verse, "Silence holds\nyour breath.\n\nA door stays closed.")

    def test_short_lines_are_kept_as_they_are(self) -> None:
        mind = Replies("A door\nstays closed.\nKnock.")
        self.assertEqual(entity.inscribe(mind, "The door stays closed until you knock.", "en"),
                         "A door\nstays closed.\nKnock.")
        self.assertEqual(len(mind.asked), 1)


class PartedTests(unittest.TestCase):
    def test_a_wide_line_parts_evenly_with_no_word_alone(self) -> None:
        parts = entity.parted("Silence holds your breath.")
        self.assertEqual(" ".join(parts), "Silence holds your breath.")
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p.split()) > 1 for p in parts), parts)
        self.assertEqual(entity.too_wide("\n".join(parts)), [])

    def test_a_wide_line_parts_at_its_comma(self) -> None:
        self.assertEqual(entity.parted("Speak, the silence bends."), ["Speak,", "the silence bends."])

    def test_a_line_that_fits_is_not_parted(self) -> None:
        self.assertEqual(entity.parted("A door"), ["A door"])

    def test_reflowed_leaves_a_poem_that_fits_alone(self) -> None:
        self.assertEqual(entity.reflowed("A door\nstays closed."), "A door\nstays closed.")


class AlignTests(unittest.TestCase):
    @staticmethod
    def ink_left(image) -> int:
        # The leftmost column with ink in it.
        from PIL import ImageOps
        return ImageOps.invert(image.convert("L")).getbbox()[0]

    def test_english_stands_flush_left(self) -> None:
        import display
        if not display.ALIGN_LEFT:
            self.skipTest("TEXT_ALIGN=center")
        short = self.ink_left(display.render_text("Knock."))
        long = self.ink_left(display.render_text("Knock.\nThe door stays closed."))
        self.assertLess(short, display.MARGIN_X + 8)
        self.assertLess(abs(short - long), 6)

    def test_the_standby_stands_flush_left_too(self) -> None:
        # Its Japanese hint once made it count as Japanese, and so centred.
        import display
        if not display.ALIGN_LEFT:
            self.skipTest("TEXT_ALIGN=center")
        image = display.render_text(entity.STANDBY["en"], dense=True, vertical=False)
        self.assertLess(self.ink_left(image), display.MARGIN_X + 8)


@unittest.skipIf(entity.pykakasi is None, "pykakasi reads the haiku aloud")
class HaikuTests(unittest.TestCase):
    def test_on_are_counted_as_read_aloud(self) -> None:
        self.assertEqual(entity.on_count(entity.reading("古池や")), 5)
        self.assertEqual(entity.on_count(entity.reading("蛙飛び込む")), 7)
        self.assertEqual(entity.on_count(entity.reading("一歩出しゃ")), 5)   # いっぽだしゃ

    def test_a_true_haiku_has_no_fault(self) -> None:
        self.assertIsNone(entity.unhaiku("古池や\n蛙飛び込む\n水の音"))
        fault, astray = entity.unhaiku("静かな電話を\n蛙飛び込む\n水の音")
        self.assertIn("8 on", fault)
        self.assertEqual(astray, 3)

    def test_a_haiku_is_assembled_from_lines_that_keep_the_form(self) -> None:
        poems = [["恐れは過ぎゆき", "朝に登れと", "影に告ぐ"],
                 ["坂の上", "待つものがあると", "語る声"]]
        self.assertEqual(entity.assembled(poems), ["坂の上", "朝に登れと", "影に告ぐ"])

    def test_many_haiku_are_read_from_one_reply(self) -> None:
        reply = ("1. 古池や\n蛙飛び込む\n水の音。\n\n"
                 "２．静けさや\n岩にしみ入る\n蝉の声\n\n"
                 "a line alone\n\n"
                 "名もなき　影が\n握りしめ\nその先に")
        self.assertEqual(entity.haiku_lines(reply), [
            ["古池や", "蛙飛び込む", "水の音"],
            ["静けさや", "岩にしみ入る", "蝉の声"],
            ["名もなき影が", "握りしめ", "その先に"],
        ])

    def test_japanese_verse_is_a_haiku_in_true_form(self) -> None:
        mind = Replies("静かな電話を\n名もなき影が握りしめ\n開かぬ扉に問う\n\n"
                       "坂の上\n待つものがあると\n語る声\n\n"
                       "恐れは過ぎゆき\n朝に登れと\n影に告ぐ")
        verse = entity.inscribe(mind, "恐れは汝の影にすぎぬ。明日の朝、あの坂を登れ。", "ja")
        self.assertEqual(verse, "坂の上\n朝に登れと\n影に告ぐ")
        self.assertEqual(len(mind.asked), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
