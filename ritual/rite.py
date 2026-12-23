"""
The ritual. The seeker prays, the Entity borrows their voice and draws near,
speaks with them for as long as they wish, bids them farewell, and gives the
voice back. No trace remains.
"""

from __future__ import annotations

import os
import random
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

from entity import oracle, screens
from entity.oracle import entity_answers, greeting_request
from entity.prompts import DEPARTURE_REQUEST, FAREWELL_REQUEST, IMPATIENCE
from panel.display import (
    FAREWELL_STYLE,
    GREETING_STYLE,
    LISTENING_STYLE,
    PRAYER_STYLE,
    TRANSITION_STYLE,
    Display,
    Panel,
)
from panel.phrases import ASIDE, BREAK
from ritual.utterance import utter
from world import magic
from world.control import (
    ARRIVAL,
    DIALOGUE,
    FAREWELL,
    IDLE,
    PRAYER,
    REHEARSAL,
    RitualBroken,
    Session,
    abide,
)
from shared.tongues import CHARACTER_COUNTED, words_in
from sound import echo, listen, tone, voice
from sound.audio import (
    PLAYBACK_RATE,
    PRAYER_SAMPLE_RATE,
    SOUND_GAIN,
    choose_bell,
    is_silent,
    play,
    receive_prayer,
    receive_question,
    toll,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEBUG_WAV = os.path.join(ROOT, "debug.wav")         # if it exists, it is the prayer
PRAYER_WAV = os.path.join(ROOT, "prayer.wav")
QUESTION_WAV = os.path.join(ROOT, "question.wav")

# The Entity that already knows: only occasionally it cuts the seeker off once
# enough is said, an amount drawn afresh each time, so it cannot be learned.
FOREKNOW_CHANCE = 0.15
FOREKNOW_AT = {False: (7, 14), True: (16, 30)}   # words, or characters (CHARACTER_COUNTED)

# The Entity takes its time. The bell never tolls sooner than this after the
# prayer, however quickly the voice is borrowed, unless the seeker hastens it.
ARRIVAL_SECS = 60.0
IDLE_TIMEOUT_RANGE = (120.0, 300.0)
CLONED_VOICE_GAIN = SOUND_GAIN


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

    However it ends, clear() leaves no trace. If the voice cannot be borrowed,
    the ritual goes on in words and bells alone.
    """

    def __init__(
        self,
        mind: oracle.MindClient,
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
        if not self.warming:
            self.warming = True
            self.model_pool.submit(self.prewarm_models)

    def prewarm_models(self) -> None:
        try:
            self.speaker.prewarm_models(self.language)
            print("  [local rehearsal and clone models are pre-warmed]")
        except Exception as e:
            print(f"  [local models could not be pre-warmed: {type(e).__name__}: {e}]")

    def start_voice_warmup(self) -> None:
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
            if voice_id is not None:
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

        prayer = screens.invocation(self.language)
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
        # Hear the prayer and start borrowing its voice. False if no words were
        # found in the prayer.
        self.prayer_ended = time.monotonic()
        self.session.stage = ARRIVAL
        print("  [The prayer is heard...]")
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
        # The clone needs the prayer's transcript as its reference text.
        self.voice_borrowing = self.voice_pool.submit(self.borrow_voice, self.prayer_text)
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
            borrowed = voice.borrow_voice(self.speaker, self.prayer_audio, prayer_text)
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
        Panel(self.display, screens.REHEARSAL[self.language], GREETING_STYLE,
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
            self.display, screens.AFTER_PRAYER[self.language], TRANSITION_STYLE,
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
        answer = oracle.idle_response(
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
            answer = oracle.rehearsal_answer(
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
            cut = words_in(live.heard, self.language) >= enough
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
            Panel(self.display, screens.FAILED[self.language], TRANSITION_STYLE,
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
        for path in (PRAYER_WAV, QUESTION_WAV):
            if os.path.exists(path):
                os.remove(path)
        magic.at_rest()
        self.session.stage = IDLE
        print("  [The ritual is cleared.]\n")


def hold_ritual(
    mind: oracle.MindClient,
    speaker: voice.VoiceClient,
    ear: listen.ListenClient,
    display: Display,
    session: Session,
    language: str,
) -> None:
    Ritual(mind, speaker, ear, display, session, language).hold()
