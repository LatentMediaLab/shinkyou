from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from audio import NO_BED, _frame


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
