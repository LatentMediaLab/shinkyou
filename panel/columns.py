"""
Japanese written in columns (縦書き), top to bottom and right to left, as an oracle
is written: marks turned, or set in the corner of their square, as in print, and
none left to open a column (kinsoku).
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from panel.page import (
    BACKGROUND,
    CJK_RE,
    EPD_HEIGHT,
    EPD_WIDTH,
    MARGIN_X,
    MARGIN_Y,
    NORMAL,
    NO_LINE_START,
    PARAGRAPH_GAP,
    VERTICAL_ROTATE,
    VERTICAL_TOP_RIGHT,
    Setting,
    font,
    sizes,
)
from panel.phrases import (
    ASIDE_PAD,
    BREAK,
    NOTE_SIZE,
    _aside_from,
    extent,
    hard_lines,
    trim_to_sentence,
    unbroken_passes,
    unmarked,
    wrap_phrases,
)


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
