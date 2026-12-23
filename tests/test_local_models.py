"""Tests for the Mac's local model service (echo_server/local_models.py)."""

from __future__ import annotations

import importlib.util
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

# The service's packages are installed only on the Mac (echo_server/requirements.txt).
if importlib.util.find_spec("fastapi") is None:
    raise unittest.SkipTest("the local model service runs on the Mac; fastapi is not installed")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "echo_server"))

from local_models import LocalModels


class StubTTS:
    def __init__(self) -> None:
        self.streaming = False
        self.streaming_interval = None
        self.generated_text = None
        self.max_tokens = None

    def generate(
        self,
        *,
        text: str,
        ref_audio: str,
        ref_text: str,
        lang_code: str,
        stream: bool,
        streaming_interval: float,
        max_tokens: int | None = None,
    ):
        self.streaming = stream
        self.streaming_interval = streaming_interval
        self.generated_text = text
        self.max_tokens = max_tokens
        if not Path(ref_audio).is_file():
            raise FileNotFoundError(ref_audio)
        yield SimpleNamespace(
            audio=np.zeros(8, dtype=np.float32),
            sample_rate=24000,
        )

    def generate_custom_voice(
        self, *, text: str, speaker: str, language: str, stream: bool,
        max_tokens: int | None = None,
    ):
        self.streaming = stream
        self.generated_text = text
        self.max_tokens = max_tokens
        yield SimpleNamespace(
            audio=np.zeros(8, dtype=np.float32),
            sample_rate=24000,
        )


class StubChatterbox:
    config = SimpleNamespace(model_type="chatterbox")

    def __init__(self) -> None:
        self.arguments = None

    def generate(self, **kwargs):
        self.arguments = kwargs
        if not Path(kwargs["ref_audio"]).is_file():
            raise FileNotFoundError(kwargs["ref_audio"])
        yield SimpleNamespace(
            audio=np.zeros(8, dtype=np.float32),
            sample_rate=24000,
        )


class SpeechVoiceLeaseTests(unittest.TestCase):
    def test_prewarm_loads_both_models_and_exercises_rehearsal(self) -> None:
        models = LocalModels()
        try:
            models.tts = StubTTS()
            models.rehearsal = StubTTS()

            models.prewarm_models("ja")

            self.assertEqual(models.rehearsal.generated_text, "はい。")
            self.assertTrue(models.rehearsal.streaming)
            self.assertIsNotNone(models.tts)
        finally:
            models.temp_dir.cleanup()

    def test_prewarm_voice_uses_reference_and_discards_warmup_audio(self) -> None:
        models = LocalModels()
        try:
            models.tts = StubTTS()
            voice_id = models.add_voice(b"audio", "reference")

            models.prewarm_voice(voice_id, "en")

            self.assertEqual(models.tts.generated_text, "Yes.")
            self.assertTrue(models.tts.streaming)
            self.assertEqual(models.tts.streaming_interval, 0.5)
            self.assertEqual(models.active_voice_uses, {})
        finally:
            models.temp_dir.cleanup()

    def test_voice_survives_deletion_until_stream_finishes(self) -> None:
        for cleanup in ("delete", "clear"):
            with self.subTest(cleanup=cleanup):
                models = LocalModels()
                try:
                    models.tts = StubTTS()
                    voice_id = models.add_voice(b"audio", "reference")
                    lease = models.prepare_speech(voice_id, "en")
                    self.assertIsNotNone(lease)
                    assert lease is not None
                    reference_path = lease.reference.path

                    if cleanup == "delete":
                        models.delete_voice(voice_id)
                    else:
                        models.clear_voices()

                    self.assertTrue(reference_path.is_file())
                    chunks = list(models.speech(voice_id, "spoken words", "en", lease))

                    self.assertTrue(chunks)
                    self.assertTrue(models.tts.streaming)
                    self.assertEqual(models.tts.streaming_interval, 0.5)
                    self.assertFalse(reference_path.exists())
                    models.release_speech_lease(lease)
                finally:
                    models.temp_dir.cleanup()

    def test_speech_may_not_run_far_past_its_words(self) -> None:
        # The checkpoint's own limit is eleven minutes; looping text reached it.
        models = LocalModels()
        try:
            models.tts = StubTTS()
            models.rehearsal = StubTTS()
            voice_id = models.add_voice(b"audio", "reference")
            words = "love her love her barrenness does not erase love " * 2   # 18 words
            list(models.speech(voice_id, words, "en", models.prepare_speech(voice_id, "en")))
            list(models.speech("rehearsal", "はい、聞こえます。", "ja"))

            # 18 words take about 8s to say: at most 5 + 3×8.1s, at 12.5 codes a second
            self.assertEqual(models.tts.max_tokens, int((5.0 + 3.0 * 0.45 * 18) * 12.5))
            self.assertLess(models.tts.max_tokens, 8192 // 10)
            self.assertEqual(models.rehearsal.max_tokens, int((5.0 + 3.0 * 0.2 * 9) * 12.5))
        finally:
            models.temp_dir.cleanup()

    def test_rehearsal_speech_streams(self) -> None:
        models = LocalModels()
        try:
            models.rehearsal = StubTTS()
            chunks = list(models.speech("rehearsal", "spoken words", "en"))

            self.assertTrue(chunks)
            self.assertTrue(models.rehearsal.streaming)
        finally:
            models.temp_dir.cleanup()

    def test_chatterbox_uses_multilingual_reference_api(self) -> None:
        models = LocalModels()
        try:
            models.tts = StubChatterbox()
            voice_id = models.add_voice(b"audio", "reference")
            lease = models.prepare_speech(voice_id, "ja")
            assert lease is not None

            chunks = list(models.speech(voice_id, "spoken words", "ja", lease))

            self.assertTrue(chunks)
            self.assertEqual(models.tts.arguments["lang_code"], "ja")
            self.assertEqual(
                models.tts.arguments["ref_audio"], str(lease.reference.path)
            )
            self.assertNotIn("stream", models.tts.arguments)
            self.assertNotIn("ref_text", models.tts.arguments)

            models.prewarm_voice(voice_id, "ja")

            self.assertEqual(models.tts.arguments["text"], "はい。")
            self.assertEqual(models.tts.arguments["lang_code"], "ja")
        finally:
            models.temp_dir.cleanup()


class StubThreadBoundTTS:
    """Like MLX: fails if one generation is advanced from more than one thread."""

    def __init__(self, chunks: int = 6) -> None:
        self.chunks = chunks
        self.threads: set[int] = set()
        self.closed = threading.Event()

    def generate(self, **kwargs):
        try:
            for _ in range(self.chunks):
                self.threads.add(threading.get_ident())
                if len(self.threads) > 1:
                    raise RuntimeError("There is no Stream(gpu, 10) in current thread.")
                yield SimpleNamespace(audio=np.zeros(8, dtype=np.float32), sample_rate=24000)
        finally:
            self.closed.set()


class SpeechThreadTests(unittest.TestCase):
    def test_speech_is_made_on_one_thread_however_it_is_drawn(self) -> None:
        # Starlette draws each chunk on whichever worker thread is free.
        models = LocalModels()
        try:
            models.tts = StubThreadBoundTTS()
            voice_id = models.add_voice(b"audio", "reference")
            lease = models.prepare_speech(voice_id, "en")
            stream = models.speech(voice_id, "spoken words", "en", lease)
            drawn: list[bytes] = []
            while True:
                result: list = []
                drawer = threading.Thread(target=lambda: result.append(next(stream, None)))
                drawer.start()
                drawer.join()
                if result[0] is None:
                    break
                drawn.append(result[0])

            self.assertEqual(len(drawn), 6)
            self.assertEqual(len(models.tts.threads), 1)
            self.assertEqual(models.active_voice_uses, {})
        finally:
            models.temp_dir.cleanup()

    def test_a_listener_who_leaves_frees_the_voice_and_the_next_speech(self) -> None:
        models = LocalModels()
        try:
            models.tts = StubThreadBoundTTS(chunks=1000)
            voice_id = models.add_voice(b"audio", "reference")
            lease = models.prepare_speech(voice_id, "en")
            stream = models.speech(voice_id, "spoken words", "en", lease)
            next(stream)
            stream.close()   # the listener is gone

            self.assertTrue(models.tts.closed.wait(5))
            # The speech thread and its lock are free: the next speech is made.
            models.tts = StubTTS()
            again = models.prepare_speech(voice_id, "en")
            self.assertTrue(list(models.speech(voice_id, "more words", "en", again)))
            self.assertEqual(models.active_voice_uses, {})
        finally:
            models.temp_dir.cleanup()


class StubOllama:
    """Answers /api/chat in turn from replies, and keeps what it was asked."""

    def __init__(self, *replies: tuple[str, str]) -> None:
        self.replies = list(replies)   # (content, done_reason)
        self.asked: list[dict] = []

    def post(self, url: str, json: dict, timeout=None):
        self.asked.append(json)
        content, reason = self.replies.pop(0)
        body = {"message": {"role": "assistant", "content": content}, "done_reason": reason}
        return SimpleNamespace(is_error=False, json=lambda: body, text="")


class ChatTests(unittest.TestCase):
    def ask(self, ollama: StubOllama, max_tokens: int = 200, think=None) -> dict:
        import local_models
        request = local_models.ChatRequest(model="qwen3:14b", system="s", max_tokens=max_tokens,
                                           messages=[{"role": "user", "content": "q"}], think=think)
        real = local_models.httpx.post
        local_models.httpx.post = ollama.post
        try:
            return local_models.chat(request)
        finally:
            local_models.httpx.post = real

    def test_thinking_has_room_beyond_the_answer(self) -> None:
        import local_models
        ollama = StubOllama(("Whole.", "stop"))
        self.assertEqual(self.ask(ollama), {"text": "Whole.", "truncated": False})
        self.assertEqual(ollama.asked[0]["think"], "low")
        self.assertEqual(ollama.asked[0]["options"]["num_predict"], 200 + local_models.THINK_ROOM)

    def test_an_answer_cut_short_by_thought_is_asked_again_without_it(self) -> None:
        ollama = StubOllama(("You would ask whether, but", "length"), ("Whole at last.", "stop"))
        self.assertEqual(self.ask(ollama), {"text": "Whole at last.", "truncated": False})
        self.assertEqual([a["think"] for a in ollama.asked], ["low", False])

    def test_no_thought_no_second_asking(self) -> None:
        ollama = StubOllama(("A long list cut", "length"))
        self.assertEqual(self.ask(ollama, max_tokens=900, think=False),
                         {"text": "A long list cut", "truncated": True})
        self.assertEqual(len(ollama.asked), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
