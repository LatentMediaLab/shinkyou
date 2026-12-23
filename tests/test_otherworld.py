"""Tests for the echo on the Mac (otherworld/echoes.py, shards.py and server.py)."""

from __future__ import annotations

import random
import re
import sys
import time
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "otherworld"), str(ROOT)]

import echoes
import server
import shards
from shared.local_clients import QwenChatClient

ANSWER = (
    "You love her, and her barrenness does not erase that love; it deepens it. "
    "A path will open where you least expect it—through her, through others, "
    "through a child not born of her body but of your choice. Take that step."
)


class Saying(QwenChatClient):
    """Says what it is given, whatever it is asked."""

    def __init__(self, reply: str) -> None:
        self.reply = reply

    def generate(self, system, history, max_tokens, think=None) -> str:
        return self.reply


PHRASES = ["You love her", "it deepens it", "a path will open", "through her",
           "a child not born", "Take that step", "Why does she remain barren?"]


class ShatterTests(unittest.TestCase):
    def test_the_model_picks_the_phrases_and_they_are_cleaned(self) -> None:
        said = ("1. You love her\n- a path will open!\n“Take that step”\n**Why does she remain barren?**\n"
                "a path will open\nthis line is far too long to be one haunting phrase")
        self.assertEqual(shards.haunting_phrases(Saying(said), ANSWER, "en"),
                         ["You love her", "a path will open", "Take that step",
                          "Why does she remain barren?"])

    def test_too_few_phrases_is_no_echo(self) -> None:
        with self.assertRaises(ValueError):
            shards.haunting_phrases(Saying("love\nlove"), ANSWER, "en")

    def test_the_echo_is_woven_of_the_phrases_alone(self) -> None:
        words = {w for p in PHRASES for w in p.split()}
        for seed in range(50):
            echo = shards.weave(PHRASES, "en", random.Random(seed))
            self.assertLessEqual(set(echo.split()), words)
            self.assertGreaterEqual(len(echo.split()), shards.ECHO_WORDS[0])
            self.assertLess(len(echo.split()), shards.ECHO_WORDS[1] + 3 * 5)

    def test_no_two_echoes_are_alike(self) -> None:
        echoes_made = {shards.weave(PHRASES, "en", random.Random(seed)) for seed in range(20)}
        self.assertEqual(len(echoes_made), 20)

    def test_japanese_is_woven_by_characters(self) -> None:
        phrases = ["一年鳴らぬ電話", "沈黙は空ではない", "名があり", "開かれぬ扉を開けろ"]
        for seed in range(20):
            echo = shards.weave(phrases, "ja", random.Random(seed))
            self.assertGreaterEqual(len(echo.replace(" ", "")), shards.ECHO_CHARS[0])

    def test_by_hand_the_echo_is_woven_of_the_spoken_words(self) -> None:
        spoken = set(re.findall(r"[\w'’]+", ANSWER.lower()))
        self.assertLessEqual(set(shards.shatter_by_hand(ANSWER, "en").split()), spoken)


class LoopTests(unittest.TestCase):
    def player(self) -> echoes.SpeakerPlayer:
        return echoes.SpeakerPlayer(None, 1, [1.0])

    def test_an_echo_loops_until_it_is_faded_away(self) -> None:
        player = self.player()
        player.feed(0, np.ones(player.CHUNK * 3, dtype="float32"))
        player.receive(0)
        self.assertEqual([player.mix(0).max() for _ in range(5)], [1.0] * 5)
        player.fade_all(player.CHUNK * 4 / echoes.SAMPLE_RATE)
        player.receive(0)
        heard = [round(float(player.mix(0).max()), 2) for _ in range(6)]
        self.assertEqual(heard, [1.0, 0.75, 0.5, 0.25, 0.0, 0.0])
        self.assertEqual(player.layers[0], [])

    def test_a_new_echo_is_not_faded_with_the_old(self) -> None:
        player = self.player()
        player.feed(0, np.ones(player.CHUNK, dtype="float32"))
        player.fade_all(0.05)
        player.feed(0, np.full(player.CHUNK, 0.5, dtype="float32"))
        player.receive(0)
        player.mix(0)
        self.assertEqual([round(float(player.mix(0).max()), 2) for _ in range(3)], [0.5] * 3)


class StubPlayer:
    def __init__(self) -> None:
        self.fed: list[tuple[int, bool]] = []
        self.faded = 0

    def reset(self) -> None:
        pass

    def feed(self, audio: np.ndarray, replace: bool = False) -> float:
        self.fed.append((len(audio), replace))
        return len(audio) / echoes.SAMPLE_RATE

    def fade_echoes(self, secs: float = 2.0) -> None:
        self.faded += 1


class HeldEchoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.saved = shards.shatter, echoes.speak, echoes.distort
        self.slow = 0.0
        shards.shatter = lambda mind, text, language: "fragments fragments"
        echoes.speak = lambda *args: time.sleep(self.slow) or b""
        echoes.distort = lambda pcm: np.zeros(echoes.SAMPLE_RATE * 4, dtype="float32")
        self.echo = server.Echo.__new__(server.Echo)
        self.echo.mind = self.echo.speaker = None
        self.player = StubPlayer()
        self.echo.session = server.Session("voice", "en", self.player)

    def tearDown(self) -> None:
        shards.shatter, echoes.speak, echoes.distort = self.saved

    def test_a_held_echo_is_made_but_unheard_until_released(self) -> None:
        self.assertEqual(self.echo.utter("words", hold="a1", by=10.0), 4.0)
        self.assertEqual(self.player.fed, [])
        self.assertEqual(self.echo.release("a1"), 4.0)
        # It replaces what sounded before, and loops until the next.
        self.assertEqual(self.player.fed, [(echoes.SAMPLE_RATE * 4, True)])

    def test_an_echo_is_released_once_and_only_by_its_own_name(self) -> None:
        self.echo.utter("words", hold="a1", by=10.0)
        self.assertIsNone(self.echo.release("b2"))
        self.assertIsNone(self.echo.release("a1"))
        self.assertEqual(self.player.fed, [])

    def test_with_nothing_held_the_last_echo_still_falls_silent(self) -> None:
        self.assertIsNone(self.echo.release("a1"))
        self.assertEqual(self.player.faded, 1)

    def test_an_echo_made_too_late_is_never_held(self) -> None:
        self.slow = 0.3
        self.assertIsNone(self.echo.utter("words", hold="a1", by=0.1))
        self.assertIsNone(self.echo.release("a1"))
        self.assertEqual(self.player.fed, [])

    def test_other_echoes_still_sound_at_once_on_their_own_thread(self) -> None:
        self.assertIsNone(self.echo.utter("words"))
        time.sleep(0.2)
        self.assertEqual(self.player.fed, [(echoes.SAMPLE_RATE * 4, False)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
