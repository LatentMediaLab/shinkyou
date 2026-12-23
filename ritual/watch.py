"""
What the keys and the button mean while a ritual is held, stage by stage: the
seeker's single and double presses, and the attendant's q, which ends it.
"""

from __future__ import annotations

import threading

from world.control import ARRIVAL, DIALOGUE, PRAYER, REHEARSAL, Session, read_key
from sound.audio import choose_bell, play, toll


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
