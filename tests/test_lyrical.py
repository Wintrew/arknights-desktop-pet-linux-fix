import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from rig import Rig
from roster import ROSTER


class LyricalDanceTest(unittest.TestCase):
    def test_hands_sweep_a_full_phrase_with_both_feet_planted(self):
        for name in ROSTER:
            with self.subTest(name=name):
                rig = Rig(name)
                try:
                    rig.walk(False)
                    rig.step(.45, 0, 0., 0.)
                    feet, hands = [], []
                    for quarter in range(33):
                        beat = quarter / 4
                        height = rig.step(0., 0, 0., 0., dance=(beat, 1., 1., .8, 0., 0., 1.))
                        self.assertEqual(height, 0.)
                        feet.append(rig.support()[:2])
                        hands.append([rig.palm(i).y() for i in range(2)])
                    for foot in zip(*feet):
                        self.assertLess(max(foot)-min(foot), .2)
                    for hand in zip(*hands):
                        span = max(hand)-min(hand)
                        self.assertGreater(span, 10.)
                        self.assertLess(max(abs(a-b) for a, b in zip(hand, hand[1:])), span/4)
                        self.assertAlmostEqual(hand[0], hand[-1], delta=.1)
                finally:
                    rig.close()
