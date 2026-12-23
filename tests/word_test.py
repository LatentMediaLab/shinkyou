"""Tests for the god keeping its word across a conversation."""

from __future__ import annotations

import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import entity
from model_clients import QwenChatClient

GIST = "Stay with her, for a child will come to you both."
FIRST = "Stay with her. The water I promised rises where you two stand together, before the spring."


class Mind(QwenChatClient):
    """Answers in turn, the weighing of the word in turn; the limit is never touched."""

    def __init__(self, answers: list[str], weighed: list[str]) -> None:
        self.answers, self.weighed = list(answers), list(weighed)
        self.systems: list[str] = []
        self.heard: list[str] = []      # the latest words each answer was asked with
        self.shown: list[list[str]] = []   # the whole conversation each was asked with
        self.lock = threading.Lock()

    def generate(self, system, history, max_tokens, think=None) -> str:
        with self.lock:
            if system == entity.LIMIT_CHECK:
                return "none"
            if system == entity.KEEPS_WORD_CHECK:
                return self.weighed.pop(0)
            if system == entity.VOICE_CHECK:
                return "god"
            if system == entity.GIST_PROMPT:
                return GIST
            self.systems.append(system)
            self.heard.append(history[-1]["content"])
            self.shown.append([turn["content"] for turn in history])
            return self.answers.pop(0)


def conversation() -> list[dict]:
    return [
        {"role": "user", "content": entity.GREETED},
        {"role": "assistant", "content": "You were right to come. What do you carry?"},
        {"role": "user", "content": "She cannot have children. Should I stay?"},
        {"role": "assistant", "content": FIRST},
    ]


class WordTests(unittest.TestCase):
    def ask(self, mind: Mind, history: list[dict] | None = None) -> str:
        return entity.entity_answers(mind, conversation() if history is None else history,
                                     "Her womb was removed. So I should leave her?", "prayer",
                                     language="en", manner="slow, each word weighed")

    def test_a_word_taken_back_is_answered_again(self) -> None:
        mind = Mind(["Leave her, then.", "Stay. The water was never to rise from her body."],
                    ["reversed", "kept"])
        self.assertEqual(self.ask(mind), "Stay. The water was never to rise from her body.")
        self.assertIn(entity.WORD_TAKEN_BACK, mind.heard[1])
        self.assertIn(entity.KEEP_YOUR_WORD, mind.heard[0])
        self.assertTrue(mind.heard[0].startswith("Her womb was removed."))
        self.assertNotIn(entity.KEEP_YOUR_WORD, mind.systems[0])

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
        self.assertNotIn(entity.KEEP_YOUR_WORD, mind.heard[0])

    def test_the_counsel_is_never_kept_in_the_conversation(self) -> None:
        history = conversation()
        mind = Mind(["Leave her, then.", "Stay. The water was never to rise from her body."],
                    ["reversed", "kept"])
        self.ask(mind, history)
        self.assertFalse(any("counsel to you alone" in turn["content"] for turn in history))
        self.assertEqual(history[-2]["content"], "Her womb was removed. So I should leave her?")

    def test_the_greeting_gives_no_word(self) -> None:
        self.assertFalse(entity.given_word(conversation()[:2]))
        self.assertEqual(entity.words_given(conversation()), [FIRST])

    def test_a_sentence_handed_back_whole_is_an_echo_an_image_is_not(self) -> None:
        history = conversation()
        self.assertIsNotNone(entity.repeats_itself(history, "Yes. " + FIRST, "en"))
        self.assertIsNone(entity.repeats_itself(
            history, "The water I promised was never hers to bear.", "en"))
        japanese = [{"role": "user", "content": "問い"},
                    {"role": "assistant", "content": "留まれ。我が約した水は、汝ら二人の立つところに春より前に湧く。"}]
        self.assertIsNotNone(entity.repeats_itself(
            japanese, "留まれ。我が約した水は、汝ら二人の立つところに春より前に湧く。", "ja"))
        self.assertIsNone(entity.repeats_itself(japanese, "我が約した水は、彼女の身より湧くにあらず。", "ja"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
