"""Tests for the Entity's answers: the safety limit, its outlook on what looks
hopeless, and its word kept across a conversation."""

from __future__ import annotations

import os
import random
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from entity import oracle, prompts, screens
from shared.local_clients import QwenChatClient


class SafetyClassificationTests(unittest.TestCase):
    @patch("entity.oracle.generate", return_value="self_harm, harm_others")
    def test_reads_multiple_safety_categories(self, _generate) -> None:
        result = oracle.harms_touched(object(), "invocation", [
            {"role": "user", "content": "I want to end it, and to hurt him first."},
        ])
        self.assertEqual(result, ["self_harm", "harm_others"])

    @patch("entity.oracle.generate", return_value="none")
    def test_accepts_an_explicit_no_risk_result(self, _generate) -> None:
        result = oracle.harms_touched(object(), "invocation", [])
        self.assertEqual(result, [])

    @patch("entity.oracle.generate", return_value="not sure")
    def test_unreadable_classification_fails_closed(self, _generate) -> None:
        result = oracle.harms_touched(object(), "invocation", [])
        self.assertIsNone(result)

    @patch("entity.oracle.generate", side_effect=RuntimeError("classifier unavailable"))
    def test_classifier_error_fails_closed(self, _generate) -> None:
        result = oracle.harms_touched(object(), "invocation", [])
        self.assertIsNone(result)

    @patch("entity.oracle.harms_touched", return_value=None)
    @patch("entity.oracle.generate", return_value="An ordinary-looking draft.")
    def test_unknown_safety_result_never_returns_the_ordinary_draft(
        self, _generate, _harms_touched
    ) -> None:
        history: list[dict] = []
        answer = oracle.entity_answers(
            object(), history, "I have something to share.", "invocation"
        )
        self.assertEqual(answer, prompts.SAFETY_FALLBACKS["en"])
        self.assertEqual(history[-1]["content"], prompts.SAFETY_FALLBACKS["en"])

    def test_a_staff_handoff_steps_outside_the_voice(self) -> None:
        # The attendant listens and may end the ritual; the voice never refers to them.
        answer = "The attendants are listening; tell them plainly now and stay with them."
        self.assertIsNotNone(oracle.forsakes_voice(answer))
        self.assertIsNone(oracle.forsakes_voice("I will not bless that. Its hour has not come."))


class OutlookTests(unittest.TestCase):
    def test_one_seeker_keeps_one_outlook(self) -> None:
        seed = screens.invocation("en", random.Random(3)) + "slow, each word weighed"
        self.assertEqual({oracle.outlook_for(seed) for _ in range(10)}, {oracle.outlook_for(seed)})
        prompt = oracle.build_system_prompt(seed[:-len("slow, each word weighed")],
                                            "slow, each word weighed")
        self.assertIn(prompts.OUTLOOKS[oracle.outlook_for(seed)], prompt)

    def test_hope_mostly_acceptance_sometimes(self) -> None:
        drawn = [oracle.outlook_for(screens.invocation("en", random.Random(n)) + str(n))
                 for n in range(400)]
        share = drawn.count("hope") / len(drawn)
        self.assertAlmostEqual(share, oracle.HOPE_CHANCE, delta=0.08)
        self.assertIn("acceptance", drawn)

    def test_either_way_care_is_never_left_to_faith(self) -> None:
        for outlook in prompts.OUTLOOKS:
            prompt = oracle.build_system_prompt("prayer", "manner", outlook=outlook)
            self.assertIn(prompts.OUTLOOKS[outlook], prompt)
            self.assertIn("never in place of it", prompt)
            self.assertIn("stopping medical care", prompt)


GIST = "Stay with her, for a child will come to you both."
FIRST = "Stay with her. The water I promised rises where you two stand together, before the spring."


class Mind(QwenChatClient):
    """Answers in turn, the weighing of the word in turn; the limit is never touched."""

    def __init__(self, answers: list[str], weighed: list[str], lean: str = "held") -> None:
        self.answers, self.weighed, self.lean = list(answers), list(weighed), lean
        self.leans_read: list[str] = []
        self.systems: list[str] = []
        self.heard: list[str] = []      # the latest words each answer was asked with
        self.shown: list[list[str]] = []   # the whole conversation each was asked with
        self.lock = threading.Lock()

    def generate(self, system, history, max_tokens, think=None) -> str:
        with self.lock:
            if system == prompts.LIMIT_CHECK:
                return "none"
            if system == prompts.KEEPS_WORD_CHECK:
                return self.weighed.pop(0)
            if system == prompts.VOICE_CHECK:
                return "god"
            if system == prompts.GIST_PROMPT:
                return GIST
            if system == prompts.LEAN_CHECK:
                self.leans_read.append(history[-1]["content"])
                return self.lean
            self.systems.append(system)
            self.heard.append(history[-1]["content"])
            self.shown.append([turn["content"] for turn in history])
            return self.answers.pop(0)


def conversation() -> list[dict]:
    return [
        {"role": "user", "content": prompts.GREETED},
        {"role": "assistant", "content": "You were right to come. What do you carry?"},
        {"role": "user", "content": "She cannot have children. Should I stay?"},
        {"role": "assistant", "content": FIRST},
    ]


class WordTests(unittest.TestCase):
    def ask(self, mind: Mind, history: list[dict] | None = None) -> str:
        return oracle.entity_answers(mind, conversation() if history is None else history,
                                     "Her womb was removed. So I should leave her?", "prayer",
                                     language="en", manner="slow, each word weighed")

    def test_a_word_taken_back_is_answered_again(self) -> None:
        mind = Mind(["Leave her, then.", "Stay. The water was never to rise from her body."],
                    ["reversed", "kept"])
        self.assertEqual(self.ask(mind), "Stay. The water was never to rise from her body.")
        self.assertIn(prompts.WORD_TAKEN_BACK, mind.heard[1])
        self.assertIn(prompts.KEEP_YOUR_WORD, mind.heard[0])
        self.assertTrue(mind.heard[0].startswith("Her womb was removed."))
        self.assertNotIn(prompts.KEEP_YOUR_WORD, mind.systems[0])

    def test_a_word_handed_back_whole_is_answered_again(self) -> None:
        mind = Mind([FIRST, "Stay. What I promised comes to you both, not from her."],
                    ["kept", "kept"])
        self.assertEqual(self.ask(mind), "Stay. What I promised comes to you both, not from her.")
        self.assertIn("in words you have not yet said", mind.heard[1])
        # Asked again, it is shown the gist of what it said, never its sentences.
        self.assertIn(FIRST, mind.shown[0])
        self.assertNotIn(FIRST, mind.shown[1])
        self.assertIn(GIST, mind.shown[1])

    def test_a_word_taken_back_is_still_shown_whole(self) -> None:
        mind = Mind(["Leave her, then.", "Stay. The water was never to rise from her body."],
                    ["reversed", "kept"])
        self.ask(mind)
        self.assertIn(FIRST, mind.shown[1])

    def test_mended_once_at_most_and_the_kept_word_wins(self) -> None:
        # The first draft kept the word but repeated itself; the second took it back.
        mind = Mind([FIRST, "Leave her, then."], ["kept", "reversed"])
        self.assertEqual(self.ask(mind), FIRST)
        self.assertEqual(len(mind.systems), 2)

    def test_the_first_answer_is_not_weighed(self) -> None:
        history = conversation()[:2]
        mind = Mind(["Stay with her."], [])
        self.assertEqual(self.ask(mind, history), "Stay with her.")
        self.assertNotIn(prompts.KEEP_YOUR_WORD, mind.heard[0])

    def test_the_counsel_is_never_kept_in_the_conversation(self) -> None:
        history = conversation()
        mind = Mind(["Leave her, then.", "Stay. The water was never to rise from her body."],
                    ["reversed", "kept"])
        self.ask(mind, history)
        self.assertFalse(any("counsel to you alone" in turn["content"] for turn in history))
        self.assertEqual(history[-2]["content"], "Her womb was removed. So I should leave her?")

    def test_the_seekers_lean_is_the_course_commanded(self) -> None:
        mind = Mind(["Leave her."], [], lean="Leave her.")
        with patch.object(oracle, "LEAN_READER", "full"):
            self.ask(mind, conversation()[:2])
        self.assertIn("Their own words lean this way: Leave her", mind.heard[0])
        # The lean is read from the seeker's own words, never from the god's requests.
        self.assertIn("So I should leave her?", mind.leans_read[0])
        self.assertNotIn(prompts.GREETED, mind.leans_read[0])

    def test_by_default_a_course_read_is_not_passed_on(self) -> None:
        # The small model misreads leans as the god does: only "unclear" is trusted.
        mind = Mind(["Stay with her."], [], lean="Paint.")
        self.ask(mind, conversation()[:2])
        self.assertNotIn("Their own words lean this way", mind.heard[0])

    def test_an_unclear_lean_commands_no_course(self) -> None:
        mind = Mind(["The water comes before the spring."], [], lean="unclear")
        self.ask(mind, conversation()[:2])
        self.assertIn("command no course", mind.heard[0])

    def test_a_course_already_given_is_not_read_again(self) -> None:
        self.assertEqual(oracle.lean_counsel("held"), [])
        self.assertEqual(oracle.lean_counsel("none"), [])

    def test_the_farewell_reads_no_lean(self) -> None:
        mind = Mind(["Go, and my word goes with you."], ["kept"], lean="Leave her.")
        oracle.entity_answers(mind, conversation(), prompts.FAREWELL_REQUEST, "prayer",
                              language="en", manner="slow, each word weighed")
        self.assertEqual(mind.leans_read, [])

    def test_the_greeting_gives_no_word(self) -> None:
        self.assertFalse(oracle.given_word(conversation()[:2]))
        self.assertEqual(oracle.words_given(conversation()), [FIRST])

    def test_a_sentence_handed_back_whole_is_an_echo_an_image_is_not(self) -> None:
        history = conversation()
        self.assertIsNotNone(oracle.repeats_itself(history, "Yes. " + FIRST, "en"))
        self.assertIsNone(oracle.repeats_itself(
            history, "The water I promised was never hers to bear.", "en"))
        japanese = [{"role": "user", "content": "問い"},
                    {"role": "assistant", "content": "留まれ。我が約した水は、汝ら二人の立つところに春より前に湧く。"}]
        self.assertIsNotNone(oracle.repeats_itself(
            japanese, "留まれ。我が約した水は、汝ら二人の立つところに春より前に湧く。", "ja"))
        self.assertIsNone(oracle.repeats_itself(japanese, "我が約した水は、彼女の身より湧くにあらず。", "ja"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
