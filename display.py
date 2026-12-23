"""
The panel on which the Entity writes, in a brush hand: Japanese in columns, as an
oracle is written, latin across. It is slow — every screen a full repaint of some
ten seconds — so it bears one utterance at a time and never anything else.
"""

from __future__ import annotations

import os
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.realpath(__file__))
# The panel's own driver dwells in lib/.
LIBDIR = os.path.join(HERE, "lib")
if os.path.exists(LIBDIR):
    sys.path.append(LIBDIR)

# ── The panel ─────────────────────────────────────────────────────────────────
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
FONT_PATH = os.getenv("FONT_PATH", os.path.join(HERE, "assets", "fonts", "FOT-ShinGyoReiStdN-R.otf"))
# ShinGyoRei writes latin in its own strange hand (its e is near an epsilon).
LATIN_FONT_PATH = os.getenv("LATIN_FONT_PATH", FONT_PATH)

# How much the Entity may say and still stand on one screen above the floor size,
# measured on this font and geometry by `python tools/panel_check.py --budget`.
BUDGET_WORDS = 34       # latin words
BUDGET_CJK_CHARS = 95   # japanese characters

# The panel hangs upside down; ROTATE=0 sets it upright. screen.png is always upright.
PANEL_ROTATION = int(os.getenv("ROTATE", "180"))

# The panel's frame clock: 7 the fastest, 4 the slowest of the fast, 8 as the makers
# ship it. What is gained in time is paid in depth of colour (see the driver).
PANEL_SPEED = int(os.getenv("PANEL_SPEED", "7"))
# The same for the screens before the Entity arrives (still=True), which are set small:
# a slower clock gives their thin strokes more of the ink, should they need it.
PANEL_SPEED_STILL = int(os.getenv("PANEL_SPEED_STILL", "7"))
for _name, _speed in (("PANEL_SPEED", PANEL_SPEED), ("PANEL_SPEED_STILL", PANEL_SPEED_STILL)):
    if _speed not in range(3, 9):
        raise ValueError(f"{_name} is {_speed}: it must be 3 to 8")

# A quick screen is a repaint cut short this many ms in: the words stand in about a
# second, in black and yellow alone, for no other ink has had time to form. 0: none.
# 200, 350 and 500 read clean at PANEL_SPEED=7; at 750 the ground is a muddy blue,
# even after a whole repaint. A slower clock reaches each colour later.
PANEL_QUICK = int(os.getenv("PANEL_QUICK", "0"))
if PANEL_QUICK and PANEL_QUICK not in range(100, 1001):
    raise ValueError(f"PANEL_QUICK is {PANEL_QUICK}: it must be 0, or 100 to 1000")
# A repaint cut short is not balanced: some charge stays on every pixel. Each quick
# screen turns the colours of the last, which undoes most of it in the ground, and
# after this many the next is painted whole.
QUICK_RUN = 3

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


# ── Writing across ────────────────────────────────────────────────────────────


def tokens(text: str) -> list[str]:
    # The smallest pieces a line may part between: a latin word whole, each
    # Japanese character alone. " " may part; "\n" must; two "\n" part stanzas.
    out: list[str] = []
    buf = ""
    for ch in text:
        if ch == "\n":
            if buf:
                out.append(buf)
                buf = ""
            out.append("\n")
        elif ch.isspace():
            if buf:
                out.append(buf)
                buf = ""
            out.append(" ")
        elif CJK_RE.match(ch):
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
        else:
            buf += ch
    if buf:
        out.append(buf)
    return out


def _hang(tok: str, f: ImageFont.FreeTypeFont, max_width: int) -> float:
    # Closing punctuation never opens a line: it may hang past the margin instead
    # (burasage), the overhang shared by both margins.
    return min(f.size, EPD_WIDTH - 8 - max_width) if tok in NO_LINE_START else 0


def _draws_back(lines: list[str], cur: str, tok: str, f: ImageFont.FreeTypeFont, limit: float) -> bool:
    # Closing punctuation pushed down alone is drawn back up, if the line above can bear it.
    return not cur and bool(lines) and tok in NO_LINE_START and f.getlength(lines[-1] + tok) <= limit


def _overruns(cur: str, tok: str, f: ImageFont.FreeTypeFont, limit: float) -> bool:
    # Whether tok would carry a line with words in it past its breadth.
    return bool(cur.strip()) and f.getlength((cur + tok).rstrip()) > limit


def wrap(text: str, f: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    # Lines filled one by one until the next piece would overrun the breadth.
    lines: list[str] = []
    cur = ""
    for tok in tokens(text):
        limit = max_width + _hang(tok, f, max_width)
        if tok == "\n":
            lines.append(cur.rstrip())
            cur = ""
        elif tok == " ":
            cur += " " if cur else ""
        elif _draws_back(lines, cur, tok, f, limit):
            lines[-1] += tok
        elif _overruns(cur, tok, f, limit):
            lines.append(cur.rstrip())
            cur = tok
        else:
            cur += tok
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


# ── Phrases ───────────────────────────────────────────────────────────────────
# Words written with BREAK in them (the invocation, the prayer) are parted only where
# it stands, never within a word or a phrase. Any other words are filled line by line,
# as wrap() and wrap_vertical() do.
BREAK = "\u200b"

# How ill it is to end a line here, beside a line left a third empty (1).
ILL_AT_SENTENCE, ILL_AT_COMMA, ILL_AT_PHRASE = 0.0, 0.3, 1.0
ILL_IN_PHRASE = 2.5   # between two words of one phrase, when it cannot stand whole
WHOLE_STEPS = 2       # how far down the ladder a hand may go to keep phrases whole
ILL_WITHIN = 1.0   # a sentence begun part-way along a line


def unmarked(text: str) -> str:
    return text.replace(BREAK, "")


# Between a screen's words and its aside: the last paragraph, set in reverse on a
# band of the ink's colour that runs to the panel's edges (across the foot, or
# down the left of columns), so it is seen as what is to be done and never read
# aloud as part of the prayer.
ASIDE = "\u2063"
ASIDE_PAD = 0.25   # the band's margin before the aside's words, a share of the font size

# Between a screen's words and its note: a small line in the corner where the
# reading ends (the foot, flush left; or a thin column at the left, from the
# columns' top line), apart from the words, as the language hint on the standby.
NOTE = "\u2064"
NOTE_SIZE = 22


def _noted(text: str) -> tuple[str, str]:
    # The words, and the note after NOTE ("" if none).
    if NOTE not in text:
        return text, ""
    words, note = text.split(NOTE, 1)
    return words.rstrip(), unmarked(note).strip()


def _apart(text: str) -> tuple[str, bool]:
    # The text as it is laid out, the aside its last paragraph; whether it has one.
    text = _noted(text)[0]
    if ASIDE not in text:
        return text, False
    body, aside = text.split(ASIDE, 1)
    return f"{body.rstrip()}\n\n{aside.strip()}", True


def _aside_from(units: list[str]) -> int:
    # Where the aside begins among the lines (or columns): after the last gap.
    for i in range(len(units) - 1, -1, -1):
        if not units[i].strip():
            return i + 1
    return len(units)


def _ill(phrase: str) -> float:
    end = phrase.rstrip()[-1:]
    if end in "。！？.!?":
        return ILL_AT_SENTENCE
    if end in "、，,:;：；":
        return ILL_AT_COMMA
    return ILL_AT_PHRASE


def _pieces(line: str, fine: bool = False) -> list[tuple[str, float]]:
    # (what must stay whole, how ill it is to end a line after it). fine: each
    # latin word, for phrases too wide for a line in a large hand; a phrase's own
    # end, or a comma within it, is still where a line had best end.
    if not fine:
        return [(phrase, _ill(phrase)) for phrase in line.split(BREAK)]
    out: list[tuple[str, float]] = []
    for phrase in line.split(BREAK):
        lead = phrase[: len(phrase) - len(phrase.lstrip())]
        if lead and out:
            out[-1] = (out[-1][0] + lead, out[-1][1])
        words = re.findall(r"\S+\s*", phrase)
        if not words:
            continue
        for word in words[:-1]:
            ill = _ill(word)
            out.append((word, ill if ill < ILL_AT_PHRASE else ILL_IN_PHRASE))
        out.append((words[-1], _ill(phrase)))
    return out


def _set_phrases(
    pieces: list[tuple[str, float]], room: Callable[[str], float], most: int
) -> list[str] | None:
    """
    The pieces set in at most that many lines, in the least ill way: lines evenly
    full, ended where the sense ends. None if they cannot be. room gives what share of
    a line is left empty by words (below 0: they do not fit).
    """
    # best[n][i]: the first i pieces in n lines, as (how ill, where the last begins)
    best: list[dict[int, tuple[float, int]]] = [{0: (0.0, 0)}]
    for n in range(1, most + 1):
        row: dict[int, tuple[float, int]] = {}
        for start, (ill, _) in best[n - 1].items():
            for end in range(start + 1, len(pieces) + 1):
                empty = room("".join(p for p, _ in pieces[start:end]).rstrip())
                if empty < 0:
                    break
                last = end == len(pieces)
                # The last line may be short, so long as it is no mere leftover.
                within = sum(ILL_WITHIN for _, at in pieces[start:end - 1] if at == ILL_AT_SENTENCE)
                cost = ill + within + ((max(0.0, empty - 0.6) * 5) ** 2 if last
                              else (empty * 2.5) ** 2 + pieces[end - 1][1])
                if end not in row or cost < row[end][0]:
                    row[end] = (cost, start)
        best.append(row)
    done = [(row[len(pieces)][0], n) for n, row in enumerate(best) if len(pieces) in row]
    if not done:
        return None
    _, n = min(done)
    lines, end = [], len(pieces)
    for k in range(n, 0, -1):
        start = best[k][end][1]
        lines.append("".join(p for p, _ in pieces[start:end]).rstrip())
        end = start
    return lines[::-1]


def wrap_phrases(
    text: str, room: Callable[[str], float], most: int, fine: bool = False
) -> list[str] | None:
    # Marked text in at most that many lines (or columns), the gaps between stanzas
    # kept as empty ones. None if it cannot stand whole.
    paragraphs = text.split("\n")
    words = [p for p in paragraphs if p.strip()]

    def fewest(p: str) -> int | None:
        for n in range(1, most + 1):
            if _set_phrases(_pieces(p, fine), room, n) is not None:
                return n
        return None

    need = [fewest(p) for p in words]
    if None in need or sum(need) > most:
        return None
    # What is left over may be used by the longest, which has most to gain by it.
    need[need.index(max(need))] += most - sum(need)
    out: list[str] = []
    for p in paragraphs:
        out += _set_phrases(_pieces(p, fine), room, need.pop(0)) if p.strip() else [""]
    return out


def extent(units: list[str], pitch: int) -> int:
    # How deep the lines (or columns) reach: a pitch each, half for a stanza's gap.
    gaps = sum(1 for u in units if not u.strip())
    return int((len(units) - gaps) * pitch + gaps * pitch * PARAGRAPH_GAP)


def hard_lines(text: str) -> int:
    # The lines the words ask for themselves, the gaps between stanzas included.
    return text.count("\n") + 1


# Verse is kept whole only down to this size; below it, a larger hand with a line
# parted reads better than small whole lines.
UNBROKEN_MIN_SIZE = 35


def unbroken_passes(text: str) -> tuple[bool, ...]:
    # Verse is first fitted with every line whole; prose never is.
    return (True, False) if hard_lines(text) > 1 else (False,)


def sizes(unbroken: bool, ladder: list[int]) -> list[int]:
    # A ladder wholly below UNBROKEN_MIN_SIZE (the prayer's) keeps lines whole at every size.
    if not unbroken:
        return ladder
    return [s for s in ladder if s >= UNBROKEN_MIN_SIZE] or ladder


def layout(
    text: str, path: str | None = None, setting: Setting = NORMAL
) -> tuple[list[str], ImageFont.FreeTypeFont]:
    """
    The largest hand in which the words fit one screen, and the lines they make.
    Verse is first tried where none of its lines must part. If even the smallest
    overflows, the words are cut back to the last whole sentence that fits.
    """
    avail_w = EPD_WIDTH - 2 * MARGIN_X
    avail_h = EPD_HEIGHT - 2 * MARGIN_Y

    if BREAK in text:
        # Each phrase whole, for what is read aloud reads best parted at its
        # pauses, if it can be in this hand or one a little smaller (WHOLE_STEPS
        # down the ladder); if not, parted between its words in this hand.
        gaps = text.count("\n\n") * PARAGRAPH_GAP
        set_at: dict[tuple[int, bool], list[str] | None] = {}

        def set_in(size: int, fine: bool) -> list[str] | None:
            if (size, fine) not in set_at:
                f = font(size, path)
                set_at[size, fine] = wrap_phrases(
                    text, lambda words: 1 - f.getlength(words) / avail_w,
                    int(avail_h / int(size * setting.line_spacing) - gaps), fine)
            return set_at[size, fine]

        ladder = setting.sizes
        for i, size in enumerate(ladder):
            lines = set_in(size, False)
            if lines is None and not any(set_in(s, False) for s in ladder[i + 1:i + 1 + WHOLE_STEPS]):
                lines = set_in(size, True)
            if lines is not None:
                return lines, font(size, path)
        text = unmarked(text)

    for unbroken in unbroken_passes(text):
        for size in sizes(unbroken, setting.sizes):
            f = font(size, path)
            lines = wrap(text, f, avail_w)
            if extent(lines, int(size * setting.line_spacing)) <= avail_h and (
                not unbroken or len(lines) == hard_lines(text)
            ):
                return lines, f

    # Too much to stand: cut back to what the smallest hand can hold.
    size = setting.sizes[-1]
    f = font(size, path)
    max_lines = max(1, avail_h // int(size * setting.line_spacing))
    lines = wrap(text, f, avail_w)
    kept = len(" ".join(lines[:max_lines]))
    trimmed = trim_to_sentence(text, kept)
    return wrap(trimmed, f, avail_w)[:max_lines], f


# ── Writing in columns (縦書き) ───────────────────────────────────────────────


def vertical_tokens(text: str, f: ImageFont.FreeTypeFont) -> list[tuple[str, int]]:
    # (piece, cells): a Japanese character fills one square; a latin word is
    # laid on its side, whole, across as many squares as it needs, with room for
    # the space after it, so latin words in a row, drawn as one run (column_runs),
    # never overrun their squares.
    cell = int(f.size)
    space = f.getlength(" ")
    out: list[tuple[str, int]] = []
    buf = ""

    def flush(trail: bool) -> None:
        nonlocal buf
        if buf:
            room = f.getlength(buf) + (space if trail else 0)
            out.append((buf, max(1, -(-int(room) // cell))))
            buf = ""

    for ch in text:
        if ch == "\n":
            flush(False)
            out.append(("\n", 0))
        elif ch.isspace():
            flush(True)
            out.append((" ", 0))
        elif CJK_RE.match(ch):
            flush(False)
            out.append((ch, 1))
        else:
            buf += ch
    flush(False)
    return out


def _close_column(columns: list[str], cur: str) -> None:
    # A line's end closes the column; an empty one is the gap between stanzas.
    if cur.strip():
        columns.append(cur)
    elif columns and columns[-1]:
        columns.append("")


def _takes_space(cur: str) -> bool:
    # A space never opens a column, and between kana it would be a gap the Entity
    # did not mean.
    return bool(cur) and not CJK_RE.match(cur[-1])


def wrap_vertical(text: str, f: ImageFont.FreeTypeFont, per_column: int) -> list[str]:
    # Columns filled one by one, top to bottom, in the order they are read: the
    # first stands rightmost. As across, so down: closing punctuation hangs below
    # the column's foot, and is never left to open one.
    columns: list[str] = []
    cur = ""
    used = 0
    for tok, cells in vertical_tokens(text, f):
        hang = int(tok in NO_LINE_START)
        if tok == "\n":
            _close_column(columns, cur)
            cur, used = "", 0
        elif tok == " ":
            spaced = _takes_space(cur)
            cur += " " * spaced
            used += spaced
        elif hang and not cur and columns:
            columns[-1] += tok   # drawn back up to the column above
        elif cur and used + cells > per_column + hang:
            columns.append(cur)
            cur, used = tok, cells
        else:
            cur += tok
            used += cells
    if cur.strip():
        columns.append(cur)
    return columns


def layout_vertical(
    text: str, setting: Setting = NORMAL
) -> tuple[list[str], ImageFont.FreeTypeFont]:
    # As layout(), but columns across the panel rather than lines down it.
    avail_w = EPD_WIDTH - 2 * MARGIN_X
    avail_h = EPD_HEIGHT - 2 * MARGIN_Y

    if BREAK in text:
        for size in setting.sizes:
            f = font(size)
            per_column = max(1, avail_h // size)

            def room(words: str) -> float:
                # A closing mark may hang below the foot.
                cells = sum(c for _, c in vertical_tokens(words, f))
                return (per_column - cells + (words[-1] in NO_LINE_START)) / per_column

            gaps = text.count("\n\n") * PARAGRAPH_GAP
            columns = wrap_phrases(text, room,
                                   int(avail_w / int(size * setting.column_spacing) - gaps))
            if columns is not None:
                return columns, f
        text = unmarked(text)

    for unbroken in unbroken_passes(text):
        for size in sizes(unbroken, setting.sizes):
            f = font(size)
            per_column = max(1, avail_h // size)
            columns = wrap_vertical(text, f, per_column)
            if extent(columns, int(size * setting.column_spacing)) <= avail_w and (
                not unbroken or len(columns) == hard_lines(text)
            ):
                return columns, f

    size = setting.sizes[-1]
    f = font(size)
    per_column = max(1, avail_h // size)
    max_columns = max(1, avail_w // int(size * setting.column_spacing))
    columns = wrap_vertical(text, f, per_column)
    kept = len("".join(columns[:max_columns]))
    trimmed = trim_to_sentence(text, kept)
    return wrap_vertical(trimmed, f, per_column)[:max_columns], f


def draw_vertical_glyph(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    token: str,
    f: ImageFont.FreeTypeFont,
    center_x: float,
    cell_top: float,
    cell: int,
    cells: int,
    color: tuple[int, int, int],
) -> None:
    # One square of a column: upright, set in its corner, or laid on its side.
    if token in VERTICAL_TOP_RIGHT:
        x0, y0, x1, y1 = f.getbbox(token)
        inset = cell * 0.08
        px = center_x + cell / 2 - inset - x1
        py = cell_top + inset - y0
        draw.text((px, py), token, font=f, fill=color)
        return

    if len(token) == 1 and token in VERTICAL_ROTATE:
        box = cell * 2
        mask = Image.new("L", (box, box), 0)
        ImageDraw.Draw(mask).text((box / 2, box / 2), token, font=f, fill=255, anchor="mm")
        mask = mask.rotate(-90, resample=Image.BICUBIC)
        image.paste(color, (int(center_x - box / 2), int(cell_top + cell / 2 - box / 2)), mask)
        return

    if len(token) > 1 or not CJK_RE.match(token):
        # A latin word on its side, read top to bottom, centred in its squares.
        width = int(f.getlength(token)) + 4
        height = int(f.size * 1.4)
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).text((width / 2, height / 2), token, font=f, fill=255, anchor="mm")
        mask = mask.rotate(-90, expand=True, resample=Image.BICUBIC)
        image.paste(
            color,
            (
                int(center_x - mask.width / 2),
                int(cell_top + (cells * cell - mask.height) / 2),
            ),
            mask,
        )
        return

    draw.text((center_x, cell_top), token, font=f, fill=color, anchor="ma")


def column_cells(column: str, f: ImageFont.FreeTypeFont) -> list[tuple[str, int]]:
    return [(tok, cells) for tok, cells in vertical_tokens(column, f) if cells]


def column_runs(column: str, f: ImageFont.FreeTypeFont) -> list[tuple[str, int]]:
    """
    A column's pieces as they are drawn: latin words in a row, and the spaces
    between them, laid on their side as one run across all their squares, so they
    stand as far apart as words in a line do. Drawn a word to its own squares,
    they stood only as far apart as the squares happened to round: on the Pi's
    Pillow (11.1), which measures a little narrower, "to English" ran together.
    """
    runs: list[list] = []   # [piece, cells, latin]
    for tok, cells in vertical_tokens(column, f):
        if tok == " ":
            if runs and runs[-1][2]:
                runs[-1][0] += " "
            continue
        if not cells:
            continue
        latin = len(tok) > 1 or not CJK_RE.match(tok)
        if latin and runs and runs[-1][2] and runs[-1][0].endswith(" "):
            runs[-1][0] += tok
            runs[-1][1] += cells
        else:
            runs.append([tok, cells, latin])
    return [(piece.rstrip() if latin else piece, cells) for piece, cells, latin in runs]


# Of the last square, what a closing mark set in its upper corner leaves empty.
HUNG_MARK = 0.6


def _seen_cells(column: str, f: ImageFont.FreeTypeFont) -> float:
    # How many squares down the eye sees a column go: a 。 or 、 at its foot, set
    # in the corner of its square, fills little of it, and counted whole it left
    # the column standing high.
    cells = column_cells(column, f)
    seen = float(sum(c for _, c in cells))
    if cells and cells[-1][0] in VERTICAL_TOP_RIGHT:
        seen -= HUNG_MARK
    return seen


def render_vertical(
    text: str,
    color: tuple[int, int, int],
    background: tuple[int, int, int] = BACKGROUND,
    setting: Setting = NORMAL,
    aside: bool = False,
    note: str = "",
) -> Image.Image:
    image = Image.new("RGB", (EPD_WIDTH, EPD_HEIGHT), background)
    columns, f = layout_vertical(text, setting)
    if not columns:
        return image

    draw = ImageDraw.Draw(image)
    cell = int(f.size)
    col_w = int(f.size * setting.column_spacing)

    # The columns stand centred together, running right to left, all from one top
    # line, centred from top to foot as far as the eye sees them go.
    block_w = extent(columns, col_w)
    right_edge = (EPD_WIDTH + block_w) / 2
    longest = max(_seen_cells(col, f) for col in columns)
    top = (EPD_HEIGHT - longest * cell) / 2
    start = _aside_from(columns) if aside else len(columns)
    pad = int(cell * ASIDE_PAD)

    # Where each column stands, so the aside's band is laid before any of it is drawn.
    placed = _placed(columns, right_edge, col_w)
    if start < len(columns):
        # The band: from the panel's left edge to just past the aside, top to foot.
        inner = max(center_x for center_x, column in placed[start:] if column) + cell / 2 + pad
        draw.rectangle((0, 0, inner, EPD_HEIGHT), fill=color)
    for index, (center_x, column) in enumerate(placed):
        if not column:
            continue
        ink = background if index >= start else color
        y = top
        for token, cells in column_runs(column, f):
            draw_vertical_glyph(image, draw, token, f, center_x, y, cell, cells, ink)
            y += cells * cell
    if note:
        first = next((c for _, c in placed if c), "")[:1]
        _draw_note(image, draw, note, f, first, top, color)
    return image


def _placed(columns: list[str], right_edge: float, col_w: int) -> list[tuple[float, str]]:
    # Each column's centre, right to left; a blank column is a paragraph's gap,
    # placed with no words.
    placed: list[tuple[float, str]] = []
    x = right_edge
    for column in columns:
        if not column.strip():
            x -= col_w * PARAGRAPH_GAP
            placed.append((x, ""))
            continue
        placed.append((x - col_w / 2, column))
        x -= col_w
    return placed


def _draw_note(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    note: str,
    f: ImageFont.FreeTypeFont,
    first: str,
    top: float,
    color: tuple[int, int, int],
) -> None:
    # A thin column at the far left, its first letter on the columns' own top line:
    # a latin run is centred in its squares, so it is drawn up by the room that
    # centring would leave before it. first: the first column's first character.
    small = font(NOTE_SIZE)
    runs = column_runs(note, small)
    # Level with the ink of the first column's first character, not its square.
    y = top + (f.getbbox(first, anchor="ma")[1] if CJK_RE.match(first) else 0)
    if runs and (len(runs[0][0]) > 1 or not CJK_RE.match(runs[0][0])):
        y -= (runs[0][1] * NOTE_SIZE - small.getlength(runs[0][0]) - 4) / 2
    for token, cells in runs:
        draw_vertical_glyph(image, draw, token, small, MARGIN_X + NOTE_SIZE / 2, y,
                            NOTE_SIZE, cells, color)
        y += cells * NOTE_SIZE


# ── Drawing ───────────────────────────────────────────────────────────────────


def trim_to_sentence(text: str, keep: int) -> str:
    # The last whole sentence within keep: the panel never bears a severed clause.
    cut = text[:keep]
    for mark in ("。", ". ", "! ", "? ", "！", "？", ".", "!", "?"):
        idx = cut.rfind(mark)
        if idx > keep // 3:
            return cut[: idx + len(mark)].strip()
    return cut.rstrip() + "..."


def too_wide(text: str) -> list[str]:
    # The lines of verse that could not stand whole even at UNBROKEN_MIN_SIZE.
    vertical = is_vertical(text)
    f = font(UNBROKEN_MIN_SIZE, None if vertical else LATIN_FONT_PATH)
    if not vertical:
        width = EPD_WIDTH - 2 * MARGIN_X
        return [line for line in text.splitlines() if f.getlength(line) > width]
    per_column = (EPD_HEIGHT - 2 * MARGIN_Y) // UNBROKEN_MIN_SIZE
    return [
        line for line in text.splitlines()
        if sum(c for _, c in vertical_tokens(line, f))
        > per_column + (1 if line and line[-1] in NO_LINE_START else 0)
    ]


def parted(line: str) -> list[str]:
    """
    A line of verse too wide to stand whole, parted into the fewest lines that do
    at UNBROKEN_MIN_SIZE: as even in width as they can be, and parted after a
    comma or a stop where one falls, so no word is left hanging alone.
    """
    f = font(UNBROKEN_MIN_SIZE, LATIN_FONT_PATH)
    width = EPD_WIDTH - 2 * MARGIN_X
    words = line.split()
    if f.getlength(line) <= width or len(words) < 2:
        return [line]
    parting = _Parting(words, f, width)
    for count in range(max(2, parting.fewest[0]), len(words) + 1):
        best = parting.evenest(count)
        if best is not None:
            return best
    return words


class _Parting:
    """
    The search behind parted. Of every way to part words into count lines that fit,
    the one of least cost (the widest line less the narrowest, less a pause for
    each line ending at a comma or a stop), the first in order where costs tie.
    Every way was once tried: a long line took minutes. Only ways that can still
    fit, and can still cost less than the best yet, are followed now, to the same
    answer.
    """

    # Two costs nearer than this are one; it only absorbs the rounding of floats.
    ROUNDING = 1e-9

    def __init__(self, words: list[str], f: ImageFont.FreeTypeFont, width: int) -> None:
        self.words, self.f, self.width = words, f, width
        # What a part ending at a comma or a stop is worth, in width: flush left, the
        # breath counts for more than the evenness of the lines.
        self.pause = f.getlength("abcdefghij")
        self._widths: dict[tuple[int, int], float] = {}
        self.fewest = self._fewest()
        # From each word on, the words but the last that end at a breath: where a
        # line still to come, but the last, may end at one.
        self.breaths_left = [0] * (len(words) + 1)
        for i in range(len(words) - 2, -1, -1):
            self.breaths_left[i] = self.breaths_left[i + 1] + (words[i][-1] in ",.!?")
        self._reached: dict[tuple[int, int], list[tuple[float, float, int]]] = {}
        self.best: list[str] | None = None
        self.best_cost: float | None = None

    def width_of(self, start: int, end: int) -> float:
        if (start, end) not in self._widths:
            self._widths[start, end] = self.f.getlength(" ".join(self.words[start:end]))
        return self._widths[start, end]

    def _fewest(self) -> list[int]:
        # The fewest lines that fit from each word to the last; one more than there
        # are words if none can (a word too wide to stand alone). A line only widens
        # as words are added to it, so none is measured past the first too wide:
        # measuring every line, as long as the whole, took seconds.
        n = len(self.words)
        fewest = [n + 1] * n + [0]
        for start in range(n - 1, -1, -1):
            for end in range(start + 1, n + 1):
                if self.width_of(start, end) > self.width:
                    break
                fewest[start] = min(fewest[start], fewest[end] + 1)
        return fewest

    def evenest(self, count: int) -> list[str] | None:
        # The best way into count lines; None if no way fits.
        self.best, self.best_cost = None, None
        self._reached = {}
        self._follow(0, count, [], None, None, 0)
        return self.best

    def _follow(self, start: int, left: int, ends: list[int], high: float | None,
                low: float | None, breaths: int) -> None:
        # The lines so far end at ends, and left more begin at start: the last of
        # them takes every word that remains. Ends are tried in ascending order, as
        # the ways were once listed, so the first of equal cost still wins.
        if high is not None and low is not None and self._outdone(start, left, high, low, breaths):
            return
        if left == 1:
            self._weigh(ends)
            return
        for end in range(start + 1, len(self.words) - left + 2):
            w = self.width_of(start, end)
            if w > self.width:
                break   # and so is every longer line from start
            if self.fewest[end] > left - 1:
                continue
            ends.append(end)
            top = w if high is None else max(high, w)
            bottom = w if low is None else min(low, w)
            took = breaths + (self.words[end - 1][-1] in ",.!?")
            # The spread only widens as lines are added, and of the lines still to
            # come, only those but the last may end at a breath, where one is left.
            least = top - bottom - self.pause * (took + min(left - 2, self.breaths_left[end]))
            if self.best_cost is None or least <= self.best_cost + self.ROUNDING:
                self._follow(end, left - 1, ends, top, bottom, took)
            ends.pop()

    def _outdone(self, start: int, left: int, high: float, low: float, breaths: int) -> bool:
        # Whether a way already followed reached start with as many lines to come,
        # its lines no wider and no narrower, and as many breaths: whatever follows,
        # this way costs no less than that one did, so it cannot be the first best.
        reached = self._reached.setdefault((start, left), [])
        if any(h <= high and l >= low and b >= breaths for h, l, b in reached):
            return True
        reached.append((high, low, breaths))
        return False

    def _weigh(self, ends: list[int]) -> None:
        # One whole way, weighed as every way once was.
        n = len(self.words)
        bounds = list(zip((0, *ends), (*ends, n)))
        widths = [self.width_of(a, b) for a, b in bounds]
        if max(widths) > self.width:
            return
        parts = [" ".join(self.words[a:b]) for a, b in bounds]
        cost = max(widths) - min(widths) - self.pause * sum(p[-1] in ",.!?" for p in parts[:-1])
        if self.best_cost is None or cost < self.best_cost:
            self.best, self.best_cost = parts, cost


def fits(text: str) -> bool:
    # Whether all of the words stand on one screen, at any size, with nothing cut.
    if is_vertical(text):
        units, _ = layout_vertical(text)
        shown = "".join(units)
    else:
        units, _ = layout(text, LATIN_FONT_PATH)
        shown = " ".join(units)
    return "".join(shown.split()) == "".join(text.split())


def render_text(
    text: str,
    color: tuple[int, int, int] = TEXT_COLOR,
    background: tuple[int, int, int] = BACKGROUND,
    dense: bool = False,
    vertical: bool | None = None,
    font_size: int | None = None,
) -> Image.Image:
    # The words alone, and nothing else: no header, no rule, no footer. Set across,
    # they stand flush to the left margin as a poem is printed, the block centred
    # from top to bottom; Japanese is set in columns, and centred there. An aside
    # (after ASIDE) is set last, in reverse on a band; a note (after NOTE), small
    # in the corner.
    setting = setting_for(dense, font_size)
    if not text.strip():
        return Image.new("RGB", (EPD_WIDTH, EPD_HEIGHT), background)
    note = _noted(text)[1]
    text, aside = _apart(text)
    use_vertical = is_vertical(text, vertical)
    if use_vertical:
        return render_vertical(text, color, background, setting, aside, note)

    image = Image.new("RGB", (EPD_WIDTH, EPD_HEIGHT), background)
    lines, f = layout(text, LATIN_FONT_PATH, setting)
    draw = ImageDraw.Draw(image)
    line_h = int(f.size * setting.line_spacing)
    start = _aside_from(lines) if aside else len(lines)
    placed: list[tuple[float, float, str]] = []
    y = 0.0
    for line in lines:
        if not line.strip():
            y += line_h * PARAGRAPH_GAP
            placed.append((0, y, ""))
            continue
        x = MARGIN_X if ALIGN_LEFT else (EPD_WIDTH - f.getlength(line)) / 2
        placed.append((x, y, line))
        y += line_h

    note_lines: list[str] = []
    if note:
        # Small, at the foot, flush left, its last line on the bottom margin.
        small = font(NOTE_SIZE, LATIN_FONT_PATH)
        note_lines = wrap(note, small, EPD_WIDTH - 2 * MARGIN_X)
        note_h = int(NOTE_SIZE * LINE_SPACING)
        note_y = EPD_HEIGHT - MARGIN_Y - small.getbbox("Ag")[3] - note_h * (len(note_lines) - 1)
    # Centred from top to foot by the ink itself, not by the lines' boxes; above a
    # note, in the room between the top and the note, as a page above its footnote.
    inked = [draw.textbbox((x, y), line, font=f) for x, y, line in placed if line]
    ink_top, ink_bottom = min(b[1] for b in inked), max(b[3] for b in inked)
    room = draw.textbbox((MARGIN_X, note_y), note_lines[0], font=small)[1] if note_lines else EPD_HEIGHT
    shift = (room - (ink_bottom - ink_top)) / 2 - ink_top
    placed = [(x, y + shift, line) for x, y, line in placed]

    if start < len(lines):
        # The band: from just above the aside to the foot, edge to edge.
        tops = [draw.textbbox((x, y), line, font=f)[1] for x, y, line in placed[start:] if line]
        draw.rectangle((0, min(tops) - int(f.size * ASIDE_PAD), EPD_WIDTH, EPD_HEIGHT),
                       fill=color)
    for index, (x, y, line) in enumerate(placed):
        if line:
            draw.text((x, y), line, font=f, fill=background if index >= start else color)
    for line in note_lines:
        draw.text((MARGIN_X, note_y), line, font=small, fill=color)
        note_y += note_h
    return image


# The driver waits 2 s after sleep. Not all of it can be spared: gpiozero hears the
# busy pin fall up to ~300 ms after sleep, and raises if the pins are already closed.
# What is left is waited out in the background, for the words already stand.
SLEEP_SETTLE_MS = 500    # the driver's: 2000; 300 measured clean, 100 not


class Display:
    """
    The panel, or where there is none (off the Pi, or EPAPER_MOCK=1), screen.png
    and the terminal. Between screens the panel sleeps deeply, as its makers ask:
    it must not rest at the voltage of a repaint.
    """

    def __init__(self, mock: bool | None = None, clear_on_exit: bool = False) -> None:
        self.clear_on_exit = clear_on_exit
        self.ended = False              # cleared for good: nothing is painted after
        self.mock = mock if mock is not None else os.getenv("EPAPER_MOCK") == "1"
        self.epd = None
        self.quick_run = 0              # quick screens since the last whole one
        self.turned = False             # whether the last quick one was white on black
        self.lock = threading.RLock()   # held by the screen being painted
        self.sleeping: threading.Thread | None = None
        if not self.mock:
            try:
                from waveshare_epd import epd4in0e

                self.epd = epd4in0e.EPD(PANEL_SPEED)
            except Exception as e:
                print(f"  [no panel is here ({e}) — the words go to screen.png]")
                self.mock = True

    def show(
        self,
        text: str,
        color: tuple[int, int, int] = TEXT_COLOR,
        background: tuple[int, int, int] = BACKGROUND,
        dense: bool = False,
        quick: bool = False,
        still: bool = False,
        vertical: bool | None = None,
        font_size: int | None = None,
    ) -> None:
        # One screen, waited for to the end: nothing is heard while words still appear.
        # still: at its own clock (PANEL_SPEED_STILL). quick: in black and yellow, cut short, where PANEL_QUICK allows it.
        with self.lock:
            quick = quick and PANEL_QUICK > 0 and self.quick_run < QUICK_RUN
            if quick:
                self.turned = not self.turned
                color, background = (WHITE, BLACK) if self.turned else (BLACK, WHITE)
            image = render_text(text, color, background, dense, vertical, font_size)
            if self.mock:
                self._show_mock(image, text, dense, vertical, font_size)
                return
            self.paint(image, PANEL_QUICK if quick else 0, PANEL_SPEED_STILL if still else PANEL_SPEED)

    def paint(self, image: Image.Image, cut_ms: int = 0, speed: int = PANEL_SPEED) -> None:
        # Any image of the panel's size, to the panel itself; cut short if cut_ms.
        with self.lock:
            if self.ended:
                return
            started = time.monotonic()
            self._await_sleep()
            if PANEL_ROTATION:
                image = image.rotate(PANEL_ROTATION, expand=True)
            buffer = self.epd.getbuffer(image)
            try:
                self.epd.frame_rate = speed     # set by init
                self.epd.init()
                if cut_ms:
                    self.quick_run += 1     # counted even if it fails part-way
                    self.epd.display_cut(buffer, cut_ms)
                else:
                    self.epd.display(buffer)
                    self.quick_run = 0
            finally:
                # Even a repaint that failed must not leave the panel at its voltage.
                self.sleeping = threading.Thread(target=self._sleep)
                self.sleeping.start()
            print(f"  [written in {time.monotonic() - started:.1f}s]")

    def _sleep(self) -> None:
        # The driver's sleep, with less waiting. The power is cut whatever happens.
        from waveshare_epd import epdconfig

        try:
            self.epd.send_command(0x07)   # DEEP_SLEEP
            self.epd.send_data(0xA5)
            epdconfig.delay_ms(SLEEP_SETTLE_MS)
        finally:
            epdconfig.module_exit()

    def _await_sleep(self) -> None:
        if self.sleeping is not None:
            self.sleeping.join()
            self.sleeping = None

    def clear(self) -> None:
        # The panel left white, after any screen still being drawn, and for good: a
        # screen begun in the background and forgotten must not come after.
        blank = Image.new("RGB", (EPD_WIDTH, EPD_HEIGHT), WHITE)
        with self.lock:
            if self.mock:
                blank.save("screen.png")
            else:
                self.paint(blank)
            self.ended = True

    def close(self) -> None:
        # The pins released; safe even if the panel was never woken.
        if self.mock or self.epd is None:
            return
        try:
            from waveshare_epd import epdconfig

            self._await_sleep()
            epdconfig.module_exit(cleanup=True)
        except Exception:
            pass

    def _show_mock(
        self,
        image: Image.Image,
        text: str,
        dense: bool = False,
        vertical: bool | None = None,
        font_size: int | None = None,
    ) -> None:
        image.save("screen.png")
        text, _ = _apart(text)
        setting = setting_for(dense, font_size)
        use_vertical = is_vertical(text, vertical)
        if use_vertical:
            columns, f = layout_vertical(text, setting)
            # As it is written: the first column on the right.
            grid = [list(c) for c in columns]
            depth = max((len(c) for c in grid), default=0)
            print(f"  [screen.png — vertical, {int(f.size)}px, {len(columns)} columns]")
            for row in range(depth):
                line = "".join(
                    (col[row] if row < len(col) else "　") for col in reversed(grid)
                )
                print(f"  {line}")
            return
        lines, f = layout(text, LATIN_FONT_PATH, setting)
        width = max((len(l) for l in lines), default=0)
        print(f"  [screen.png — {int(f.size)}px, {len(lines)} lines]")
        print("  +" + "-" * (width + 2) + "+")
        for line in lines:
            print(f"  | {line.ljust(width)} |")
        print("  +" + "-" * (width + 2) + "+")

    def __enter__(self) -> "Display":
        return self

    def __exit__(self, *_) -> None:
        try:
            if self.clear_on_exit:
                print("  [the panel is being cleared — Ctrl-C again to leave it as it is]")
                self.clear()
        except Exception as e:
            print(f"  [the panel could not be cleared: {e}]")
        finally:
            self.close()
