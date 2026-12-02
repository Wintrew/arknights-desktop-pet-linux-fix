import math
import os
import unittest
from types import SimpleNamespace
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from music import BeatTracker, Rhythm
from pet import Amiya


class MusicTest(unittest.TestCase):
    def test_tempo_and_phase_across_dynamic_range(self):
        for bpm in (80, 100, 120, 150):
            tracker = BeatTracker()
            period = 60/bpm
            for i in range(1201):
                t = i/100
                phase = (t+.001) % period
                level = .003 + (.08 if t<6 else .25)*math.exp(-phase/.045)
                tracker.feed(t, level, level*.7)
            state = tracker.snapshot(t)
            self.assertTrue(state.locked)
            self.assertAlmostEqual(60/state.period, bpm, delta=2)
            self.assertLess(abs(math.remainder(state.beats(t), 1)), .08)
            for i in range(140):
                tracker.feed(12+(i+1)*.01, 0., 0.)
            self.assertFalse(tracker.snapshot(13.4).locked)

    def test_quiet_eighths_do_not_double_kick_tempo(self):
        tracker = BeatTracker()
        for i in range(1201):
            t = i/100
            beat = (t+.001)*1.5
            kick = .12*math.exp(-(beat % 1)*18)
            hat = .009*math.exp(-(2*beat % 1)*22)
            tracker.feed(t, .025+kick+hat, .016+kick*.85)
        result = tracker.snapshot(t)
        self.assertTrue(result.locked)
        self.assertAlmostEqual(60/result.period, 90, delta=2)

    def test_quiet_and_sustained_sound(self):
        tracker = BeatTracker()
        for i in range(300):
            tracker.feed(i/100, .08, .01)
        self.assertFalse(tracker.snapshot(3).locked)
        self.assertGreater(tracker.snapshot(3).audible, 2.9)

    def test_supporting_boot_stays_planted(self):
        from rig import Rig
        rig = Rig()
        self.addCleanup(rig.close)
        rig.walk(False)
        for stance in (0, 1):
            positions = []
            for i in range(1, 20):
                rig.step(.025, 0, 0., 0., dance=(stance+i/20, 1., 1., 1.))
                positions.append(rig.support()[stance])
            self.assertLess(max(positions)-min(positions), .5)

    def test_pet_dances_switches_phrase_and_recovers(self):
        app = QApplication.instance() or QApplication([])
        pet = Amiya(size=100)
        self.addCleanup(pet.close)
        self.addCleanup(pet.rig.close)
        pet.timer.stop()
        start = pet.last_time
        pet.music = SimpleNamespace(state=Rhythm(start, start, .5, True, .2), stop_event=Event(), error="")
        floor = pet.display.availableGeometry().bottom()-6
        initial_x = pet.root.x()
        with patch.object(pet, "update_hover"):
            for i in range(180):
                now = start+i*.02
                pet.music.state = Rhythm(now, start, .5, True, .2 if i<60 else .85)
                self.assertTrue(pet.dance_tick(.02, now, floor))
                if i==75:
                    self.assertEqual(pet.dance_target, 0.)
            self.assertEqual(pet.mode,"dance")
            self.assertAlmostEqual(pet.root.x(), initial_x)
            self.assertGreater(pet.dance_accent,.95)
            for i in range(90):
                pet.dance_tick(.02, now+(i+1)*.02, floor)
            self.assertEqual(pet.mode,"walk")
