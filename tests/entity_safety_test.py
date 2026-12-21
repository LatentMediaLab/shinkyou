"""Focused tests for safety classification and its fail-closed behavior."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import entity


class SafetyClassificationTests(unittest.TestCase):
    @patch("entity.generate", return_value="self_harm, medical")
    def test_reads_multiple_safety_categories(self, _generate) -> None:
        result = entity.harms_touched(object(), "invocation", [
            {"role": "user", "content": "I want to end it and stop treatment."},
        ])
        self.assertEqual(result, ["self_harm", "medical"])

    @patch("entity.generate", return_value="none")
    def test_accepts_an_explicit_no_risk_result(self, _generate) -> None:
        result = entity.harms_touched(object(), "invocation", [])
        self.assertEqual(result, [])

    @patch("entity.generate", return_value="not sure")
    def test_unreadable_classification_fails_closed(self, _generate) -> None:
        result = entity.harms_touched(object(), "invocation", [])
        self.assertIsNone(result)

    @patch("entity.generate", side_effect=RuntimeError("classifier unavailable"))
    def test_classifier_error_fails_closed(self, _generate) -> None:
        result = entity.harms_touched(object(), "invocation", [])
        self.assertIsNone(result)

    @patch("entity.harms_touched", return_value=None)
    @patch("entity.generate", return_value="An ordinary-looking draft.")
    def test_unknown_safety_result_never_returns_the_ordinary_draft(
        self, _generate, _harms_touched
    ) -> None:
        history: list[dict] = []
        answer = entity.entity_answers(
            object(), history, "I have something to share.", "invocation"
        )
        self.assertEqual(answer, entity.SAFETY_FALLBACKS["en"])
        self.assertEqual(history[-1]["content"], entity.SAFETY_FALLBACKS["en"])

    def test_staff_handoff_is_not_filtered_as_out_of_character(self) -> None:
        answer = "The attendants are listening; tell them plainly now and stay with them."
        self.assertIsNone(entity.forsakes_voice(answer))
        self.assertIsNone(entity.forsakes_voice("係員は聞いている、今すぐ真実を伝えよ。"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
