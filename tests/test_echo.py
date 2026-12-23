"""Tests for the echo made first, held, and let loose with the Entity's voice."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sound import echo
from ritual import utterance


class Mac:
    """A stand-in for the echo server: each held echo takes `making` seconds."""

    def __init__(self) -> None:
        self.making = 0.0
        self.asked: list[dict] = []
        self.held: str | None = None
        mac = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                mac.asked.append({"path": self.path, **body})
                reply = {"ok": True}
                if self.path == "/utter" and body.get("hold"):
                    time.sleep(mac.making)
                    if mac.making < body["by"]:
                        mac.held, reply["secs"] = body["hold"], 4.5
                elif self.path == "/release":
                    reply["secs"] = 4.5 if mac.held == body["hold"] else None
                    mac.held = None
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class PrepareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mac = Mac()
        echo.HOST = echo.BASE_URL = f"http://127.0.0.1:{cls.mac.server.server_port}"
        echo.FIRST_MARGIN_SECS = 0.5
        echo.start("voice", "en")

    def setUp(self) -> None:
        self.mac.making = 0.0
        self.mac.asked.clear()

    def test_the_echo_is_held_until_released_by_its_name(self) -> None:
        self.assertEqual(echo.prepare("words", "a1", by=5.0), 4.5)
        utter = self.mac.asked[-1]
        self.assertEqual((utter["path"], utter["hold"]), ("/utter", "a1"))
        self.assertLessEqual(utter["by"], 5.0)
        self.assertTrue(echo.release("a1"))
        self.assertFalse(echo.release("a1"))

    def test_an_echo_too_slow_is_given_up_in_time(self) -> None:
        self.mac.making = 3.0
        began = time.monotonic()
        self.assertIsNone(echo.prepare("words", "b2", by=1.5))
        self.assertLess(time.monotonic() - began, 1.5 + echo.FIRST_MARGIN_SECS + 1.2)


class OrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.saved = echo.prepare

    def tearDown(self) -> None:
        echo.prepare = self.saved

    def test_the_voice_is_not_asked_for_until_the_echo_is_made(self) -> None:
        asked: list[float] = []

        def speech():
            asked.append(time.monotonic())
            yield b"voice"

        made, voiced = threading.Event(), threading.Event()
        flow = utterance.held_until(made, speech(), (), voiced)
        pulled = threading.Thread(target=lambda: list(flow))
        pulled.start()
        time.sleep(0.2)
        self.assertEqual(asked, [])
        self.assertFalse(voiced.is_set())
        made.set()
        pulled.join(1.0)
        self.assertEqual(len(asked), 1)
        self.assertTrue(voiced.is_set())

    def test_a_voice_that_fails_does_not_hold_the_echo_back(self) -> None:
        def speech():
            raise RuntimeError("the voice broke")
            yield b""

        made, voiced = threading.Event(), threading.Event()
        made.set()
        with self.assertRaises(RuntimeError):
            list(utterance.held_until(made, speech(), (), voiced))
        self.assertTrue(voiced.is_set())

    def test_once_the_echo_is_made_the_voice_may_be_drawn(self) -> None:
        echo.prepare = lambda text, hold, by: time.sleep(0.2) or 4.5
        made = threading.Event()
        threading.Thread(target=utterance.prepare_echo, args=("words", "a1", made)).start()
        self.assertFalse(made.is_set())
        self.assertTrue(made.wait(1.0))

    def test_without_an_echo_the_voice_waits_for_nothing(self) -> None:
        echo.prepare = lambda text, hold, by: None
        made = threading.Event()
        utterance.prepare_echo("words", "a1", made)
        self.assertTrue(made.is_set())

    def test_a_broken_ritual_waits_for_nothing(self) -> None:
        broken = threading.Event()
        broken.set()
        began = time.monotonic()
        self.assertFalse(utterance.wait_for(threading.Event(), (broken,), 30.0))
        self.assertLess(time.monotonic() - began, 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
