"""Device-control tests for Tapo lights, runnable without hardware."""

from __future__ import annotations

import asyncio
import os
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from world import magic


class FakeLight:
    def __init__(self) -> None:
        self.brightness: list[int] = []
        self.hsv_values: list[tuple[int, int, int]] = []

    def has_feature(self, feature: str) -> bool:
        return feature in {"brightness", "hsv"}

    async def set_brightness(self, percent: int) -> None:
        self.brightness.append(percent)

    async def set_hsv(self, hue: int, saturation: int, value: int) -> None:
        self.hsv_values.append((hue, saturation, value))


class FakeDevice:
    def __init__(self, light: FakeLight) -> None:
        self.light = light
        self.modules = {object(): light}
        self.disconnect = AsyncMock()
        self.turn_on = AsyncMock()
        self.turn_off = AsyncMock()
        self.update = AsyncMock()


class TapoLightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.light = FakeLight()
        self.device = FakeDevice(self.light)
        self.kasa = types.SimpleNamespace(
            Module=types.SimpleNamespace(Light=next(iter(self.device.modules)))
        )

    def test_fades_up_and_down_in_saturated_red(self) -> None:
        async def connect(_host: str) -> FakeDevice:
            return self.device

        with (
            patch.dict(sys.modules, {"kasa": self.kasa}),
            patch.dict(magic.HOSTS, {magic.LIGHT: ["bulb"]}),
            patch.object(magic, "_connect", side_effect=connect),
            patch.object(magic, "_light_order", 7),
        ):
            asyncio.run(magic._fade_red(order=7, start=1, target=50, secs=0))
            self.assertEqual(self.light.hsv_values, [(0, 100, level) for level in range(1, 51)])

            self.light.hsv_values.clear()
            self.device.disconnect.reset_mock()
            asyncio.run(magic._fade_red(order=7, start=50, target=1, secs=0))
            self.assertEqual(self.light.hsv_values, [(0, 100, level) for level in range(50, 0, -1)])
        self.device.disconnect.assert_awaited_once()

    def test_new_light_command_cancels_a_fade(self) -> None:
        async def send_new_command(_seconds: float) -> None:
            magic._light_order += 1

        with (
            patch.dict(sys.modules, {"kasa": self.kasa}),
            patch.dict(magic.HOSTS, {magic.LIGHT: ["bulb"]}),
            patch.object(magic, "_light_order", 7),
            patch("world.magic.asyncio.sleep", side_effect=send_new_command),
            patch.object(magic, "_connect", new_callable=AsyncMock, return_value=self.device),
        ):
            asyncio.run(magic._fade_red(order=7, start=1, target=3, secs=1))

        self.assertEqual(self.light.hsv_values, [(0, 100, 1)])
        self.device.disconnect.assert_awaited_once()

    def test_turning_on_dimmable_light_sets_red_and_brightness(self) -> None:
        async def connect(_host: str) -> FakeDevice:
            return self.device

        with patch.dict(sys.modules, {"kasa": self.kasa}), patch.object(
            magic, "_connect", side_effect=connect
        ):
            asyncio.run(magic._switch_one("bulb", on=True, level=42))

        self.assertEqual(self.light.hsv_values, [(0, 100, 42)])
        self.device.turn_on.assert_not_awaited()
        self.device.disconnect.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
