"""
The Entity's presence in the room, through Tapo plugs and bulbs.

  The fans are its travel: they blow while it draws near and while it departs.
  The bulbs wait in red at 1%, rise to 50% as the Entity approaches, then
  return to red at 1% with the farewell bells.

TPLINK_LIGHT may name several devices, comma separated. Dimmable bulbs (such as
the Tapo L535E) show saturated red and are faded; plugs can only switch.

Each device is controlled on a worker thread, so the ritual never waits on a
handshake. A device unnamed or out of reach is passed over, and said so.

  TPLINK_FAN, TPLINK_LIGHT          device addresses (TPLINK_LIGHT: a, b, ...)
  TPLINK_USERNAME, TPLINK_PASSWORD  the Tapo account
"""

from __future__ import annotations

import asyncio
import os
import queue
import threading
import time
from typing import Any

FAN = "fan"
LIGHT = "light"
RED_HUE = 0
RED_SATURATION = 100
REST_LEVEL = 1
ARRIVAL_LEVEL = 10


def _hosts(value: str | None) -> list[str]:
    return [host.strip() for host in (value or "").split(",") if host.strip()]


HOSTS = {FAN: _hosts(os.getenv("TPLINK_FAN")), LIGHT: _hosts(os.getenv("TPLINK_LIGHT"))}

_outbox: queue.Queue[tuple] = queue.Queue()
_worker: threading.Thread | None = None
_light_order = 0
_light_lock = threading.Lock()


async def _connect(host: str) -> Any:
    from kasa import Discover

    dev = await Discover.discover_single(
        host,
        username=os.environ["TPLINK_USERNAME"],
        password=os.environ["TPLINK_PASSWORD"],
    )
    if dev is None:
        raise ConnectionError(f"no supported Tapo device found at {host}")
    try:
        await dev.update()
    except Exception:
        await dev.disconnect()
        raise
    return dev


def _dimmer(dev: Any) -> Any | None:
    from kasa import Module

    light = dev.modules.get(Module.Light)
    return light if light is not None and light.has_feature("brightness") else None


async def _switch_one(host: str, on: bool, level: int | None) -> None:
    dev = await _connect(host)
    try:
        light = _dimmer(dev)
        if on and light is not None and level is not None:
            if light.has_feature("hsv"):
                await light.set_hsv(RED_HUE, RED_SATURATION, level)
            else:
                print(f"  [the light at {host} cannot show red; setting brightness only]")
                await light.set_brightness(level)
        else:
            await (dev.turn_on() if on else dev.turn_off())
        await dev.update()
    finally:
        await dev.disconnect()


async def _switch(name: str, on: bool, level: int | None) -> None:
    results = await asyncio.gather(
        *(_switch_one(host, on, level) for host in HOSTS[name]), return_exceptions=True
    )
    for host, result in zip(HOSTS[name], results):
        if isinstance(result, Exception):
            print(f"  [the {name} at {host} is out of reach: {type(result).__name__}: {result}]")


DeviceEntry = tuple[str, Any]


async def _apply(
    devices: list[DeviceEntry],
    level: int,
) -> list[DeviceEntry]:
    results = await asyncio.gather(
        *(
            _dimmer(dev).set_hsv(RED_HUE, RED_SATURATION, level)
            for _, dev in devices
        ),
        return_exceptions=True,
    )
    working: list[DeviceEntry] = []
    for (host, dev), result in zip(devices, results):
        if isinstance(result, Exception):
            print(
                f"  [the light at {host} could not set red brightness to {level}%: "
                f"{type(result).__name__}: {result}]"
            )
            await _let_go(host, dev)
        else:
            working.append((host, dev))
    return working


async def _let_go(host: str, dev: Any) -> None:
    try:
        await dev.disconnect()
    except Exception as e:
        print(f"  [the light at {host} could not disconnect: {type(e).__name__}: {e}]")


async def _let_go_all(devices: list[DeviceEntry]) -> None:
    results = await asyncio.gather(
        *(dev.disconnect() for _, dev in devices), return_exceptions=True
    )
    for (host, _), result in zip(devices, results):
        if isinstance(result, Exception):
            print(f"  [the light at {host} could not disconnect: {type(result).__name__}: {result}]")


def _superseded(order: int) -> bool:
    # Whether a later fade or switch has been asked for since this one.
    with _light_lock:
        return _light_order != order


async def _wait(order: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        if _superseded(order):
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        await asyncio.sleep(min(0.1, remaining))


async def _red_light(host: str) -> DeviceEntry | None:
    # The light at host, connected, if it can show red; None, and let go, if not.
    dev = None
    try:
        dev = await _connect(host)
        light = _dimmer(dev)
        if light is None:
            await dev.disconnect()
            return None
        if not light.has_feature("hsv"):
            print(f"  [the light at {host} cannot show red and was not faded]")
            await dev.disconnect()
            return None
        return host, dev
    except Exception as e:
        if dev is not None:
            await _let_go(host, dev)
        print(f"  [the light at {host} is out of reach: {type(e).__name__}: {e}]")
        return None


async def _fade_steps(order: int, devices: list[DeviceEntry], start: int, target: int,
                      secs: float) -> None:
    # A percent at a time from start to target. A light that fails is let go of and
    # dropped from devices, in place, so the caller lets go of only the rest.
    direction = 1 if target >= start else -1
    step_count = abs(target - start)
    step_secs = secs / max(1, step_count)
    for index, percent in enumerate(range(start, target + direction, direction)):
        if _superseded(order) or not devices:
            return
        started = time.monotonic()
        devices[:] = await _apply(devices, percent)
        if not devices:
            return
        if index < step_count:
            remaining = max(0.0, step_secs - (time.monotonic() - started))
            if not await _wait(order, remaining):
                return
    print(f"  [the red light is at {target}%]")


async def _fade_red(order: int, start: int, target: int, secs: float) -> None:
    devices: list[DeviceEntry] = []
    for host in HOSTS[LIGHT]:
        entry = await _red_light(host)
        if entry is not None:
            devices.append(entry)
    if not devices:
        return
    try:
        await _fade_steps(order, devices, start, target, secs)
    finally:
        await _let_go_all(devices)


def _run() -> None:
    while True:
        job = _outbox.get()
        try:
            if job[0] == "fade":
                _, start, target, secs, order = job
                asyncio.run(_fade_red(order, start, target, secs))
            else:
                _, name, on, level = job
                asyncio.run(_switch(name, on, level))
                print(f"  [{name} {'on' if on else 'off'}]")
        except Exception as e:
            print(f"  [the room is out of reach: {type(e).__name__}: {e}]")
        finally:
            _outbox.task_done()


def _send(job: tuple) -> int:
    global _worker, _light_order
    if _worker is None:
        _worker = threading.Thread(target=_run, daemon=True)
        _worker.start()
    order = 0
    if job[0] == "fade" or job[1] == LIGHT:
        with _light_lock:
            _light_order += 1
            order = _light_order
    _outbox.put((*job, order) if job[0] == "fade" else job)
    return order


def _set(name: str, on: bool, level: int | None = None) -> None:
    if HOSTS[name]:
        _send(("switch", name, on, level))


def fans(on: bool) -> None:
    _set(FAN, on)


def lights(on: bool) -> None:
    _set(LIGHT, on, REST_LEVEL if on else None)


def arrived() -> None:
    if HOSTS[LIGHT]:
        _set(LIGHT, True, ARRIVAL_LEVEL)


def approach(secs: float) -> None:
    if HOSTS[LIGHT]:
        _send(("fade", REST_LEVEL, ARRIVAL_LEVEL, secs))


def return_to_rest(secs: float) -> None:
    if HOSTS[LIGHT]:
        _send(("fade", ARRIVAL_LEVEL, REST_LEVEL, secs))


def at_rest() -> None:
    # The room as it waits between rituals: still air, bulbs red at 1%.
    fans(False)
    lights(True)


def flush(timeout: float = 10.0) -> None:
    # Every switch sent before the program ends: once Python begins to close, the
    # devices are out of reach, and the room would stay as the ritual left it.
    deadline = time.monotonic() + timeout
    with _outbox.all_tasks_done:
        while _outbox.unfinished_tasks:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                print("  [the last switch was not heard]")
                return
            _outbox.all_tasks_done.wait(remaining)
