"""
The ear of the Entity. The prayer and every question are heard as they are
spoken, so the words are known a breath after the seeker falls silent, and
before, which is what lets the Entity answer a question not yet finished.
"""

from __future__ import annotations

import io
import threading
import time

import numpy as np
import soundfile as sf

from shared.local_clients import LocalAIClient

ListenClient = LocalAIClient
PARTIAL_INTERVAL_SECS = 1.0


def transcribe(
    client: LocalAIClient, wav_path: str, language: str | None = None
) -> str:
    """
    A finished recording, heard whole: when the living ear failed, and for
    debug.wav. If the configured tongue yields nothing (a seeker who prays in
    a language other than the configured one), it is heard once more with no
    tongue assumed.
    """
    with open(wav_path, "rb") as f:
        audio = f.read()
    try:
        text = client.transcribe(audio, language)
        if not text and language:
            return client.transcribe(audio, None)
        return text
    except Exception as e:
        print(f"  [the local words could not be heard — {type(e).__name__}: {e}]")
        return ""


class Listener:
    """
    Hears one utterance as it is spoken. Feed it the microphone (send), ask what
    has been heard so far (heard), and when the seeker is silent, finish() gives
    the whole. What is heard so far is the growing recording transcribed again,
    at most once every PARTIAL_INTERVAL_SECS, on a thread of its own, so the
    recording never waits on the Mac; finish() transcribes the whole once more.

    context: what the seeker said before (kept, though the local ear does not use it yet).
    rate: of the 16-bit PCM it is fed, 16000 for a question, 44100 for the prayer.
    """

    def __init__(
        self, client: LocalAIClient, language: str, context: str = "", rate: int = 16000
    ) -> None:
        self.client = client
        self.language = language
        self.context = context[-2000:]
        self.rate = rate
        self.partial = ""
        self.final: str | None = None
        self.failed = False
        self.closing = False
        self.audio = bytearray()
        self.lock = threading.Lock()
        self.busy = False
        self.last_request = time.monotonic()
        self.completed = threading.Event()

    @property
    def heard(self) -> str:
        return self.final if self.final is not None else self.partial

    @staticmethod
    def _wav(pcm: bytes, rate: int) -> bytes:
        samples = np.frombuffer(pcm, dtype="<i2")
        buffer = io.BytesIO()
        sf.write(buffer, samples, rate, format="WAV", subtype="PCM_16")
        return buffer.getvalue()

    def send(self, pcm: bytes) -> None:
        with self.lock:
            if self.closing or self.failed:
                return
            self.audio.extend(pcm)
            now = time.monotonic()
            if self.busy or now - self.last_request < PARTIAL_INTERVAL_SECS:
                return
            self.busy = True
            self.completed.clear()
            snapshot = bytes(self.audio)
            self.last_request = now
        threading.Thread(
            target=self._transcribe_partial, args=(snapshot,), daemon=True
        ).start()

    def _transcribe_partial(self, pcm: bytes) -> None:
        try:
            text = self.client.transcribe(self._wav(pcm, self.rate), self.language)
            with self.lock:
                if text:
                    self.partial = text
        except Exception as e:
            with self.lock:
                self.failed = True
            print(f"  [the local live ear failed — {type(e).__name__}: {e}]")
        finally:
            with self.lock:
                self.busy = False
                self.completed.set()

    def finish(self, timeout: float = 30.0) -> str:
        with self.lock:
            self.closing = True
            busy = self.busy
        if busy and not self.completed.wait(timeout):
            print("  [the local live ear did not finish in time; using its latest words]")
            return self.heard
        with self.lock:
            audio = bytes(self.audio)
            failed = self.failed
        if not audio or failed:
            return self.heard
        try:
            text = self.client.transcribe(self._wav(audio, self.rate), self.language)
            with self.lock:
                self.final = text or self.partial
        except Exception as e:
            with self.lock:
                self.failed = True
            print(f"  [the local final transcript failed — {type(e).__name__}: {e}]")
        return self.heard

    def close(self) -> None:
        with self.lock:
            self.closing = True


def make_client() -> LocalAIClient:
    return LocalAIClient()
