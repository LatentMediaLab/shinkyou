"""
The Entity's words carried to the Mac (echo_server/), so it may answer them with
echoes on the speakers around the room.

Each message goes in order, on a thread of its own, and never holds the ritual,
save prepare() and release(): the echo is made and held before the Entity's
voice is drawn, and let loose as that voice begins.
Without ECHO_HOST, or with the Mac out of reach, the Entity simply speaks alone.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from dataclasses import dataclass, field

import httpx

HOST = os.getenv("ECHO_HOST", "").strip().rstrip("/")   # "mymac.local:8765", or with http://
BASE_URL = HOST if "://" in HOST else f"http://{HOST}"
TIMEOUT = 3.0
TRIES = 3          # ~1 s and 2 s apart: long enough for the Wi-Fi to blink and return
# A held echo's answer comes when it is made, or when the Mac gives it up at its
# deadline: these seconds more are the way back.
FIRST_MARGIN_SECS = 5.0


@dataclass
class Message:
    path: str
    body: dict
    done: threading.Event | None = None
    # A held echo: the moment (time.monotonic) by which it must be made, or never.
    deadline: float | None = None
    once: bool = False   # asked once, never again: late, it would come after the voice
    reply: dict | None = field(default=None)


_outbox: queue.Queue[Message] = queue.Queue()
_worker: threading.Thread | None = None
_unreachable = False   # said once, not with every message
# This ritual's /start, kept until the Mac has it: without it the Mac ignores all
# else, so it is sent again before the next message, and the echo joins late
# rather than never.
_pending_start: dict | None = None


def _post(client: httpx.Client, path: str, body: dict, wait: float | None = None) -> dict | None:
    # The Mac's answer, or None. wait: asked once only, waiting so long for the
    # answer; asked again, the echo might sound after the Entity has begun.
    global _unreachable
    for attempt in range(1, TRIES + 1):
        try:
            response = client.post(path, json=body, timeout=TIMEOUT if wait is None else wait)
            response.raise_for_status()
            if _unreachable:
                print("  [the echo is reached again]")
            _unreachable = False
            return response.json() if response.content else {}
        except Exception as e:
            if attempt < TRIES and wait is None:
                time.sleep(attempt)
                continue
            if wait is not None and not isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
                print(f"  [the echo did not answer in time ({type(e).__name__})]")
                return None
            if not _unreachable:
                print(f"  [the echo is out of reach — the Entity speaks alone ({type(e).__name__})]")
            _unreachable = True
    return None


def _deliver(client: httpx.Client, message: Message) -> None:
    global _pending_start
    path, body = message.path, message.body
    if path == "/start":
        _pending_start = body
        if _post(client, path, body) is not None:
            _pending_start = None
        return
    if _pending_start is not None:
        if path == "/end":
            _pending_start = None   # the Mac never knew this ritual
            return
        if _post(client, "/start", _pending_start) is None:
            return                  # still out of reach: this one is lost
        _pending_start = None
        print("  [the echo joins late]")
    if message.once:
        message.reply = _post(client, path, body, wait=TIMEOUT)
        return
    if message.deadline is None:
        message.reply = _post(client, path, body)
        return
    # Measured from now, not from when it was asked: it may have waited its turn.
    by = message.deadline - time.monotonic()
    if by > 1.0:
        message.reply = _post(client, path, {**body, "by": by}, wait=by + FIRST_MARGIN_SECS)


def _run() -> None:
    with httpx.Client(base_url=BASE_URL, timeout=TIMEOUT) as client:
        while True:
            message = _outbox.get()
            try:
                _deliver(client, message)
            finally:
                if message.done is not None:
                    message.done.set()


def _send(message: Message, wait: float = 0.0) -> dict | None:
    global _worker
    if not HOST:
        return None
    if _worker is None:
        _worker = threading.Thread(target=_run, daemon=True)
        _worker.start()
    if wait:
        message.done = threading.Event()
    _outbox.put(message)
    if message.done is not None:
        message.done.wait(wait)
    return message.reply


def start(voice_id: str, language: str) -> None:
    # A ritual begins: the echo will speak in this borrowed voice.
    _send(Message("/start", {"voice_id": voice_id, "language": language}))


def utter(text: str) -> None:
    _send(Message("/utter", {"text": text}))


def prepare(text: str, hold: str, by: float) -> float | None:
    """
    The echo of text, made on the Mac and held there unheard by the name hold,
    until release(hold). Waits until it is made, and returns how many seconds it
    sounds; None if there is no echo, or none could be made within by seconds
    (it is then never heard).
    """
    deadline = time.monotonic() + by
    reply = _send(
        Message("/utter", {"text": text, "hold": hold}, deadline=deadline),
        wait=by + FIRST_MARGIN_SECS + 1.0,
    )
    secs = (reply or {}).get("secs")
    return float(secs) if secs else None


def release(hold: str) -> bool:
    """
    The Entity's voice begins: the echoes of the answers before fall away, and
    the echo held by hold sounds, looping until the next. Waits until the Mac has
    it, so the echo is never behind the voice. Whether that echo sounds.
    """
    reply = _send(Message("/release", {"hold": hold}, once=True), wait=TIMEOUT + 1.0)
    return bool((reply or {}).get("secs"))


def fade(secs: float) -> None:
    # The farewell bells: the echoes fall silent over secs.
    _send(Message("/fade", {"secs": secs}))


def end() -> None:
    # The ritual is over. Waits, briefly, until the Mac has heard, so no echo is
    # made once the voice is returned.
    _send(Message("/end", {}), wait=TRIES * (TIMEOUT + 2.0))
    report()


def report() -> None:
    # What became of this ritual's echoes, as the Mac tells it — its failures too,
    # which would otherwise be seen only on the Mac.
    if not HOST:
        return
    try:
        log = httpx.get(f"{BASE_URL}/status", timeout=TIMEOUT).json().get("log", [])
    except Exception as e:
        print(f"  [the echo gives no account ({type(e).__name__})]")
        return
    print("  [the echo's account:]")
    for line in log or ["(nothing: it never knew this ritual)"]:
        print(f"    {line}")
