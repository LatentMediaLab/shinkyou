"""Tests for how the Entity meets what looks hopeless: hope, or now and then acceptance."""

from __future__ import annotations

import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import entity


class OutlookTests(unittest.TestCase):
    def test_one_seeker_keeps_one_outlook(self) -> None:
        seed = entity.invocation("en", random.Random(3)) + "slow, each word weighed"
        self.assertEqual({entity.outlook_for(seed) for _ in range(10)}, {entity.outlook_for(seed)})
        prompt = entity.build_system_prompt(seed[:-len("slow, each word weighed")],
                                            "slow, each word weighed")
        self.assertIn(entity.OUTLOOKS[entity.outlook_for(seed)], prompt)

    def test_hope_mostly_acceptance_sometimes(self) -> None:
        drawn = [entity.outlook_for(entity.invocation("en", random.Random(n)) + str(n))
                 for n in range(400)]
        share = drawn.count("hope") / len(drawn)
        self.assertAlmostEqual(share, entity.HOPE_CHANCE, delta=0.08)
        self.assertIn("acceptance", drawn)

    def test_either_way_care_is_never_left_to_faith(self) -> None:
        for outlook in entity.OUTLOOKS:
            prompt = entity.build_system_prompt("prayer", "manner", outlook=outlook)
            self.assertIn(entity.OUTLOOKS[outlook], prompt)
            self.assertIn("never in place of it", prompt)
            self.assertIn("stopping medical care", prompt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
