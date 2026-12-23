"""
The ritual. The seeker prays, the Entity borrows their voice and draws near,
speaks with them for as long as they wish, bids them farewell, and gives the
voice back. No trace remains.

    python3 main.py
"""

from __future__ import annotations

import os
import random
import signal
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor

from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
# Before the rest: they read their settings from the environment as they wake.
load_dotenv(os.path.join(HERE, ".env"))

import numpy as np

import echo
import entity
import listen
from local_ai import LocalAIClient
from model_clients import QwenChatClient
import monitor
import magic
import tilt
import tone
import voice
from audio import (
    NO_BED,
    PLAYBACK_RATE,
    PRAYER_SAMPLE_RATE,
    SOUND_GAIN,
    choose_bell,
    compress_for_ivc,
    is_silent,
    play,
    play_stream,
    receive_prayer,
    receive_question,
    toll,
)
from control import (
    ARRIVAL,
    BUTTON_FIFO,
    DIALOGUE,
    FAREWELL,
    IDLE,
    PRAYER,
    REHEARSAL,
    RitualBroken,
    Session,
    abide,
    button_pipe,
    raw_keyboard,
    read_key,
    standby_action,
)
from display import ASIDE, BACKGROUND, BLACK, BREAK, GOLD, RED, TEXT_COLOR, WHITE, Display
import entity
from entity import (
    CHARACTER_COUNTED,
    DEPARTURE_REQUEST,
    FAREWELL_REQUEST,
    IMPATIENCE,
    entity_answers,
    greeting_request,
    inscribe,
)

DEBUG_WAV = os.path.join(HERE, "debug.wav")         # if it exists, it is the prayer
PRAYER_WAV = os.path.join(HERE, "prayer.wav")
PRAYER_UPLOAD_WAV = os.path.join(HERE, "prayer_upload.wav")   # made small, to be lent
QUESTION_WAV = os.path.join(HERE, "question.wav")

# The Entity that already knows: only occasionally it cuts the seeker off once
# enough is said, an amount drawn afresh each time, so it cannot be learned.
FOREKNOW_CHANCE = 0.15
FOREKNOW_AT = {False: (7, 14), True: (16, 30)}   # words, or characters (CHARACTER_COUNTED)

# The Entity takes its time. The bell never tolls sooner than this after the
# prayer, however quickly the voice is borrowed, unless the seeker hastens it.
ARRIVAL_SECS = 60.0
IDLE_TIMEOUT_RANGE = (120.0, 300.0)

# Each utterance's echo is made first and held, then the Entity's voice is drawn,
# and the two sound together, the echo a breath ahead. An echo not made within
# ECHO_WAIT_SECS is never heard, and the Entity speaks alone. The echo is let
# loose once the voice's first breath is in hand, or after VOICE_READY_SECS, and
# the voice follows it by ECHO_LEAD_SECS.
ECHO_WAIT_SECS = float(os.getenv("ECHO_WAIT_SECS", "30"))
VOICE_READY_SECS = 30.0
ECHO_LEAD_SECS = float(os.getenv("ECHO_LEAD_SECS", "1.0"))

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
CLONED_VOICE_GAIN = SOUND_GAIN

configured_language = os.getenv("LANGUAGE_OVERRIDE")
DEFAULT_LANGUAGE = (
    configured_language
    if configured_language in entity.PRAYERS
    else entity.DEFAULT_LANGUAGE
)


def words_heard(text: str, language: str) -> int:
    return len(text.replace(" ", "")) if language in CHARACTER_COUNTED else len(text.split())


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


def utter(
    display: Display,
    mind: entity.MindClient,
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
                verse = entity.SEAL.get(language, entity.SEAL["en"])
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


class Ritual:
    """
    One ritual, in the configured tongue:

      rehearse  single presses start and stop practice speech; a double press goes to pray
      pray      the invocation, drawn anew, on the panel, received until a double press
      arrive    the prayer heard; voice borrowing starts in the background
      draw near the Entity's first words on the panel while it comes
      greet     a bell and the Entity's first spoken words
      converse  single-press speech turns; the Entity may speak after a long pause
      depart    the last words, three bells, and the voice given back

    However it ends, clear() leaves no trace. Without ElevenLabs's voice, the
    ritual goes on in words and bells alone if no voice backend is available.
    """

    def __init__(
        self,
        mind: entity.MindClient,
        speaker: voice.VoiceClient,
        ear: listen.ListenClient,
        display: Display,
        session: Session,
        language: str,
    ) -> None:
        self.mind = mind
        self.speaker = speaker
        self.ear = ear
        self.display = display
        self.session = session
        self.language = language
        self.bell = choose_bell()
        self.voice_id: str | None = None
        self.voice_pool = ThreadPoolExecutor(max_workers=1)
        self.model_pool = ThreadPoolExecutor(max_workers=1)
        self.voice_borrowing: Future[str | None] | None = None
        self.voice_warming: Future[None] | None = None
        self.prayer_audio = PRAYER_WAV
        self.prayer_text = ""
        self.manner = ""    # how the prayer was spoken
        self.said: list[str] = []   # the seeker's own words since the prayer
        self.rehearsal_said: list[str] = []
        self.rehearsal_history: list[dict] = []
        self.prayer_ended = 0.0
        self.hearing: listen.Listener | None = None
        self.history: list[dict] = []
        self.invitation: Panel | None = None
        self.transition: Panel | None = None
        self.wordless: Panel | None = None   # the latest blank screen of the dialogue
        self.warming = False

    def hold(self) -> None:
        try:
            self.rehearse()
            if self.pray() and self.arrive():
                self.draw_near()
                self.greet()
                self.converse()
                self.depart()
        except RitualBroken:
            pass
        except Exception as e:
            # A ritual must never take the installation down with it.
            print(f"\n  [The ritual failed: {type(e).__name__}: {e}]\n")
            self.withdraw()
        finally:
            self.clear()

    def utter(self, text: str, *stops: threading.Event, **kwargs) -> None:
        rehearsal = self.session.stage == REHEARSAL
        speaker = voice.REHEARSAL_VOICE_ID if rehearsal else self.voice_id
        kwargs.setdefault("reverb", not rehearsal)
        kwargs.setdefault("voice_gain", 1.0 if rehearsal else CLONED_VOICE_GAIN)
        utter(self.display, self.mind, self.speaker, speaker, text, self.language,
              *stops, echo_enabled=not rehearsal, inscribe_verse=not rehearsal, **kwargs)

    def start_model_warmup(self) -> None:
        # Once a ritual, as early as it can be: the rehearsal's voice is the first heard.
        if isinstance(self.speaker, LocalAIClient) and not self.warming:
            self.warming = True
            self.model_pool.submit(self.prewarm_models)

    def prewarm_models(self) -> None:
        try:
            if isinstance(self.speaker, LocalAIClient):
                self.speaker.prewarm_models(self.language)
                print("  [local rehearsal and clone models are pre-warmed]")
        except Exception as e:
            print(f"  [local models could not be pre-warmed: {type(e).__name__}: {e}]")

    def start_voice_warmup(self) -> None:
        if not isinstance(self.speaker, LocalAIClient):
            return
        self.voice_warming = self.model_pool.submit(
            self.prewarm_voice,
            self.voice_borrowing,
            self.voice_id,
        )

    def prewarm_voice(
        self,
        borrowing: Future[str | None] | None,
        voice_id: str | None,
    ) -> None:
        try:
            if borrowing is not None:
                voice_id = borrowing.result()
            if voice_id is not None and isinstance(self.speaker, LocalAIClient):
                self.speaker.prewarm_voice(voice_id, self.language)
                print("  [the cloned voice is pre-warmed]")
        except Exception as e:
            print(f"  [the cloned voice could not be pre-warmed: {type(e).__name__}: {e}]")

    def answer(self, question: str, history: list[dict] | None = None, **kwargs) -> str:
        answer = entity_answers(self.mind, self.history if history is None else history,
                                question, self.prayer_text, language=self.language,
                                manner=self.manner, **kwargs)
        abide(self.session)
        return answer

    def show_wordless(self) -> None:
        self.wordless = Panel(self.display, "", LISTENING_STYLE, after=self.wordless)

    # ── The prayer ────────────────────────────────────────────────────────────

    def pray(self) -> bool:
        # The prayer, received. False if nothing was offered.
        if os.path.exists(DEBUG_WAV):
            self.session.stage = PRAYER
            self.start_model_warmup()
            print("\n  [debug.wav is offered as the prayer]")
            self.prayer_audio = DEBUG_WAV
            return True

        prayer = entity.invocation(self.language)
        print(f"\n  [The invocation: {prayer.replace(BREAK, '')}]")
        pages = (prayer,)

        # Nothing is heard until the first page of the invocation stands whole. The
        # rehearsal is over: a press while it is drawn is no practice speech, and the
        # tap or page it gives is cleared once it stands.
        self.session.stage = PRAYER
        invitation = Panel(self.display, self.prayer_page(pages, 0), PRAYER_STYLE,
                           after=self.wordless, dense=True, still=True)
        self.invitation = invitation
        self.wordless = None
        print("\n  [The invocation appears...]")
        while invitation.thread.is_alive():
            invitation.thread.join(0.1)
            abide(self.session)
        self.session.stage = PRAYER
        self.start_model_warmup()
        print("\n  [The prayer is received. A single press advances; a double press ends it.]\n")
        self.hearing = listen.Listener(self.ear, self.language, rate=PRAYER_SAMPLE_RATE)
        self.session.next_prayer_page.clear()
        self.session.tap.clear()
        pages_done = threading.Event()
        page_errors: list[Exception] = []
        page_thread = threading.Thread(
            target=self.turn_pages, args=(pages, invitation, pages_done, page_errors), daemon=True
        )
        page_thread.start()
        try:
            receive_prayer(self.session, PRAYER_WAV, hear=self.hearing.send)
        finally:
            pages_done.set()
            page_thread.join()
            self.session.next_prayer_page.clear()
            if self.session.abort.is_set():
                self.hearing.close()
        if page_errors:
            raise page_errors[0]
        abide(self.session)
        if not os.path.exists(PRAYER_WAV) or is_silent(PRAYER_WAV):
            self.hearing.close()
            print("  (nothing was offered)\n")
            return False
        return True

    def prayer_page(self, pages: tuple[str, ...], index: int) -> str:
        if self.language == "ja":
            instruction = (
                "一度押して次へ" if index < len(pages) - 1
                else "二度押しで祈りを終える"
            )
        else:
            instruction = (
                f"Single press {BREAK}for next page" if index < len(pages) - 1
                else f"Double press {BREAK}to end the prayer"
            )
        # Set apart in reverse, white on black, so no seeker reads it aloud
        # as the prayer's last line.
        if len(pages) == 1:
            return f"{pages[index]}{ASIDE}{instruction}"
        return f"{pages[index]}{ASIDE}{index + 1}/{len(pages)} - {instruction}"

    def turn_pages(self, pages: tuple[str, ...], current: Panel, done: threading.Event,
                   errors: list[Exception]) -> None:
        # Each single press turns to the next page of the invocation, once the page
        # before it stands whole, until the prayer ends.
        try:
            for index in range(1, len(pages)):
                if not self.page_turned(done):
                    break
                current.join()
                if self.pages_over(done):
                    return
                current = Panel(self.display, self.prayer_page(pages, index), PRAYER_STYLE,
                                after=current, dense=True, still=True)
                self.invitation = current
            current.join()
        except Exception as e:
            errors.append(e)
            self.session.abort.set()

    def page_turned(self, done: threading.Event) -> bool:
        # Whether a single press asks for the next page before the prayer ends.
        while not self.pages_over(done):
            if self.session.next_prayer_page.wait(0.1):
                self.session.next_prayer_page.clear()
                return not self.pages_over(done)
        return False

    def pages_over(self, done: threading.Event) -> bool:
        return done.is_set() or self.session.tap.is_set() or self.session.abort.is_set()

    # ── The arrival ───────────────────────────────────────────────────────────

    def arrive(self) -> bool:
        # Hear the prayer and start borrowing its voice before rehearsal. False if
        # no words were found in the prayer.
        self.prayer_ended = time.monotonic()
        self.session.stage = ARRIVAL
        print("  [The prayer is heard...]")
        if voice.VOICE_BACKEND == "elevenlabs":
            self.voice_borrowing = self.voice_pool.submit(self.borrow_voice, "")
        self.prayer_text = (
            self.hearing.finish() if self.hearing is not None else ""
        )
        if not self.prayer_text:
            self.prayer_text = listen.transcribe(
                self.ear, self.prayer_audio, language=self.language
            )
        abide(self.session)
        if not self.prayer_text:
            print("  (no words were found in the prayer)\n")
            return False
        if self.voice_borrowing is None:
            self.voice_borrowing = self.voice_pool.submit(
                self.borrow_voice, self.prayer_text
            )
        self.manner = tone.describe(self.prayer_audio, self.prayer_text, self.language)
        print(f"  [The prayer is heard. ({self.language}) — {self.manner or 'its manner unknown'}]\n")
        return True

    def finish_voice_borrowing(self) -> None:
        if self.voice_borrowing is not None:
            self.voice_id = self.voice_borrowing.result()
            self.voice_borrowing = None

    def borrow_voice(self, prayer_text: str) -> str | None:
        try:
            started = time.monotonic()
            prayer_upload = self.prayer_audio
            if voice.VOICE_BACKEND == "elevenlabs":
                compress_for_ivc(self.prayer_audio, PRAYER_UPLOAD_WAV)
                prayer_upload = PRAYER_UPLOAD_WAV
            borrowed = voice.borrow_voice(
                self.speaker, prayer_upload, prayer_text
            )
            print(f"  [borrowed in {time.monotonic() - started:.1f}s]")
            return borrowed
        except Exception as e:
            print(f"  [the voice could not be borrowed — words alone: {type(e).__name__}: {e}]")
            return None

    # ── The greeting ──────────────────────────────────────────────────────────

    def greet(self) -> None:
        # The greeting asks something, so it is kept: the seeker's first words answer it.
        greeting, opening = None, []
        request = greeting_request(self.manner)
        if not self.session.hasten.is_set():
            greeting = self.answer(request, history=opening)
        remaining = ARRIVAL_SECS - (time.monotonic() - self.prayer_ended)
        magic.fans(True)
        if remaining > 0 and not self.session.hasten.is_set():
            magic.approach(remaining)
        self.await_hour()
        magic.arrived()
        if self.session.hasten.is_set():
            opening = []
            greeting = self.answer(request + IMPATIENCE, history=opening)
        self.history = opening
        magic.fans(False)
        self.finish_voice_borrowing()
        if self.voice_warming is not None:
            self.voice_warming.result()
        if self.voice_id is not None:
            echo.start(self.voice_id, self.language)
        print(f"\n  The Entity: {greeting}\n")
        self.utter(greeting, self.session.abort, style=GREETING_STYLE, after=self.transition,
                   bed=toll(self.bell), voice_offset_secs=3.0)
        abide(self.session)
        # Only now may the seeker end it: a press while the Entity drew near only
        # hastened it, and is never taken for a farewell.
        self.session.stage = DIALOGUE
        print("\nSingle press to speak; single press to stop. Double press to end.\n")

    def rehearse(self) -> None:
        # First of all, before the prayer: the button learned with a neutral voice.
        self.session.stage = REHEARSAL
        self.start_model_warmup()
        print("\nPractice with the neutral voice: single press to speak; single press to stop.")
        print("Double press when ready to pray.\n")
        Panel(self.display, entity.REHEARSAL[self.language], GREETING_STYLE,
              dense=True, still=True).join()
        self.converse(rehearsal=True)
        abide(self.session)
        self.session.begin.clear()
        print("\n  [The rehearsal is over. The attendant leaves; the invocation appears.]\n")

    def draw_near(self) -> None:
        # The prayer heard, the Entity's first words stand while it comes.
        abide(self.session)
        self.session.stage = ARRIVAL
        self.start_voice_warmup()
        self.transition = Panel(
            self.display, entity.AFTER_PRAYER[self.language], TRANSITION_STYLE,
            after=self.invitation, still=True,
        )
        self.transition.join()
        print("Single press to speak; single press to stop. Double press to end.\n")

    def await_hour(self) -> None:
        # The Entity comes no sooner than ARRIVAL_SECS after the prayer, unless hastened.
        waiting = ARRIVAL_SECS - (time.monotonic() - self.prayer_ended)
        if waiting <= 0 or self.session.hasten.is_set():
            return
        print(f"  [the Entity arrives in {waiting:.0f}s — a double press hastens it]")
        deadline = time.monotonic() + waiting
        while time.monotonic() < deadline and not self.session.hasten.is_set():
            self.session.abort.wait(0.1)
            abide(self.session)

    # ── The dialogue ──────────────────────────────────────────────────────────

    def converse(self, rehearsal: bool = False) -> None:
        idle_checked = False
        while True:
            idle_timeout = (
                random.uniform(*IDLE_TIMEOUT_RANGE)
                if not rehearsal and not idle_checked else None
            )
            heard = self.hear_question(rehearsal=rehearsal, idle_timeout=idle_timeout)
            if heard is None:
                if not self.bear_silence(rehearsal):
                    return
                idle_checked = True   # once a silence, until the seeker speaks again
                continue
            question, cut = heard
            if rehearsal and self.session.begin.is_set() and not question:
                return
            # The idle limit, only ever set in the dialogue, waits on each new silence.
            idle_checked = False
            if not question:
                print("  (nothing could be understood)\n")
                continue
            print(f"  The seeker: {question}{'…  [cut in]' if cut else ''}")
            answer = self.reply(question, cut, rehearsal)
            # A double press cuts the answer short
            self.utter(answer, self.session.abort, self.session.end, after=self.wordless)
            self.wordless = None
            abide(self.session)
            if rehearsal and self.session.begin.is_set():
                return

    def bear_silence(self, rehearsal: bool) -> bool:
        """
        After hearing nothing: whether the dialogue goes on. The seeker left or the
        rehearsal ended; or, in the dialogue, the idle limit passed, and the Entity
        speaks into the silence or lets it stand.
        """
        if self.session.end.is_set() or self.session.begin.is_set():
            return False
        if rehearsal or not self.session.idle_timeout.is_set():
            return False
        self.session.idle_timeout.clear()
        answer = entity.idle_response(
            self.mind, self.history, self.prayer_text, self.language, self.manner,
        )
        if self.session.end.is_set():
            return False
        if answer:
            print(f"\n  The Entity: {answer}\n")
            self.utter(answer, self.session.abort, self.session.end, after=self.wordless)
            self.wordless = None
            abide(self.session)
        else:
            print("  [The Entity lets the silence stand.]\n")
        return True

    def reply(self, question: str, cut: bool, rehearsal: bool) -> str:
        # The practice voice's answer in the rehearsal; the Entity's in the dialogue.
        if rehearsal:
            print("  [The practice voice answers...]")
            self.rehearsal_said.append(question)
            answer = entity.rehearsal_answer(
                self.mind, self.rehearsal_history, question, self.language
            )
            print(f"\n  The practice voice: {answer}\n")
            return answer
        print("  [The Entity speaks...]")
        self.said.append(question)
        answer = self.answer(question, foreknown=cut)
        print(f"\n  The Entity: {answer}\n")
        return answer

    def hear_question(
        self, rehearsal: bool = False, idle_timeout: float | None = None
    ) -> tuple[str, bool] | None:
        """
        One utterance and whether the Entity cut in; None if the seeker left,
        rehearsal ended or the idle timeout elapsed.
        """
        said = self.rehearsal_said if rehearsal else self.said
        live = listen.Listener(self.ear, self.language, context=" ".join(said))
        foreknowing = random.random() < FOREKNOW_CHANCE
        enough = random.randint(*FOREKNOW_AT[self.language in CHARACTER_COUNTED])
        cut = False

        def cut_in() -> bool:
            nonlocal cut
            cut = words_heard(live.heard, self.language) >= enough
            return cut

        ended = receive_question(
            self.session, QUESTION_WAV,
            on_start=self.show_wordless,
            hear=live.send,
            cut_in=cut_in if foreknowing else None,
            idle_timeout=idle_timeout,
        )
        if ended or self.session.abort.is_set():
            live.close()
        abide(self.session)
        if ended:
            return None

        if cut:
            question = live.heard
            live.close()
        else:
            question = live.finish()
            if not question and not is_silent(QUESTION_WAV):
                question = listen.transcribe(
                    self.ear, QUESTION_WAV, language=self.language
                )
        os.remove(QUESTION_WAV)
        abide(self.session)
        # The living ear may begin with a stray mark from the silence before speech
        return question.lstrip("。、.,!?！？ 　").strip(), cut

    # ── The farewell ──────────────────────────────────────────────────────────

    def depart(self) -> None:
        self.session.stage = FAREWELL
        print("  [The Entity departs...]")
        magic.fans(True)   # it departs on the wind it came in on
        own_accord = self.session.ending != "seeker"
        farewell = self.answer(DEPARTURE_REQUEST if own_accord else FAREWELL_REQUEST)
        print(f"\n  The Entity: {farewell}\n")
        # Its last words in the seeker's own voice, plain, without reverb.
        self.utter(farewell, self.session.abort, style=FAREWELL_STYLE, after=self.wordless,
                   reverb=False)
        self.wordless = None
        magic.fans(False)
        abide(self.session)
        bells = toll(self.bell, times=3, gap_min=5.5, gap_max=7.0)
        fade_secs = len(bells) / PLAYBACK_RATE
        magic.return_to_rest(fade_secs)
        echo.fade(fade_secs)
        play(bells, self.session.abort)
        magic.lights(True)   # ensure the bulbs end at red 1%

    # ── The ending, however it came ───────────────────────────────────────────

    def withdraw(self) -> None:
        # The Entity withdraws in its own words, after any screen still being drawn.
        try:
            Panel(self.display, entity.FAILED[self.language], TRANSITION_STYLE,
                  after=self.wordless or self.transition or self.invitation).join()
        except Exception as e:
            print(f"  [the panel failed: {e}]")

    def clear(self) -> None:
        # Nothing remains: the echo hears first, so it makes no echo in a voice
        # about to be given back.
        for panel in (self.invitation, self.transition, self.wordless):
            if panel is not None:
                try:
                    panel.join()
                except Exception as e:
                    print(f"  [the panel failed: {e}]")
        if self.voice_borrowing is not None:
            try:
                self.finish_voice_borrowing()
            except Exception as e:
                print(f"  [the voice could not be borrowed: {type(e).__name__}: {e}]")
        self.voice_pool.shutdown(wait=True)
        self.model_pool.shutdown(wait=True)
        echo.end()
        if self.voice_id is not None:
            voice.release_voice(self.speaker, self.voice_id)
        for path in (PRAYER_WAV, PRAYER_UPLOAD_WAV, QUESTION_WAV):
            if os.path.exists(path):
                os.remove(path)
        magic.at_rest()
        self.session.stage = IDLE
        print("  [The ritual is cleared.]\n")


def hold_ritual(
    mind: entity.MindClient,
    speaker: voice.VoiceClient,
    ear: listen.ListenClient,
    display: Display,
    session: Session,
    language: str,
) -> None:
    Ritual(mind, speaker, ear, display, session, language).hold()


def keep_watch(session: Session, ritual: threading.Thread) -> None:
    # The keys and the button, given their meaning in the ritual, until it ends.
    while ritual.is_alive():
        key = read_key()
        if key in ("i", "p"):
            print("\n  [The ritual is broken. Returning to standby...]\n")
            session.abort.set()
            ritual.join()
            break
        if key == "e":
            double_pressed(session)
        elif key == "q":
            if attendant_ends(session, ritual):
                break
        elif key == "o":
            single_pressed(session)


def double_pressed(session: Session) -> None:
    if session.stage == PRAYER:
        # A double press, not a single one: too easily given by chance
        # halfway through a minute of reading
        session.tap.set()
    elif session.stage == REHEARSAL:
        print("\n  [The seeker is ready to pray.]\n")
        session.begin.set()
    elif session.stage == DIALOGUE:
        print("\n  [The seeker takes leave — the Entity will bid farewell.]\n")
        session.end.set()
    elif session.stage == ARRIVAL and not session.hasten.is_set():
        print("\n  [The seeker would not wait — the Entity comes now, in haste.]\n")
        session.hasten.set()


def attendant_ends(session: Session, ritual: threading.Thread) -> bool:
    """
    The attendant ends it: in the dialogue, as the Entity leaving of its own accord,
    with its farewell and the bells; before it has come, the ritual is broken at
    once, with one bell. True if the ritual is over, and the watch with it.
    """
    if session.stage == DIALOGUE:
        print("\n  [The attendant ends it — the Entity leaves of its own accord.]\n")
        session.ending = "attendant"
        session.end.set()
    elif session.stage in (PRAYER, ARRIVAL, REHEARSAL):
        print("\n  [The attendant ends it before the Entity has come.]\n")
        session.ending = "attendant"
        session.abort.set()
        ritual.join()
        play(toll(choose_bell()))
        return True
    return False


def single_pressed(session: Session) -> None:
    if session.stage == PRAYER:
        session.next_prayer_page.set()
        print("\n  [The next page of the invocation.]\n")
    elif session.stage in (REHEARSAL, DIALOGUE):
        if session.speaking.is_set():
            session.speaking.clear()
            session.speech_stop.set()
            print("  [The seeker stops speaking.]\n")
        elif session.speech_ready.is_set() and not (
            session.stage == REHEARSAL and session.begin.is_set()
        ):
            session.speech_stop.clear()
            session.speaking.set()
            session.speech_start.set()
            print("  [The seeker begins speaking.]\n")
        else:
            print("  [The voice is speaking; wait for it to listen again.]\n")


def await_start(display: Display, language: str) -> str:
    print(
        "\nThe installation is at rest...\n"
        "  e / double tap: begin the ritual (the rehearsal first)\n"
        "  i / long press: switch Japanese / English\n"
        "\nPiSugar button mappings:\n"
        "  single tap -> o: next invocation page; speak/stop during rehearsal or dialogue\n"
        "  double tap -> e: action depends on the ritual stage\n"
        "  long press -> i: switch language here; break an active ritual\n"
        "Keyboard only: q ends an active ritual; it is not a button mapping.\n"
    )
    while True:
        Panel(
            display,
            entity.STANDBY[language],
            PRAYER_STYLE,
            dense=True,
            still=True,
            vertical=language == "ja",
        ).join()
        while True:
            action, language = standby_action(read_key(), language)
            if action == "start":
                    print("\n  [The ritual begins: the rehearsal first.]\n")
                    return language
            if action == "toggle_language":
                    print(f"\n  [The language is now {language}.]\n")
                    break


def stop(signum: int, _frame) -> None:
    # However the program is ended, it ends as by Ctrl-C: the ritual cleared, the
    # panel too.
    if signum == signal.SIGHUP:
        # The terminal is gone, and a print to it would cut the ending short.
        sys.stdout = sys.stderr = open(os.devnull, "w")
    raise KeyboardInterrupt


def main() -> None:
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, stop)
    mind = entity.make_client()
    speaker = voice.make_client()
    ear = listen.make_client()
    local_host = next(
        (
            client
            for client in (mind, speaker, ear)
            if isinstance(client, (QwenChatClient, LocalAIClient))
        ),
        None,
    )
    if local_host is not None:
        print("  [checking the local model host]")
        local_host.health()
    voice.release_lingering_voices(speaker)
    magic.at_rest()
    ear_model = (
        os.getenv("LOCAL_ASR_MODEL", "mlx-community/Qwen3-ASR-0.6B-8bit")
        if listen.ASR_BACKEND == "local"
        else listen.MODEL_ID
    )
    print(f"  [the Entity: {entity.MODEL} · the ear: {ear_model}]")

    language = DEFAULT_LANGUAGE
    with Display(clear_on_exit=True) as display, raw_keyboard(), button_pipe():
        monitor.serve(BUTTON_FIFO)
        while True:
            language = await_start(display, language)

            session = Session()
            ritual = threading.Thread(
                target=hold_ritual,
                args=(mind, speaker, ear, display, session, language),
                daemon=True,
            )
            ritual.start()
            tilt.watch(session)
            try:
                keep_watch(session, ritual)
            except KeyboardInterrupt:
                # The ritual thread would die with the program, its voice still
                # borrowed: break it, and let it give the voice back first.
                print("\n  [Stopping — the ritual is cleared first...]")
                session.abort.set()
                ritual.join(timeout=60)
                raise


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  [The Entity withdraws.]\n")
    finally:
        magic.flush()   # the room set back before the program goes
