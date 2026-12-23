"""Tests for the screens before the Entity: standby and its buttons, the invocation
drawn anew, its aside in reverse, the size of its hand, and the rehearsal before the
prayer."""

from __future__ import annotations

import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("EPAPER_MOCK", "1")

from panel import across, columns, drawing, page, phrases
from entity import screens
from ritual import rite
from world.control import standby_action
from panel.phrases import ASIDE, BREAK


class StandbyTests(unittest.TestCase):
    def test_double_press_starts_without_changing_language(self) -> None:
        self.assertEqual(standby_action("e", "ja"), ("start", "ja"))

    def test_long_press_toggles_between_japanese_and_english(self) -> None:
        self.assertEqual(standby_action("i", "ja"), ("toggle_language", "en"))
        self.assertEqual(standby_action("p", "en"), ("toggle_language", "ja"))

    def test_unrelated_key_keeps_standby(self) -> None:
        self.assertEqual(standby_action("o", "ja"), ("wait", "ja"))

    def test_long_press_hint_uses_the_target_language(self) -> None:
        self.assertIn("Long press to switch to English.", screens.STANDBY["ja"])
        self.assertIn("長押しで日本語に切り替える。", phrases.unmarked(screens.STANDBY["en"]))

    def test_standby_orientation_is_forced_by_language(self) -> None:
        self.assertTrue(page.is_vertical(screens.STANDBY["ja"], True))
        self.assertFalse(page.is_vertical(screens.STANDBY["en"], False))


class InvocationTests(unittest.TestCase):
    def test_each_prayer_has_one_line_of_every_part(self) -> None:
        for language, parts in screens.INVOCATION_PARTS.items():
            prayer = phrases.unmarked(screens.invocation(language, random.Random(1)))
            for part in parts:
                self.assertEqual(sum(phrases.unmarked(screens.phrased(p)) in prayer for p in part), 1)

    def test_no_part_is_the_one_the_last_seeker_read(self) -> None:
        rng = random.Random(5)
        for language in screens.INVOCATION_PARTS:
            last = None
            for _ in range(30):
                screens.invocation(language, rng)
                chosen = screens._last_invocation[language]
                if last is not None:
                    self.assertTrue(all(a != b for a, b in zip(chosen, last)), (chosen, last))
                last = chosen

    def test_prayers_are_drawn_anew(self) -> None:
        rng = random.Random(9)
        self.assertGreater(len({screens.invocation("en", rng) for _ in range(20)}), 15)

    def test_every_prayer_is_near_the_length_of_the_first(self) -> None:
        # The borrowed voice needs as much to learn from each time.
        for language, parts in screens.INVOCATION_PARTS.items():
            size = len if language == "ja" else (lambda s: len(s.split()))
            first = size(phrases.unmarked(screens.PRAYERS[language]))
            shortest = size(phrases.unmarked(screens._prayed(language, [min(p, key=size) for p in parts])))
            self.assertGreaterEqual(shortest, first * 0.75, language)


class AsideTests(unittest.TestCase):
    @staticmethod
    def dark_share(image, box) -> float:
        region = image.convert("L").crop(box)
        return sum(region.histogram()[:128]) / (region.width * region.height)

    def test_the_instruction_is_white_on_a_black_block(self) -> None:
        prayer = screens.PRAYERS["en"]
        image = drawing.render_text(f"{prayer}{ASIDE}Double press {BREAK}to end the prayer",
                                    dense=True)
        plain = drawing.render_text(f"{prayer}\n\nDouble press {BREAK}to end the prayer",
                                    dense=True)
        # Below the prayer, the block is mostly ink; set plainly, mostly ground.
        foot = (0, 480, page.EPD_WIDTH, 560)
        self.assertGreater(self.dark_share(image, foot), 0.3)
        self.assertLess(self.dark_share(plain, foot), 0.2)

    def test_the_japanese_instruction_is_a_black_column(self) -> None:
        prayer = screens.PRAYERS["ja"]
        image = drawing.render_text(f"{prayer}{ASIDE}二度押しで祈りを終える", dense=True, vertical=True)
        # The aside is the last column, leftmost.
        self.assertGreater(self.dark_share(image, (0, 100, 70, 400)), 0.4)

    def test_the_band_runs_to_the_panels_edges(self) -> None:
        image = drawing.render_text(f"{screens.PRAYERS['en']}{ASIDE}Double press", dense=True)
        foot = (0, page.EPD_HEIGHT - 6, page.EPD_WIDTH, page.EPD_HEIGHT)
        self.assertGreater(self.dark_share(image, foot), 0.98)
        image = drawing.render_text(f"{screens.PRAYERS['ja']}{ASIDE}二度押しで祈りを終える",
                                    dense=True, vertical=True)
        left = (0, 0, 6, page.EPD_HEIGHT)
        self.assertGreater(self.dark_share(image, left), 0.98)

    def test_the_mark_is_never_drawn_or_measured(self) -> None:
        text, aside = phrases._apart(f"words{ASIDE}what to do")
        self.assertEqual((text, aside), ("words\n\nwhat to do", True))
        self.assertEqual(phrases._apart("words"), ("words", False))


class NoteTests(unittest.TestCase):
    dark_share = staticmethod(AsideTests.dark_share)

    def test_the_english_standby_hint_is_small_at_the_foot(self) -> None:
        image = drawing.render_text(screens.STANDBY["en"], dense=True, vertical=False)
        corner = (0, page.EPD_HEIGHT - 60, page.EPD_WIDTH, page.EPD_HEIGHT - 20)
        self.assertGreater(self.dark_share(image, corner), 0.01)   # the hint is there
        self.assertNotIn("長押し", phrases._apart(screens.STANDBY["en"])[0])   # not in the words
        _, f = across.layout(phrases._apart(screens.STANDBY["en"])[0],
                              page.LATIN_FONT_PATH, page.DENSE)
        self.assertEqual(f.size, 40)

    def test_the_japanese_standby_hint_is_a_thin_column_at_the_left(self) -> None:
        image = drawing.render_text(screens.STANDBY["ja"], dense=True, vertical=True)
        strip = (page.MARGIN_X, 60, page.MARGIN_X + phrases.NOTE_SIZE, 420)
        beside = (page.MARGIN_X + phrases.NOTE_SIZE + 4, 60, 140, 420)
        self.assertGreater(self.dark_share(image, strip), 0.03)
        self.assertLess(self.dark_share(image, beside), 0.005)

    def test_latin_words_in_a_column_are_one_run_with_their_spaces(self) -> None:
        # Each to its own squares, they stood only as far apart as the squares
        # rounded: 4 px between "to" and "English." on the Pi.
        for size in (phrases.NOTE_SIZE, 30, 40):
            f = page.font(size)
            runs = columns.column_runs("Long press to switch to English.", f)
            self.assertEqual([r for r, _ in runs], ["Long press to switch to English."])
            self.assertLessEqual(f.getlength(runs[0][0]), runs[0][1] * int(f.size))   # it fits

    def test_japanese_between_latin_runs_parts_them(self) -> None:
        f = page.font(40)
        self.assertEqual([r for r, _ in columns.column_runs("Long press で English.", f)],
                         ["Long press", "で", "English."])

    def test_the_english_standby_stands_midway_above_its_note(self) -> None:
        from PIL import ImageOps
        image = drawing.render_text(screens.STANDBY["en"], dense=True, vertical=False)
        ink = lambda box: ImageOps.invert(image.crop(box).convert("L")).getbbox()  # noqa: E731
        words, note = ink((0, 0, 400, 520)), ink((0, 520, 400, 600))
        above, between = words[1], 520 + note[1] - words[3]
        self.assertLessEqual(abs(above - between), 3)

    def test_a_column_is_centred_on_what_the_eye_sees(self) -> None:
        # The 。 at its foot fills only the corner of its square.
        f = page.font(40)
        self.assertEqual(columns._seen_cells("二度押しで祈りを始める。", f), 12 - columns.HUNG_MARK)
        self.assertEqual(columns._seen_cells("二度押しで", f), 5)

    def test_a_note_is_never_laid_out_with_the_words(self) -> None:
        self.assertEqual(phrases._noted(f"words{phrases.NOTE}a {BREAK}note"), ("words", "a note"))
        self.assertEqual(phrases._noted("words"), ("words", ""))


class HandTests(unittest.TestCase):
    def test_the_invocation_is_set_near_the_poems_size(self) -> None:
        for language in screens.INVOCATION_PARTS:
            rng = random.Random(2)
            for _ in range(5):
                text = phrases._apart(f"{screens.invocation(language, rng)}{ASIDE}Double press")[0]
                if language == "ja":
                    _, f = columns.layout_vertical(text, page.DENSE)
                else:
                    _, f = across.layout(text, page.LATIN_FONT_PATH, page.DENSE)
                self.assertGreaterEqual(f.size, 30, (language, text))

    def test_the_standby_is_large(self) -> None:
        _, f = across.layout(phrases._apart(screens.STANDBY["en"])[0],
                              page.LATIN_FONT_PATH, page.DENSE)
        self.assertGreaterEqual(f.size, 37)

    def test_a_phrase_too_wide_is_parted_between_its_words(self) -> None:
        f = page.font(40, page.LATIN_FONT_PATH)
        width = page.EPD_WIDTH - 2 * page.MARGIN_X
        room = lambda words: 1 - f.getlength(words) / width  # noqa: E731
        text = f"You who dwell past the edge of sight, {BREAK}I come."
        self.assertIsNone(phrases.wrap_phrases(text, room, 5))
        lines = phrases.wrap_phrases(text, room, 5, fine=True)
        self.assertEqual(" ".join(lines).split(), phrases.unmarked(text).split())
        self.assertTrue(all(f.getlength(l) <= width for l in lines))
        self.assertTrue(any(l.endswith("sight,") for l in lines), lines)   # at the comma


class OrderTests(unittest.TestCase):
    def test_the_rehearsal_comes_before_the_prayer(self) -> None:
        ritual = rite.Ritual.__new__(rite.Ritual)
        done: list[str] = []
        for name in ("rehearse", "draw_near", "greet", "converse", "depart", "clear"):
            setattr(ritual, name, lambda name=name: done.append(name))
        ritual.pray = lambda: done.append("pray") or True
        ritual.arrive = lambda: done.append("arrive") or True
        ritual.hold()
        self.assertEqual(done, ["rehearse", "pray", "arrive", "draw_near", "greet",
                                "converse", "depart", "clear"])

    def test_no_prayer_no_entity(self) -> None:
        ritual = rite.Ritual.__new__(rite.Ritual)
        done: list[str] = []
        for name in ("rehearse", "arrive", "draw_near", "greet", "clear"):
            setattr(ritual, name, lambda name=name: done.append(name))
        ritual.pray = lambda: done.append("pray") and False
        ritual.hold()
        self.assertEqual(done, ["rehearse", "pray", "clear"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
