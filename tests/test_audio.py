from __future__ import annotations

import sys
import io
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sound.audio import NO_BED, SOUND_GAIN, _frame, trim_reference_silence


class VoiceGainTests(unittest.TestCase):
    def test_gain_boosts_voice_and_soft_limits_peaks(self) -> None:
        voice = np.array([0.25, 0.5, 1.0], dtype=np.float32)

        unchanged = _frame(NO_BED, 0, len(voice), voice, 1.0)
        boosted = _frame(NO_BED, 0, len(voice), voice, 2.0)

        np.testing.assert_allclose(unchanged[:, 0], voice)
        self.assertTrue(np.all(boosted[:2, 0] > voice[:2]))
        self.assertLess(float(np.max(np.abs(boosted))), 1.0)

    def test_gain_does_not_change_bed_without_voice(self) -> None:
        bed = np.array([0.25, 0.5], dtype=np.float32)

        mixed = _frame(bed, 0, len(bed), None, 2.0)

        np.testing.assert_allclose(mixed[:, 0], bed)

    def test_bell_and_voice_use_the_same_gain_and_limiter(self) -> None:
        samples = np.array([0.25, 0.5, 1.0], dtype=np.float32)

        bell = _frame(samples, 0, len(samples), None, 1.0, SOUND_GAIN)
        voice = _frame(NO_BED, 0, len(samples), samples, SOUND_GAIN)

        np.testing.assert_allclose(bell, voice)
        self.assertGreater(float(bell[0, 0]), float(samples[0]))
        self.assertLess(float(np.max(np.abs(bell))), 1.0)

    def test_reference_trim_removes_edge_silence_and_keeps_internal_pause(self) -> None:
        rate = 1000
        silence = np.zeros(500, dtype=np.float32)
        speech = np.full(200, 0.2, dtype=np.float32)
        audio = np.concatenate([silence, speech, silence[:200], speech, silence])
        source = io.BytesIO()
        sf.write(source, audio, rate, format="WAV", subtype="PCM_16")

        trimmed = trim_reference_silence(source.getvalue())
        result, result_rate = sf.read(io.BytesIO(trimmed), dtype="float32")

        self.assertEqual(result_rate, rate)
        self.assertGreater(len(result), 800)
        self.assertLess(len(result), len(audio))


if __name__ == "__main__":
    unittest.main(verbosity=2)
