"""
The Entity speaks: each utterance aloud in the borrowed voice, its echo let loose
on the Mac a breath ahead, and in verse on the panel, as one set.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Iterator

import numpy as np

from entity import oracle, prompts
from entity.verse import inscribe
from panel.display import ANSWER_STYLE, Display, Panel, Style
from sound import echo, voice
from sound.audio import NO_BED, play_stream

# Each utterance's echo is made first and held, then the Entity's voice is drawn,
# and the two sound together, the echo a breath ahead. An echo not made within
# ECHO_WAIT_SECS is never heard, and the Entity speaks alone. The echo is let
# loose once the voice's first breath is in hand, or after VOICE_READY_SECS, and
# the voice follows it by ECHO_LEAD_SECS.
ECHO_WAIT_SECS = float(os.getenv("ECHO_WAIT_SECS", "30"))
VOICE_READY_SECS = 30.0
ECHO_LEAD_SECS = float(os.getenv("ECHO_LEAD_SECS", "1.0"))


def stopped(stops: tuple[threading.Event, ...]) -> bool:
    return any(stop.is_set() for stop in stops)


def wait_for(event: threading.Event, stops: tuple[threading.Event, ...], secs: float) -> bool:
    # Until event, any of stops, or secs pass. Whether event came.
    deadline = time.monotonic() + secs
    while not event.wait(0.05):
        if stopped(stops) or time.monotonic() > deadline:
            return False
    return True


def prepare_echo(text: str, hold: str, made: threading.Event) -> None:
    # The echo, made on the Mac and held there; then (made) the Entity's voice
    # may be drawn.
    began = time.monotonic()
    try:
        secs = echo.prepare(text, hold, ECHO_WAIT_SECS)
        if secs:
            print(f"  [the echo is made in {time.monotonic() - began:.1f}s ({secs:.1f}s); "
                  "it waits for the voice]")
        else:
            print(f"  [no echo came in {time.monotonic() - began:.1f}s; the Entity speaks alone]")
    finally:
        made.set()


def held_until(
    event: threading.Event,
    speech: Iterator[bytes],
    stops: tuple[threading.Event, ...],
    voiced: threading.Event | None = None,
) -> Iterator[bytes]:
    # speech, not asked for until event: the echo's voice is made before the
    # Entity's. voiced is set once its first breath is in hand, or it has failed.
    try:
        while not event.wait(0.05):
            if stopped(stops):
                return
        for pcm in speech:
            if voiced is not None:
                voiced.set()
            yield pcm
    finally:
        if voiced is not None:
            voiced.set()


def borrowed_voice(
    speaker: voice.VoiceClient | None,
    voice_id: str | None,
    text: str,
    language: str,
) -> Iterator[bytes] | None:
    # text in the seeker's voice, as it flows; None when there is no voice to borrow.
    if speaker is None or voice_id is None:
        return None
    return voice.speak(speaker, voice_id, text, language)


def utter(
    display: Display,
    mind: oracle.MindClient,
    speaker: voice.VoiceClient | None,
    voice_id: str | None,
    text: str,
    language: str,
    *stops: threading.Event,
    style: Style = ANSWER_STYLE,
    after: Panel | None = None,
    bed: np.ndarray = NO_BED,
    voice_offset_secs: float = 0.0,
    reverb: bool = True,
    voice_gain: float = 1.0,
    echo_enabled: bool = True,
    inscribe_verse: bool = True,
) -> None:
    """
    The Entity speaks text, aloud and in verse, as one set. Its echo is made
    first, on the Mac, and held there; only then is the Entity's voice drawn
    (one voice is made at a time), while the verse is written. Nothing sounds
    until the verse has begun to appear on the panel and the voice's first
    breath is in hand: then the echo is let loose, and the voice a breath
    behind it. The echo loops beneath the talk until the next answer. bed
    sounds beneath the voice from then (the greeting's bell), the voice
    entering voice_offset_secs later.
    """
    made = threading.Event()     # the echo is made and held, or there is none
    voiced = threading.Event()   # the voice's first breath is in hand, or it failed
    hold = None
    if voice_id is not None and echo_enabled and echo.HOST:
        hold = uuid.uuid4().hex[:8]
        threading.Thread(target=prepare_echo, args=(text, hold, made), daemon=True).start()
    else:
        made.set()
    speech = borrowed_voice(speaker, voice_id, text, language)
    if speech is None:
        voiced.set()
    shown = threading.Event()
    sounding = threading.Thread(
        target=play_stream,
        args=(None if speech is None else held_until(made, speech, stops, voiced), *stops),
        kwargs={
            "bed": bed,
            "voice_offset_secs": voice_offset_secs,
            "reverb": reverb,
            "voice_gain": voice_gain,
            "gate": shown,
            "gate_timeout_secs": ECHO_WAIT_SECS + VOICE_READY_SECS + 60.0,
        },
        daemon=True,
    )
    sounding.start()
    panel = None
    try:
        if inscribe_verse:
            try:
                verse = inscribe(mind, text, language)
            except Exception as e:
                # Never the spoken words set small as prose: the god's seal alone.
                print(f"  [no verse could be written: {type(e).__name__}: {e}]")
                verse = prompts.SEAL.get(language, prompts.SEAL["en"])
        else:
            verse = text
        print(f"  Panel: {verse!r}")
        # Only the answers may be quick: the other screens need their colours.
        panel = Panel(display, verse, style, after=after, quick=style == ANSWER_STYLE)
        panel.started.wait()
    finally:
        # The echo and the voice together, the echo let loose first: the Mac has
        # it before the voice may sound, so it is never behind; then the voice,
        # ECHO_LEAD_SECS after, its first breath held in the meantime.
        wait_for(made, stops, ECHO_WAIT_SECS + 10.0)
        wait_for(voiced, stops, VOICE_READY_SECS)
        if hold is not None and not stopped(stops) and echo.release(hold):
            wait_for(threading.Event(), stops, ECHO_LEAD_SECS)
        shown.set()
    sounding.join()
    panel.join()
