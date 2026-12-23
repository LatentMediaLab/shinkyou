#!/usr/bin/env python3
"""
Words written to the panel, or to screen.png, with no ritual held.

  python tools/panel_check.py                    # an answer in English
  python tools/panel_check.py --ja               # an answer in Japanese
  python tools/panel_check.py "your words here"
  python tools/panel_check.py --dense "words"    # set close, as the invocation and the prayer are
  python tools/panel_check.py --budget           # BUDGET_* weighed against the panel
  python tools/panel_check.py --real "words"     # to the panel itself
  python tools/panel_check.py --card --real      # every colour, to judge a PANEL_SPEED
  python tools/panel_check.py --quick 200 350 500 # cut short at each, a whole repaint between
  python tools/panel_check.py --quick 350 350 350 --unbroken  # and with none between

Without --real, always to screen.png, so the writing can be tuned off the Pi.
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw

import display
from display import (
    BUDGET_CJK_CHARS,
    BUDGET_WORDS,
    Display,
    FONT_SIZES,
    layout,
    layout_vertical,
)

SAMPLE_EN = (
    "Have I not already placed the work in your hands? You ask for a door where "
    "there is only a wall; turn, and walk the corridor you have refused to see. "
    "Three mornings from now, the name you are waiting for will be spoken aloud."
)

SAMPLE_JA = (
    "汝の求めるものは、すでに汝の手の中にある。壁を叩くのをやめ、"
    "背を向けていた道を歩むがよい。三度目の朝に、待ちわびた名が告げられるであろう。"
)


# Filler, to measure how much the panel holds rather than how it reads. ORNATE is
# the longest the Entity's words truly run, short words still among the long.
ORDINARY = "have I not placed the work in your hands turn and walk the way you refused"
ORNATE = (
    "the abundant blessing I promised is already yours and the troubles that "
    "trouble you have been forgiven since the beginning"
)
# No true sentence is like this; it is here to prove the cutting back works.
PATHOLOGICAL = "intercession unconditionally transfiguration remembrance"


def fill(source: str, words: int) -> str:
    pool = source.split()
    return " ".join((pool * (words // len(pool) + 1))[:words])


def budget_report() -> None:
    """
    The budgets, weighed against the font itself. A budget is sound when words of
    that length stand without being cut: the floor size may be reached; TRIMMED
    may not, and then the budget in display.py must be lowered.
    """
    print(f"  panel {display.EPD_WIDTH}x{display.EPD_HEIGHT}, sizes {FONT_SIZES}")
    cases = [
        ("ordinary", fill(ORDINARY, BUDGET_WORDS), f"{BUDGET_WORDS} words", True),
        ("ornate", fill(ORNATE, BUDGET_WORDS), f"{BUDGET_WORDS} words", True),
        ("japanese", "祈りの言葉" * (BUDGET_CJK_CHARS // 5), f"{BUDGET_CJK_CHARS} chars", True),
        ("worst case", fill(PATHOLOGICAL, BUDGET_WORDS), f"{BUDGET_WORDS} words", False),
    ]
    for name, text, label, must_fit in cases:
        # Japanese is weighed in columns, as it is written.
        vertical = display.is_vertical(text)
        pieces, font = (layout_vertical if vertical else layout)(text)
        joined = ("" if vertical else " ").join(pieces)
        trimmed = len(joined.replace(" ", "")) < len(text.replace(" ", ""))
        if trimmed:
            note = "  <- TRIMMED, lower the budget" if must_fit else "  <- trimmed (expected)"
        elif int(font.size) == FONT_SIZES[-1]:
            note = "  <- at the floor size"
        else:
            note = ""
        unit = "columns" if vertical else "lines"
        print(
            f"  {name:10} {label:9} {len(text):3} chars -> "
            f"{int(font.size)}px, {len(pieces):2} {unit}{note}"
        )


def card() -> Image.Image:
    # Every ink and ground the ritual uses, and every flat colour, with its speed.
    grounds = [
        (display.WHITE, display.BLACK, "answer"), (display.WHITE, display.BLACK, "prayer"),
        (display.WHITE, display.RED, "greeting"), (display.BLACK, display.YELLOW, "farewell"),
        (display.BLACK, display.WHITE, "received"),
    ]
    image = Image.new("RGB", (display.EPD_WIDTH, display.EPD_HEIGHT), display.WHITE)
    draw = ImageDraw.Draw(image)
    f = display.font(28)
    draw.text((16, 10), f"PANEL_SPEED={display.PANEL_SPEED}", font=f, fill=display.BLACK)
    for i, (ground, ink, name) in enumerate(grounds):
        y = 60 + 62 * i
        draw.rectangle((0, y, display.EPD_WIDTH, y + 60), fill=ground)
        draw.text((16, y + 12), f"祈りの言葉  {name}", font=f, fill=ink)
    flat = [display.BLACK, display.WHITE, display.YELLOW, display.RED, display.BLUE, (0, 255, 0)]
    for i, colour in enumerate(flat):
        draw.rectangle((i * 67, 390, i * 67 + 66, display.EPD_HEIGHT), fill=colour)
    return image


QUICK_HOLD_SECS = 8     # to look at each
QUICK_MOST = 8          # cut screens in one run: they are hard on the panel


def quick_trial(cuts: list[int], unbroken: bool) -> None:
    # Begun and ended whole. The colours turn at each, as in the ritual.
    if not cuts or len(cuts) > QUICK_MOST or not all(100 <= ms <= 1000 for ms in cuts):
        sys.exit(f"  --quick takes 1 to {QUICK_MOST} times, each 100 to 1000 ms")
    blank = Image.new("RGB", (display.EPD_WIDTH, display.EPD_HEIGHT), display.WHITE)
    with Display(mock=False) as panel:
        if panel.epd is None:
            return
        try:
            for i, ms in enumerate(cuts):
                if i == 0 or not unbroken:
                    panel.paint(blank)
                ink, ground = (display.BLACK, display.WHITE)[:: 1 if i % 2 else -1]
                text = f"{ms} ms, screen {i + 1}\n\nTurn, and walk the corridor you have refused to see."
                print(f"  {ms} ms, sent {'white on black' if ground == display.BLACK else 'black on white'}")
                panel.paint(display.render_text(text, ink, ground), ms)
                time.sleep(QUICK_HOLD_SECS)
        finally:
            panel.paint(blank)


def main() -> None:
    args = sys.argv[1:]
    if "--budget" in args:
        budget_report()
        return

    real = "--real" in args
    if "--quick" in args:
        quick_trial([int(a) for a in args if a.isdigit()], "--unbroken" in args)
        return
    if "--card" in args:
        if not real:
            card().save("screen.png")
            return
        with Display(mock=False) as panel:
            if panel.epd is not None:
                panel.paint(card())
        return
    args = [a for a in args if a != "--real"]
    if "--ja" in args:
        text = SAMPLE_JA
    else:
        words = [a for a in args if not a.startswith("--")]
        text = " ".join(words) if words else SAMPLE_EN

    Display(mock=not real).show(text, dense="--dense" in args)


if __name__ == "__main__":
    main()
