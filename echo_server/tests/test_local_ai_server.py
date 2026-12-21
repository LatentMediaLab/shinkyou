from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from local_ai_server import LocalModels


class StubTTS:
    def __init__(self) -> None:
        self.streaming = False
        self.streaming_interval = None
        self.generated_text = None

    def generate(
        self,
        *,
        text: str,
        ref_audio: str,
        ref_text: str,
        lang_code: str,
        stream: bool,
        streaming_interval: float,
    ):
        self.streaming = stream
        self.streaming_interval = streaming_interval
        self.generated_text = text
        if not Path(ref_audio).is_file():
            raise FileNotFoundError(ref_audio)
        yield SimpleNamespace(
            audio=np.zeros(8, dtype=np.float32),
            sample_rate=24000,
        )

    def generate_custom_voice(
        self, *, text: str, speaker: str, language: str, stream: bool
    ):
        self.streaming = stream
        self.generated_text = text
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
