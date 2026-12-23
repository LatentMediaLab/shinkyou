"""
Shinkyō on the Pi. At rest it shows the standby and waits for the seeker's double
tap; then one ritual (ritual/rite.py) is held on a thread of its own while the
presses are watched here (ritual/watch.py), and the installation returns to rest.

    python3 main.py
"""

from __future__ import annotations

import os
import signal
import sys
import threading

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.abspath(__file__))
# Before the rest: they read their settings from the environment as they wake.
load_dotenv(os.path.join(ROOT, ".env"))

from entity import oracle, screens
from panel.display import PRAYER_STYLE, Display, Panel
from ritual.rite import hold_ritual
from ritual.watch import keep_watch
from world import magic, monitor, tilt
from world.control import (
    BUTTON_FIFO,
    Session,
    button_pipe,
    raw_keyboard,
    read_key,
    standby_action,
)
from shared import tongues
from sound import listen, voice

configured_language = os.getenv("LANGUAGE_OVERRIDE")
DEFAULT_LANGUAGE = (
    configured_language
    if configured_language in screens.PRAYERS
    else tongues.DEFAULT_LANGUAGE
)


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
            screens.STANDBY[language],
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
    mind = oracle.make_client()
    speaker = voice.make_client()
    ear = listen.make_client()
    # The Mac's model service answers, and its Ollama holds the Entity's model.
    print("  [checking the local model host]")
    mind.health()
    voice.release_lingering_voices(speaker)
    magic.at_rest()
    ear_model = os.getenv("LOCAL_ASR_MODEL", "mlx-community/Qwen3-ASR-0.6B-8bit")
    print(f"  [the Entity: {oracle.MODEL} · the ear: {ear_model}]")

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
