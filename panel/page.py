"""
The panel itself: its size, the colours it can lay down, the margins, the
brush-hand font and its sizes, and whether words are set in columns. The rest of
panel/ is built on these.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass

from PIL import ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
# The panel's own driver dwells in lib/.
LIBDIR = os.path.join(ROOT, "lib")
if os.path.exists(LIBDIR):
    sys.path.append(LIBDIR)

# Waveshare 4inch (E): 400x600, upright, and no partial refresh.
EPD_WIDTH = 400
EPD_HEIGHT = 600

# The colours the panel can truly lay down, as the driver's palette names them:
# any other is dithered into noise.
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)

TEXT_COLOR = BLACK
BACKGROUND = WHITE
GOLD = YELLOW   # the panel knows no gold; yellow is the nearest it lays down flat

MARGIN_X = 16
MARGIN_Y = 24   # no less: a mark hung below the longest column needs a square's room
# Words across stand flush left; TEXT_ALIGN=center sets them centred as before.
ALIGN_LEFT = os.getenv("TEXT_ALIGN", "left").lower() not in ("center", "centre")
LINE_SPACING = 1.38     # multiple of font size, between horizontal lines
COLUMN_SPACING = 1.5    # multiple of font size, between vertical columns
# A blank line ("\n\n") parts two stanzas by half a line, not a whole one.
PARAGRAPH_GAP = 0.5

# Largest first: the largest at which the words still fit is the one chosen.
# Below 28px the brush's thin strokes begin to fall out of the panel.
FONT_SIZES = [46, 43, 40, 37, 35, 34, 32, 30, 28]


@dataclass(frozen=True)
class Setting:
    sizes: list[int]          # the ladder, largest first
    line_spacing: float       # multiple of font size, between horizontal lines
    column_spacing: float     # multiple of font size, between vertical columns


NORMAL = Setting(FONT_SIZES, LINE_SPACING, COLUMN_SPACING)
# The invocation, the standby and the rehearsal: near the poems' size, a little
# smaller, set a little closer, and smaller still only if they must be. Only
# screens shown with dense=True; never the Entity's words.
DENSE = Setting([40, 38, 37, 35, 34, 32, 30, 28, 26, 24, 22, 20, 18],
                line_spacing=1.3, column_spacing=1.25)


def setting_for(dense: bool, font_size: int | None = None) -> Setting:
    setting = DENSE if dense else NORMAL
    if font_size is None:
        return setting
    if font_size <= 0:
        raise ValueError("font_size must be positive")
    return Setting([font_size], setting.line_spacing, setting.column_spacing)


# A semi-cursive brush: the hand of something writing, not a machine printing.
FONT_PATH = os.getenv("FONT_PATH", os.path.join(ROOT, "assets", "fonts", "FOT-ShinGyoReiStdN-R.otf"))
# ShinGyoRei writes latin in its own strange hand (its e is near an epsilon).
LATIN_FONT_PATH = os.getenv("LATIN_FONT_PATH", FONT_PATH)

# How much the Entity may say and still stand on one screen above the floor size,
# measured on this font and geometry by `python tools/panel_check.py --budget`.
BUDGET_WORDS = 34       # latin words
BUDGET_CJK_CHARS = 95   # japanese characters

# Japanese is written in columns (縦書き), top to bottom, right to left.
# VERTICAL=always or never overrides what the words themselves decide.
VERTICAL_MODE = os.getenv("VERTICAL", "auto").lower()

# Kana and kanji: what makes a line Japanese. CJK_RE also takes shared punctuation.
JAPANESE_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]")
# Ideographs, kana and fullwidth forms: each may be parted from the next.
CJK_RE = re.compile(
    r"[　-〿぀-ヿ㐀-䶿一-鿿豈-﫿＀-￯]"
)

# What may never open a line or a column (kinsoku).
NO_LINE_START = "、。，．,.!?!?)）]｝」』》〉…・ー:;:;"

# Turned a quarter turn when written in columns, as in print.
VERTICAL_ROTATE = set("ー〜～−—–‐-—…‥（）()｛｝{}「」『』【】〔〕［］[]〈〉《》＝=：；:;")
# Set in the upper right of their square when written in columns.
VERTICAL_TOP_RIGHT = set("、。，．,.")

_font_cache: dict[tuple[int, str], ImageFont.FreeTypeFont] = {}


def font(size: int, path: str | None = None) -> ImageFont.FreeTypeFont:
    key = (size, path or FONT_PATH)
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype(key[1], size)
        except OSError as e:
            raise RuntimeError(
                f"Cannot load the display font at {key[1]} ({e}). Put "
                "FOT-ShinGyoReiStdN-R.otf in assets/fonts/, or point FONT_PATH at another "
                "face that covers both kana/kanji and latin."
            ) from e
    return _font_cache[key]


def is_vertical(text: str, forced: bool | None = None) -> bool:
    if forced is not None:
        return forced
    # In columns, when the words are mostly Japanese.
    if VERTICAL_MODE == "always":
        return True
    if VERTICAL_MODE == "never":
        return False
    return mostly_japanese(text)


def mostly_japanese(text: str) -> bool:
    stripped = "".join(text.split())
    if not stripped:
        return False
    japanese = sum(1 for ch in stripped if JAPANESE_RE.match(ch))
    return japanese >= max(4, len(stripped) * 0.3)


# Verse is kept whole only down to this size; below it, a larger hand with a line
# parted reads better than small whole lines.
UNBROKEN_MIN_SIZE = 35


def sizes(unbroken: bool, ladder: list[int]) -> list[int]:
    # A ladder wholly below UNBROKEN_MIN_SIZE (the prayer's) keeps lines whole at every size.
    if not unbroken:
        return ladder
    return [s for s in ladder if s >= UNBROKEN_MIN_SIZE] or ladder
