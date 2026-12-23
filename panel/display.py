"""
The panel itself, or screen.png where there is none, and each screen drawn on a
thread of its own (Panel), so the seconds a repaint takes pass beside the voice or
the listening. Also the ink and ground of each of the ritual's screens.
"""

from __future__ import annotations

import os
import threading
import time

from PIL import Image

from panel.across import layout
from panel.columns import layout_vertical
from panel.drawing import render_text
from panel.page import (
    BACKGROUND,
    BLACK,
    EPD_HEIGHT,
    EPD_WIDTH,
    GOLD,
    LATIN_FONT_PATH,
    RED,
    TEXT_COLOR,
    WHITE,
    is_vertical,
    setting_for,
)
from panel.phrases import _apart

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


# (ink, ground) for each screen. The prayer is black, for it must be clear; the
# greeting vermilion, the red of shrine gates and seals; the farewell gold on
# black. The Entity's answers are black on white, as clear as the panel allows.
Style = tuple[tuple[int, int, int], tuple[int, int, int]]
PRAYER_STYLE = (TEXT_COLOR, BACKGROUND)
TRANSITION_STYLE = (WHITE, BLACK)       # the dark before the Entity arrives
LISTENING_STYLE = (TEXT_COLOR, WHITE)   # blank while the seeker speaks
GREETING_STYLE = (RED, BACKGROUND)
ANSWER_STYLE = (TEXT_COLOR, BACKGROUND)
FAREWELL_STYLE = (GOLD, BLACK)


class Panel:
    """
    One screen, drawn in the background, so the seconds it takes pass beside the
    voice or the listening. join() raises what went wrong.

    after: the screen before. This one waits behind it, and since a repaint once
    begun cannot be stopped, a screen not yet begun when a newer one comes (the
    blank of a question already answered) is never drawn at all.
    """

    def __init__(
        self,
        display: Display,
        text: str,
        style: Style,
        after: Panel | None = None,
        dense: bool = False,
        quick: bool = False,
        still: bool = False,
        vertical: bool | None = None,
        font_size: int | None = None,
    ) -> None:
        self.failure: BaseException | None = None
        self.started = threading.Event()
        self.skipped = False
        self.lock = threading.Lock()
        if after is not None:
            after.supersede()
        self.thread = threading.Thread(
            target=self.run, args=(display, text, style, after),
            kwargs={
                "dense": dense,
                "quick": quick,
                "still": still,
                "vertical": vertical,
                "font_size": font_size,
            },
            daemon=True,
        )
        self.thread.start()

    def supersede(self) -> None:
        with self.lock:
            if not self.started.is_set():
                self.skipped = True

    def run(
        self,
        display: Display,
        text: str,
        style: Style,
        after: Panel | None,
        dense: bool = False,
        quick: bool = False,
        still: bool = False,
        vertical: bool | None = None,
        font_size: int | None = None,
    ) -> None:
        if after is not None:
            after.thread.join()
        with self.lock:
            self.started.set()
            if self.skipped:
                return
        try:
            display.show(
                text, *style, dense=dense, quick=quick, still=still,
                vertical=vertical, font_size=font_size,
            )
        except BaseException as e:
            self.failure = e

    def join(self) -> None:
        self.thread.join()
        if self.failure is not None:
            raise self.failure
