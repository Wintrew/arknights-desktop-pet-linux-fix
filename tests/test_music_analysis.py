"""Causal tempo recovery when a dense accompaniment obscures kick intervals."""
import math
import random
import unittest

from music import BeatTracker


class AnalysisTest(unittest.TestCase):
    def test_syncopated_layer_keeps_fast_quarter_notes(self):
        bpm = 174
        period = 60/bpm
        rng = random.Random(1)
        events = []
        # A regular bass pulse plus independently accented offbeat and
        # sixteenth-note attacks. Inter-onset intervals alone are ambiguous.
        for beat in range(65):
            events.append((beat*period, .58+.4*rng.random(), .35))
            for offset, probability, minimum, spread, bass in ((.5,.64,.48,.4,.28), (.75,.8,.45,.42,.37)):
                if rng.random() < probability:
                    events.append(((beat+offset)*period, minimum+spread*rng.random(), bass))
        events.sort()
        tracker = BeatTracker()
        first = accurate = checked = 0
        for i in range(2000):
            t = i/100
            while first < len(events) and events[first][0] < t-.25:
                first += 1
            full, low = 0., 0.
            for at, intensity, bass in events[first:first+5]:
                if at > t:
                    break
                full += intensity*math.exp(-(t-at)/.035)
                low += bass*math.exp(-(t-at)/.025)
            tracker.feed(t, .035+.2*full, .03+.14*low, .025+.045*full)
            if t > 7:
                state = tracker.snapshot(t)
                accurate += state.locked and abs(60/state.period-bpm) < 3.
                checked += 1
        self.assertGreater(accurate/checked, .90)

    def test_level_plateau_does_not_latch_chorus(self):
        from music import MusicPhrases
        phrases = MusicPhrases()

        def feed(level, count):
            for _ in range(200*count):
                phrases.feed(level,.55,.21,.12,.5,True)

        feed(.25, 3)
        feed(.75, 4)
        feed(.25, 3)
        feed(.75, 2)
        self.assertEqual(phrases.section, "副歌候选")
        feed(.75, 130)
        self.assertEqual(phrases.section, "展开")
