"""
The echo, on the Mac beside the speakers around the room. The Pi tells it what
the Entity says; it answers with echoes in the same borrowed voice. Beneath them,
from the moment it wakes, the cave sounds on every speaker.

  POST /start  {"voice_id": ..., "language": "ja"}   a ritual begins
  POST /utter  {"text": ...}                         the Entity has spoken
               {"text": ..., "hold": name, "by": 30}  the Entity will speak: the echo
                                                     is made and held, answered once
                                                     made, {"secs": its length}, or
                                                     {"secs": null} if none came by then
  POST /release {"hold": name}                       the Entity's voice begins: the last
                                                     echo falls away and the held one
                                                     loops until the next
  POST /fade   {"secs": 20}                          the farewell bells: fall silent
  POST /end    {}                                    the ritual is over
  GET  /health
  GET  /status                                       what became of this ritual's echoes

  python server.py                 the local models (local_models.py, on
                                   LOCAL_AI_PORT) and the echo, on 0.0.0.0:8765
  python server.py --echo-only     the echo alone; the models are served elsewhere
  python server.py --devices       the speakers it can see, for ECHO_OUTPUTS

The local models run in a process of their own, so their work never stills the
cave, and a fault in the speakers never silences the Entity's hearing and voice.
If they are already served on LOCAL_AI_PORT, they are used as they are;
otherwise they are started here, raised again if they fall, and stopped with
the echo.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import numpy as np
from dotenv import load_dotenv

# One .env for the Pi and the Mac, at the root of the project.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))
sys.path.insert(0, ROOT)

import sounddevice as sd

import echoes
import shards
from shared.local_clients import LocalAIClient, QwenChatClient

PORT = int(os.getenv("ECHO_PORT", "8765"))
END_FADE_SECS = 2.0
LOCAL_AI_PORT = int(os.getenv("LOCAL_AI_PORT", "8766"))
LOCAL_AI_SERVER_URL = os.getenv(
    "LOCAL_AI_SERVER_URL", f"http://127.0.0.1:{LOCAL_AI_PORT}"
)
LOCAL_MODELS_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local_models.py")
LOCAL_AI_READY_SECS = 120.0
LOCAL_AI_RESTART_SECS = 3.0


def local_ai_up() -> bool:
    try:
        response = httpx.get(
            f"{LOCAL_AI_SERVER_URL}/health",
            headers={"Authorization": f"Bearer {os.getenv('LOCAL_AI_KEY', '')}"},
            timeout=2.0,
        )
        return response.status_code == 200
    except httpx.HTTPError:
        return False


class LocalAI:
    """
    local_models.py, kept alive beside the echo: started, raised again if it
    falls, and stopped with the echo. In a session of its own, so a Ctrl-C in the
    terminal reaches only the echo, which then stops it in turn.
    """

    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.stopping = threading.Event()

    def spawn(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, LOCAL_MODELS_SCRIPT],
            cwd=os.path.dirname(LOCAL_MODELS_SCRIPT),
            start_new_session=True,
        )

    def start(self) -> None:
        self.spawn()
        print(f"  [the local models wake on :{LOCAL_AI_PORT}…]")
        deadline = time.monotonic() + LOCAL_AI_READY_SECS
        while not local_ai_up():
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"the local models would not wake (exit {self.process.returncode})"
                )
            if time.monotonic() > deadline:
                self.stop()
                raise RuntimeError(f"the local models did not answer within {LOCAL_AI_READY_SECS:.0f} s")
            time.sleep(0.5)
        print(f"  [the local models answer on :{LOCAL_AI_PORT}]")
        threading.Thread(target=self.keep, daemon=True).start()

    def keep(self) -> None:
        # Should the models fall, they are raised again: the ritual cannot go on without them.
        while not self.stopping.is_set():
            code = self.process.wait()
            if self.stopping.is_set():
                return
            print(f"  [the local models fell (exit {code}); raising them again]")
            if self.stopping.wait(LOCAL_AI_RESTART_SECS):
                return
            self.spawn()

    def stop(self) -> None:
        self.stopping.set()
        process = self.process
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        print("  [the local models are at rest]")


class Session:
    def __init__(self, voice_id: str, language: str, player: echoes.EchoPlayer) -> None:
        self.voice_id = voice_id
        self.language = language
        self.player = player
        self.closed = threading.Event()
        # The echo made and waiting for the Entity's voice: (its name, its sound)
        self.held: tuple[str, np.ndarray] | None = None
        player.reset()

    def close(self) -> None:
        # The echoes still sounding fade; the cave sounds on.
        if self.closed.is_set():
            return
        self.closed.set()
        self.player.fade_out(END_FADE_SECS)


class Echo:
    def __init__(self) -> None:
        # The local models on the Mac's own loopback, not LOCAL_AI_URL (the Pi's view).
        self.mind = QwenChatClient(base_url=LOCAL_AI_SERVER_URL)
        self.speaker = LocalAIClient(base_url=LOCAL_AI_SERVER_URL)
        self.lock = threading.Lock()
        self.session: Session | None = None
        # The speakers stay open as long as the echo wakes, the cave beneath
        self.player = echoes.EchoPlayer()
        self.player.start()

    def start(self, voice_id: str, language: str) -> None:
        with self.lock:
            if self.session is not None:
                # The Pi never ended the last (a crash, a power cut)
                self.session.close()
            echoes.LOG.clear()
            self.session = Session(voice_id, language, self.player)
        echoes.note(f"a ritual begins: {language} · speakers {echoes.ECHO_OUTPUTS}")

    def utter(self, text: str, hold: str | None = None, by: float | None = None) -> float | None:
        """
        The echo of what the Entity has said. On a thread of its own, sounding
        at once among the others; or, given a name to hold it by, made here and
        kept unheard until release(hold), as the Entity's voice begins, its
        length in seconds returned once it is made. An echo not made within by
        seconds is never heard (None), for by then the Entity speaks.
        """
        session = self.session
        if session is None or session.closed.is_set():
            return None
        deadline = None if by is None else time.monotonic() + by

        def make() -> float | None:
            try:
                try:
                    fragments = shards.shatter(self.mind, text, session.language)
                    echoes.note(f"echo shaped: {fragments[:60]!r}")
                except Exception as e:
                    # The model could not shatter it: the echo still answers, plainer.
                    fragments = shards.shatter_by_hand(text, session.language)
                    echoes.note(
                        f"echo shaped by hand ({type(e).__name__}: {str(e)[:120]}): {fragments[:60]!r}"
                    )
                if session.closed.is_set():
                    return None
                audio = echoes.distort(
                    echoes.speak(
                        self.speaker, session.voice_id, fragments, session.language
                    )
                )
                # A ritual that ended while this was shaped does not hear it
                if session.closed.is_set():
                    echoes.note("echo shaped after the ritual ended — unheard")
                    return None
                if deadline is not None and time.monotonic() > deadline:
                    echoes.note(f"echo shaped too late ({by:.0f} s) — the Entity speaks; unheard")
                    return None
                if hold is None:
                    return session.player.feed(audio)
                session.held = (hold, audio)
                secs = len(audio) / echoes.SAMPLE_RATE
                echoes.note(f"echo held for the Entity's voice — {secs:.1f}s")
                return secs
            except Exception as e:
                body = getattr(e, "body", None)
                echoes.note(f"echo failed: {type(e).__name__}: {body or e}")
                return None

        if hold is not None:
            return make()
        threading.Thread(target=make, daemon=True).start()
        return None

    def release(self, hold: str) -> float | None:
        # The Entity's voice begins: the echoes of the answers before fall away, and
        # the echo held by this name, if it was made, sounds, looping until the
        # next. Its length in seconds, or None if none was held.
        session = self.session
        if session is None or session.closed.is_set():
            return None
        held, session.held = session.held, None
        if held is None or held[0] != hold:
            session.player.fade_echoes()
            echoes.note("no echo held for this answer: the last falls silent")
            return None
        return session.player.feed(held[1], replace=True)

    def fade(self, secs: float) -> None:
        session = self.session
        if session is not None:
            session.player.fade_out(secs)

    def end(self) -> None:
        with self.lock:
            session, self.session = self.session, None
        if session is not None:
            session.close()
            echoes.note("the ritual is over")


class EchoHandler(BaseHTTPRequestHandler):
    """The echo's requests, from the Pi. handler() binds it to one Echo."""

    echo: Echo

    def reply(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.reply(200, {"ok": True, "session": self.echo.session is not None})
        elif self.path == "/status":
            self.reply(200, {"session": self.echo.session is not None, "log": list(echoes.LOG)})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        echo = self.echo
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/start":
                echo.start(body["voice_id"], body.get("language", "en"))
            elif self.path == "/utter":
                by = body.get("by")
                secs = echo.utter(
                    body["text"],
                    hold=body.get("hold"),
                    by=None if by is None else float(by),
                )
                self.reply(200, {"ok": True, "secs": secs})
                return
            elif self.path == "/release":
                self.reply(200, {"ok": True, "secs": echo.release(body["hold"])})
                return
            elif self.path == "/fade":
                echo.fade(float(body.get("secs", 20.0)))
            elif self.path == "/end":
                echo.end()
            else:
                self.reply(404, {"error": "not found"})
                return
            self.reply(200, {"ok": True})
        except Exception as e:
            self.reply(400, {"error": f"{type(e).__name__}: {e}"})

    def log_message(self, format: str, *args) -> None:
        print(f"  {self.command} {self.path}")


def handler(echo: Echo) -> type[BaseHTTPRequestHandler]:
    return type("Handler", (EchoHandler,), {"echo": echo})


def main() -> None:
    if "--devices" in sys.argv:
        print(sd.query_devices())
        return
    # A SIGTERM (launchd, kill) ends things as a Ctrl-C does, the models with them.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    local_ai: LocalAI | None = None
    if "--echo-only" in sys.argv:
        pass
    elif local_ai_up():
        print(f"  [the local models already answer on :{LOCAL_AI_PORT}; using them as they are]")
    else:
        local_ai = LocalAI()
    try:
        if local_ai is not None:
            local_ai.start()
        echo = Echo()
        server = ThreadingHTTPServer(("0.0.0.0", PORT), handler(echo))
        print(f"  [the echo listens on :{PORT} · speakers {echoes.ECHO_OUTPUTS}]")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            echo.end()
            echo.player.stop()
            print("\n  [The echo falls silent.]")
    finally:
        if local_ai is not None:
            local_ai.stop()


if __name__ == "__main__":
    main()
