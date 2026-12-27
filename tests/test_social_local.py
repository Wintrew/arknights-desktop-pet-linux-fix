import random
import unittest
from collections import Counter

from deskpet.social.local import SocialMind


class LocalInteractionTest(unittest.TestCase):
    def setUp(self):
        self.cards = {
            "甲": {"traits": "轻松自信，热忱而温和", "relations": ["乙"]},
            "乙": {"traits": "冷静克制，沉默寡言"},
        }
        self.mind = SocialMind(self.cards, random.Random(291))
        self.allowed = {"wave", "nod", "greet", "high_five", "chase", "stroll"}

    def test_card_hints_change_initiative_but_are_not_relationships(self):
        a, b = self.mind.personality("甲"), self.mind.personality("乙")
        neutral = self.mind.personality("丙")
        self.assertGreater(a.initiative, neutral.initiative)
        self.assertLess(b.playfulness, neutral.playfulness)
        self.assertGreater(a.warmth, b.warmth)
        choices = [self.mind.choose("甲", "乙", self.allowed) for _ in range(500)]
        leaders = Counter(swap for op, swap in filter(None, choices))
        self.assertGreater(leaders[False], leaders[True])
        self.assertGreater(leaders[True], 0)
        self.assertIn(None, choices)
        # Proposals can be rejected or interrupted; none of these is a success.
        self.assertEqual(self.mind.affinity("甲", "乙"), 0.)
        self.assertIsNone(self.mind.buddy("甲"))

    def test_only_offered_actions_even_without_cards(self):
        self.assertIsNone(self.mind.choose("丙", "丁", set()))
        self.assertIsNone(self.mind.choose("丙", "丁", {"carry"}))
        for op in sorted(self.allowed):
            offers = {self.mind.choose("丙", "丁", {"carry", op}) for _ in range(100)}
            self.assertEqual(offers, {None, (op, False), (op, True)})

    def test_first_meeting_favors_greeting_then_varies_by_shared_history(self):
        def sample():
            proposals = (self.mind.choose("甲", "乙", self.allowed) for _ in range(500))
            return Counter(op for op, swap in filter(None, proposals))

        first = sample()
        self.assertEqual(first.most_common(1)[0][0], "greet")
        self.assertEqual(set(first), self.allowed)
        self.mind.completed("甲", "乙", "greet")
        after = sample()
        self.assertNotIn("greet", after)
        for op in ("chase", "high_five", "stroll"):
            self.assertGreater(after[op], first[op])
        self.assertGreater(self.mind.affinity("乙", "甲"), 0.)
        self.assertIsNone(self.mind.buddy("甲"))
        # Don't suppress a repeat if it is the only safe action.
        self.assertTrue(any(self.mind.choose("乙", "甲", {"greet"}) for _ in range(20)))

    def test_only_joint_successes_form_stable_mutual_buddies(self):
        for solo in ("wave", "nod", "unknown"):
            self.mind.completed("甲", "乙", solo)
        self.assertEqual(self.mind.affinity("乙", "甲"), 0.)
        self.mind.completed("乙", "甲", "chase")
        self.mind.completed("甲", "乙", "stroll")
        for action in ("greet", "high_five"):
            self.mind.completed("丙", "甲", action)
        self.assertEqual(self.mind.buddy("甲"), "乙")
        self.assertEqual(self.mind.buddy("乙"), "甲")
        self.assertIsNone(self.mind.buddy("丙"))
        for _ in range(8):
            self.mind.completed("甲", "丙", "chase")
        self.assertEqual(self.mind.buddy("甲"), "丙")
        self.assertIsNone(self.mind.buddy("乙"))
        self.assertEqual(self.mind.affinity("甲", "丙"), 1.)
        self.assertEqual(SocialMind(self.cards).affinity("甲", "丙"), 0.)

    def test_matching_display_names_do_not_create_self_buddy(self):
        for _ in range(3):
            self.mind.completed("甲", "甲", "stroll")
        self.assertIsNone(self.mind.buddy("甲"))


if __name__ == "__main__":
    unittest.main()
