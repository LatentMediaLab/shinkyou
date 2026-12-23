"""
The tilt ending: the Entity leaves of its own accord when the seeker's hands let
the vessel fall.

The seeker is told to hold the device in both hands in front of them, to see the
text. Once the dialogue has lasted TILT_MIN_SECS, tipping it well away from that
held position for TILT_HOLD_SECS ends the ritual, as if the Entity had chosen to go.

The held position is learned, not assumed: the first three seconds of the dialogue
are taken as "held", so the accelerometer can sit in the case at any angle.

Hardware: SparkFun Qwiic Micro LIS3DH on I2C bus 1 (Qwiic SHIM), address 0x19
(0x18 if the ADR jumper is cut).

  TILT_MIN_SECS    the dialogue must last this long first (default 180)
  TILT_ANGLE       degrees away from the held position that count as fallen (default 9)
  TILT_HOLD_SECS   how long it must stay fallen, so a shrug does not end it (default 3)
  TILT_ADDRESS     the sensor's I2C address (default 0x19)
  TILT_OFF=1       no tilt ending at all
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable

from world.control import DIALOGUE, IDLE, Session

MIN_SECS = float(os.getenv("TILT_MIN_SECS", "180"))
ANGLE = float(os.getenv("TILT_ANGLE", "9"))
HOLD_SECS = float(os.getenv("TILT_HOLD_SECS", "3"))
ADDRESS = int(os.getenv("TILT_ADDRESS", "0x19"), 0)
OFF = os.getenv("TILT_OFF") == "1"

POLL_SECS = 0.05
LEARN_SECS = 3.0

Vector = tuple[float, float, float]


class LIS3DH:
    """The accelerometer, read raw: only the direction of gravity matters here."""

    CTRL_REG1 = 0x20
    CTRL_REG4 = 0x23
    OUT_X_L = 0x28
    WHO_AM_I = 0x0F

    def __init__(self, bus: int = 1, address: int = ADDRESS) -> None:
        from smbus2 import SMBus

        self.bus = SMBus(bus)
        self.address = address
        if self.bus.read_byte_data(address, self.WHO_AM_I) != 0x33:
            raise OSError(f"no LIS3DH at {address:#x}")
        self.bus.write_byte_data(address, self.CTRL_REG1, 0x57)  # 100 Hz, x y z on
        self.bus.write_byte_data(address, self.CTRL_REG4, 0x88)  # block update, high resolution, ±2 g

    def read(self) -> Vector:
        raw = self.bus.read_i2c_block_data(self.address, self.OUT_X_L | 0x80, 6)

        def axis(lo: int, hi: int) -> float:
            value = (hi << 8) | lo
            return float(value - 65536 if value & 0x8000 else value)

        return axis(raw[0], raw[1]), axis(raw[2], raw[3]), axis(raw[4], raw[5])

    def close(self) -> None:
        self.bus.close()


def angle_between(a: Vector, b: Vector) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    if norm == 0:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, dot / norm))))


def mean(samples: list[Vector]) -> Vector:
    n = len(samples)
    return (sum(s[0] for s in samples) / n, sum(s[1] for s in samples) / n,
            sum(s[2] for s in samples) / n)


def watch(session: Session, read: Callable[[], Vector] | None = None,
          clock: Callable[[], float] = time.monotonic,
          sleep: Callable[[float], None] = time.sleep) -> threading.Thread | None:
    """
    Watch the vessel for one ritual, on a thread of its own. When it falls, the
    session is ended as the Entity's own leaving (session.ending = "tilt").
    None if there is no sensor, or the tilt ending is off: the ritual goes on without it.
    """
    if OFF:
        return None
    sensor = None
    if read is None:
        try:
            sensor = LIS3DH()
        except Exception as e:
            print(f"  [the tilt sensor is out of reach, no tilt ending: {type(e).__name__}: {e}]")
            return None
        read = sensor.read

    def run() -> None:
        try:
            follow(session, read, clock, sleep)
        except Exception as e:
            print(f"  [the tilt sensor failed: {type(e).__name__}: {e}]")
        finally:
            if sensor is not None:
                sensor.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


class Vessel:
    """The vessel through one dialogue: its held position learned, then watched."""

    def __init__(self) -> None:
        self.began: float | None = None       # when the dialogue began
        self.learning: list[Vector] = []
        self.held: Vector | None = None
        self.fallen_since: float | None = None

    def fallen(self, now: float, sample: Vector) -> bool:
        # Whether the vessel has lain fallen for HOLD_SECS, read at now. Nothing is
        # judged while its held position is learned, nor before MIN_SECS.
        if self.began is None:
            self.began = now
        if self.held is None:
            self.learn(now, sample)
            return False
        if now - self.began < MIN_SECS:
            return False
        if angle_between(sample, self.held) < ANGLE:
            self.fallen_since = None
            return False
        if self.fallen_since is None:
            self.fallen_since = now
            return False
        return now - self.fallen_since >= HOLD_SECS

    def learn(self, now: float, sample: Vector) -> None:
        self.learning.append(sample)
        if now - self.began >= LEARN_SECS:
            self.held = mean(self.learning)
            print("  [the vessel's held position is learned]")


def follow(session: Session, read: Callable[[], Vector], clock: Callable[[], float],
           sleep: Callable[[float], None]) -> None:
    vessel = Vessel()
    seen_ritual = False

    while not (session.abort.is_set() or session.end.is_set()):
        if session.stage != IDLE:
            seen_ritual = True
        elif seen_ritual:
            return   # the ritual is over
        if session.stage == DIALOGUE and vessel.fallen(clock(), read()):
            print("\n  [The vessel falls — the Entity leaves of its own accord.]\n")
            session.ending = "tilt"
            session.end.set()
            return
        sleep(POLL_SECS)
