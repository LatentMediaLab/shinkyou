"""
The marks a screen's words may carry, and how phrases are kept whole: BREAK where
a line may part (the invocation, the prayer), ASIDE before the reversed band of
what is to be done, NOTE before the small line in the corner. Shared by the
writing across and the writing in columns.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from panel.page import PARAGRAPH_GAP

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


def unbroken_passes(text: str) -> tuple[bool, ...]:
    # Verse is first fitted with every line whole; prose never is.
    return (True, False) if hard_lines(text) > 1 else (False,)


def trim_to_sentence(text: str, keep: int) -> str:
    # The last whole sentence within keep: the panel never bears a severed clause.
    cut = text[:keep]
    for mark in ("。", ". ", "! ", "? ", "！", "？", ".", "!", "?"):
        idx = cut.rfind(mark)
        if idx > keep // 3:
            return cut[: idx + len(mark)].strip()
    return cut.rstrip() + "..."
