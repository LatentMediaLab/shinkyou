"""Tests for the tilt watcher, simulated with no hardware (tools/tilt_check.py tries
the real sensor)."""

from __future__ import annotations

import os
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from world import tilt
from world.control import DIALOGUE, IDLE, Session

HELD = (0.0, 0.0, 1.0)
FALLEN = (1.0, 0.0, 1.0)  # 45 degrees from HELD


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
            patch.object(tilt, "MIN_SECS", 5.0),
            patch.object(tilt, "LEARN_SECS", 3.0),
            patch.object(tilt, "HOLD_SECS", 0.5),
            patch.object(tilt, "ANGLE", 9.0),
        ):
            thread = tilt.watch(session, read=read, clock=clock, sleep=sleep)
            self.assertIsInstance(thread, threading.Thread)
            thread.join(timeout=2.0)
            self.assertFalse(thread.is_alive(), "simulated tilt watcher did not finish")

        return session

    def test_sustained_fall_ends_the_dialogue(self) -> None:
        # Held level, then tipped and kept there.
        session = self.run_simulation(fall_at=5.05)
        self.assertTrue(session.end.is_set())
        self.assertEqual(session.ending, "tilt")

    def test_brief_tilt_does_not_end_the_dialogue(self) -> None:
        # Tipped, then upright again before the hold time elapses.
        session = self.run_simulation(fall_at=5.05, upright_at=5.30, stop_at=6.0)
        self.assertFalse(session.end.is_set())
        self.assertEqual(session.ending, "seeker")


if __name__ == "__main__":
    unittest.main(verbosity=2)
