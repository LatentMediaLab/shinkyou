"""
Words written across the panel, line by line, at the largest size that lets them
stand: latin, and Japanese where VERTICAL=never.
"""

from __future__ import annotations

from PIL import ImageFont

from panel.page import (
    CJK_RE,
    EPD_HEIGHT,
    EPD_WIDTH,
    MARGIN_X,
    MARGIN_Y,
    NORMAL,
    NO_LINE_START,
    PARAGRAPH_GAP,
    Setting,
    font,
    sizes,
)
from panel.phrases import (
    BREAK,
    WHOLE_STEPS,
    extent,
    hard_lines,
    trim_to_sentence,
    unbroken_passes,
    unmarked,
    wrap_phrases,
)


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
