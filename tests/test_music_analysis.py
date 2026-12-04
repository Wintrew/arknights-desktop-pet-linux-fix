"""Causal tempo recovery when a dense accompaniment obscures kick intervals."""
import math
import random
import unittest

from deskpet.animation.music import BeatTracker, MusicPhrases, Rhythm, choose_move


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

    def test_same_tempo_and_volume_can_call_for_different_chorus_moves(self):
        for period in (.34, .68):
            for gain in (.025, .2):
                for melodic in (False, True):
                    with self.subTest(period=period, gain=gain, melodic=melodic):
                        phrases = MusicPhrases()
                        for i in range(1200):
                            # Long notes with space between accents versus a
                            # continuous, compressed backing at the same tempo.
                            rms = gain*(1 + (.50 if melodic else .04)*math.sin(i*.058))
                            root = ((i//35) % 4)*2 if melodic else 0
                            chroma = tuple(rms*(.32 if n == root else .015) for n in range(12))
                            phrases.feed(.76, .63, .29, .18, period, True, chroma, rms)
                        self.assertEqual(phrases.lyrical, melodic)
                        self.assertFalse(phrases.calm)
                        state = Rhythm(period=period, locked=True, section="高潮", lyrical=phrases.lyrical)
                        moves = {choose_move(state, phrase) for phrase in range(32)}
                        if melodic:
                            self.assertEqual(moves, {"点额抱心", "轻轻摇头", "花瓣托颊", "侧点轻礼", "月牙侧弧", "回眸定格"})
                        else:
                            self.assertIn("应援跳", moves)

    def test_gentle_pitched_sound_nods_and_silence_clears_expression(self):
        tracker = BeatTracker()
        for i in range(550):
            rms = .10 + .008*math.sin(i*.04)
            chroma = tuple(rms*(.30 if n in (2, 7) else .01) for n in range(12))
            tracker.feed(i/100, rms, rms*.32, rms*.08, chroma)
        state = tracker.snapshot(5.49)
        self.assertTrue(state.calm)
        self.assertEqual(choose_move(state, 0), "轻轻摇头")
        for i in range(550, 700):
            tracker.feed(i/100, 0., 0., 0., (0.,)*12)
        self.assertFalse(tracker.snapshot(7.).calm)
        self.assertFalse(tracker.snapshot(7.).lyrical)

    def test_steady_broadband_noise_does_not_nod(self):
        tracker = BeatTracker()
        for i in range(500):
            tracker.feed(i/100, .12, .04, .035, (.004,)*12)
        self.assertFalse(tracker.snapshot(5.).calm)

    def test_short_tuned_drum_hits_do_not_form_a_sustained_melody(self):
        phrases = MusicPhrases()
        for i in range(800):
            rms = .5*math.exp(-(i%50)/3.)
            chroma = tuple(.01 if n in (3, 7) else .001 for n in range(12))
            phrases.feed(.25, .63, .15, float(i%50 == 0), .5, True, chroma, rms)
        self.assertFalse(phrases.calm)
        self.assertFalse(phrases.lyrical)

    def test_slow_bass_accents_and_bright_backing_stay_active_across_gains(self):
        for gain in (.04, .32):
            tracker = BeatTracker()
            for i in range(1600):
                kick = math.exp(-13*(i%80)/80)  # 75 BPM
                rms = gain*(.70 + .23*kick)
                root = (i//140)%3
                chroma = tuple(rms*(.18 if n in (root,root+4,root+7) else .015) for n in range(12))
                tracker.feed(i/100, rms, gain*(.26+.34*kick), rms*.38, chroma)
            state = tracker.snapshot(15.99)
            self.assertTrue(state.locked)
            self.assertIn(state.mood, ("轻快", "明朗"))
            self.assertFalse(state.calm)

    def test_loud_sustained_chords_do_not_imply_high_arousal(self):
        tracker = BeatTracker()
        for i in range(1200):
            rms = .35 + .02*math.sin(i*.007)
            root = (i//200)%3
            chroma = tuple(rms*(.18 if n in (root,root+3,root+7) else .015) for n in range(12))
            tracker.feed(i/100, rms, rms*.30, rms*.085, chroma)
        state = tracker.snapshot(11.99)
        self.assertGreater(state.energy, .9)
        self.assertIn(state.mood, ("低回", "舒缓"))
        self.assertTrue(state.calm)
