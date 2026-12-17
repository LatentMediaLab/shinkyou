"""Exercise the tilt watcher; run with hardware or pass --simulate."""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tilt
from control import DIALOGUE, IDLE, Session

HELD = (0.0, 0.0, 1.0)
FALLEN = (1.0, 0.0, 0.0)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class TiltWatcherTests(unittest.TestCase):
    def run_simulation(
        self, fall_at: float, upright_at: float | None = None, stop_at: float | None = None
    ) -> Session:
        clock = FakeClock()
        session = Session()
        session.stage = DIALOGUE

        def read() -> tuple[float, float, float]:
            if clock.now >= fall_at and (upright_at is None or clock.now < upright_at):
                return FALLEN
            return HELD

        def sleep(seconds: float) -> None:
            clock.sleep(seconds)
            if stop_at is not None and clock.now >= stop_at:
                session.stage = IDLE

        with (
            patch.object(tilt, "MIN_SECS", 2.0),
            patch.object(tilt, "LEARN_SECS", 0.5),
            patch.object(tilt, "HOLD_SECS", 0.5),
            patch.object(tilt, "ANGLE", 50.0),
        ):
            thread = tilt.watch(session, read=read, clock=clock, sleep=sleep)
            self.assertIsInstance(thread, threading.Thread)
            thread.join(timeout=2.0)
            self.assertFalse(thread.is_alive(), "simulated tilt watcher did not finish")

        return session

    def test_sustained_fall_ends_the_dialogue(self) -> None:
        print("\n[demo] Holding the vessel level, then tipping it and keeping it there...")
        session = self.run_simulation(fall_at=2.05)
        self.assertTrue(session.end.is_set())
        self.assertEqual(session.ending, "tilt")

    def test_brief_tilt_does_not_end_the_dialogue(self) -> None:
        print("\n[demo] A brief tip returns upright before the hold time elapses...")
        session = self.run_simulation(fall_at=2.05, upright_at=2.30, stop_at=3.0)
        self.assertFalse(session.end.is_set())
        self.assertEqual(session.ending, "seeker")


def hardware_demo() -> None:
    if tilt.OFF:
        raise SystemExit("Tilt ending is disabled by TILT_OFF=1.")

    session = Session()
    session.stage = DIALOGUE
    print(
        "\nHardware tilt test: keep the sensor still, then tilt it at least 50° "
        "and hold it there for 1 second."
    )
    print("The 3-minute minimum dialogue time is shortened to 5 seconds for this test.")

    with (
        patch.object(tilt, "MIN_SECS", 5.0),
        patch.object(tilt, "HOLD_SECS", 1.0),
        patch.object(tilt, "ANGLE", 50.0),
    ):
        thread = tilt.watch(session)
        if thread is None:
            raise SystemExit("Tilt watcher did not start; check the sensor connection.")

        try:
            thread.join(timeout=0.2)
            if not thread.is_alive():
                raise SystemExit("Tilt watcher stopped before the test began; check its sensor error above.")

            print("Learning the held position; keep the sensor still...")
            time.sleep(1.2)
            print("Held position learned. Starting the 5-second dialogue countdown.")
            for remaining in range(5, 0, -1):
                print(f"  {remaining}")
                time.sleep(1)

            print("Tilt it now and keep it tilted...")
            if not session.end.wait(timeout=30):
                raise AssertionError("No sustained tilt was detected within 30 seconds.")
            if session.ending != "tilt":
                raise AssertionError(f"Unexpected ending: {session.ending}")
            print("Hardware test passed: the sustained tilt triggered the ending.")
        finally:
            if thread.is_alive():
                session.abort.set()
                thread.join(timeout=2)


if __name__ == "__main__":
    if sys.argv[1:] == ["--simulate"]:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    elif not sys.argv[1:]:
        hardware_demo()
    else:
        raise SystemExit(f"Usage: {sys.argv[0]} [--simulate]")
