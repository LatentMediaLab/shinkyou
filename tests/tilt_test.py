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
        print("\n[demo] Holding the vessel level, then tipping it and keeping it there...")
        session = self.run_simulation(fall_at=5.05)
        self.assertTrue(session.end.is_set())
        self.assertEqual(session.ending, "tilt")

    def test_brief_tilt_does_not_end_the_dialogue(self) -> None:
        print("\n[demo] A brief tip returns upright before the hold time elapses...")
        session = self.run_simulation(fall_at=5.05, upright_at=5.30, stop_at=6.0)
        self.assertFalse(session.end.is_set())
        self.assertEqual(session.ending, "seeker")


def hardware_demo() -> None:
    if tilt.OFF:
        raise SystemExit("Tilt ending is disabled by TILT_OFF=1.")

    session = Session()
    session.stage = DIALOGUE
    print(
        "\nHardware tilt test: keep the sensor still, then tilt it at least 9° "
        "and hold it there for 3 seconds."
    )
    print("Calibration takes 3 seconds; the minimum dialogue time is shortened to 8 seconds.")

    try:
        sensor = tilt.LIS3DH()
    except Exception as e:
        raise SystemExit(f"Could not initialize the tilt sensor: {type(e).__name__}: {e}") from e

    thread: threading.Thread | None = None
    with (
        patch.object(tilt, "MIN_SECS", tilt.LEARN_SECS + 5.0),
        patch.object(tilt, "HOLD_SECS", 3.0),
        patch.object(tilt, "ANGLE", 9.0),
    ):
        try:
            thread = tilt.watch(session, read=ReportingSensor(sensor))
            if thread is None:
                raise SystemExit("Tilt watcher did not start.")
            thread.join(timeout=0.2)
            if not thread.is_alive():
                raise SystemExit("Tilt watcher stopped before the test began; check its sensor error above.")
            count_down()
            await_tilt(session, thread)
            print("Hardware test passed: the sustained tilt triggered the ending.")
        finally:
            if thread is not None and thread.is_alive():
                session.abort.set()
                thread.join(timeout=2)
            sensor.close()


class ReportingSensor:
    """The sensor's readings, each passed on, and twice a second shown with their
    angle from the held position once it is learned."""

    def __init__(self, sensor: tilt.LIS3DH) -> None:
        self.sensor = sensor
        self.learning: list[tilt.Vector] = []
        self.held: tilt.Vector | None = None
        self.learning_started: float | None = None
        self.last_report = 0.0

    def __call__(self) -> tilt.Vector:
        sample = self.sensor.read()
        now = time.monotonic()
        if self.learning_started is None:
            self.learning_started = now
        if self.held is None:
            self.learn(now, sample)
        if now - self.last_report >= 0.5:
            self.report(sample)
            self.last_report = now
        return sample

    def learn(self, now: float, sample: tilt.Vector) -> None:
        self.learning.append(sample)
        if now - self.learning_started >= tilt.LEARN_SECS:
            self.held = tilt.mean(self.learning)
            print(f"\n[tilt debug] held raw XYZ={tuple(round(v) for v in self.held)}")

    def report(self, sample: tilt.Vector) -> None:
        xyz = tuple(round(v) for v in sample)
        if self.held is None:
            details = "learning held position"
        else:
            angle = tilt.angle_between(sample, self.held)
            details = f"from held={angle:5.1f}° (trigger >= {tilt.ANGLE:.0f}°)"
        print(f"[tilt debug] raw XYZ={xyz}; {details}", flush=True)


def count_down() -> None:
    print("Learning the held position; keep the sensor still...")
    time.sleep(tilt.LEARN_SECS + 0.2)
    print("Held position learned. Starting the remaining 5-second dialogue countdown.")
    for remaining in range(5, 0, -1):
        print(f"  {remaining}")
        time.sleep(1)


def await_tilt(session: Session, thread: threading.Thread) -> None:
    print("Tilt it now and keep it tilted; watch the raw XYZ and angle readings.")
    deadline = time.monotonic() + 30
    while not session.end.wait(timeout=0.1):
        if not thread.is_alive():
            raise RuntimeError("Tilt watcher stopped; check the sensor error above.")
        if time.monotonic() >= deadline:
            raise AssertionError("No sustained tilt was detected within 30 seconds.")
    if session.ending != "tilt":
        raise AssertionError(f"Unexpected ending: {session.ending}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--simulate"]:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    elif not sys.argv[1:]:
        hardware_demo()
    else:
        raise SystemExit(f"Usage: {sys.argv[0]} [--simulate]")
