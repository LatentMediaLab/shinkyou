"""
Whether words will stand on the panel (fits, too_wide, parted), and drawing them
to an image, across or in columns, with their aside and their note.
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from panel.across import layout, wrap
from panel.columns import layout_vertical, render_vertical, vertical_tokens
from panel.page import (
    ALIGN_LEFT,
    BACKGROUND,
    EPD_HEIGHT,
    EPD_WIDTH,
    LATIN_FONT_PATH,
    LINE_SPACING,
    MARGIN_X,
    MARGIN_Y,
    NO_LINE_START,
    PARAGRAPH_GAP,
    TEXT_COLOR,
    UNBROKEN_MIN_SIZE,
    font,
    is_vertical,
    setting_for,
)
from panel.phrases import ASIDE_PAD, NOTE_SIZE, _apart, _aside_from, _noted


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
