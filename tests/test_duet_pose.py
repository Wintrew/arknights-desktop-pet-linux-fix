import math
import os
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from deskpet.animation.music import Rhythm
from pet import Amiya


class DuetPoseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pet(self, name="阿米娅", owner=""):
        pet = Amiya(name, size=100, owner=owner)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        return pet

    def test_approach_fades_solo_then_uses_authored_stride_and_waits(self):
        pet = self.pet()
        floor = pet.display.availableGeometry().bottom()-6
        start = pet.last_time
        pet.music = SimpleNamespace(stop_event=Event(), state=Rhythm(start,start,.5,True,.8))
        pet.dance_choice = "交替提膝"
        for frame in range(35):
            pet.dance_tick(.02, start+frame*.02, floor)
        target = pet.root.x()+37.
        initial_x = pet.root.x()
        with patch.object(pet, "walk_across_displays") as crossing:
            self.assertFalse(pet.approach_dance(target, .02, floor))
            self.assertEqual(pet.mode, "dance")
            self.assertAlmostEqual(pet.root.x(), initial_x)
            self.assertLess(pet.dance_blend, 1.)
            for _ in range(400):
                previous = pet.root.x()
                arrived = pet.approach_dance(target, .02, floor)
                self.assertLessEqual(abs(pet.root.x()-previous), pet.rig.walk_speed*.02+.0001)
                if arrived:
                    break
            self.assertTrue(arrived)
            self.assertTrue(pet.waiting_for_duet)
            self.assertEqual(pet.mode, "walk")
            for _ in range(12):
                self.assertTrue(pet.approach_dance(target, .02, floor))
                self.assertAlmostEqual(pet.root.x(), target)
                self.assertAlmostEqual(pet.root.y(), floor+pet.ground_offset())
            crossing.assert_not_called()

    def test_shared_clock_drives_both_partners_without_guest_audio(self):
        host = self.pet()
        guest = self.pet("新约能天使", owner="来访者")
        floor = host.display.availableGeometry().bottom()-6
        host.dance_choice, guest.dance_choice = "应援跳", "轻轻摇头"
        start = host.last_time
        host.music = SimpleNamespace(stop_event=Event(), state=Rhythm())
        signal = Mock()
        for pet in (host, guest):
            pet.interactionStarted.connect(signal)
            self.assertTrue(pet.approach_dance(pet.root.x(), .02, floor))
        phase, now = 0., start
        for frame in range(530):
            period = .44 if frame < 180 else .54
            phase += .02/period
            now += .02
            state = Rhythm(now, now-phase*period, period, True, .7, "轻快", "展开")
            choice = "并步横移" if phase<8 else "乐句转身" if phase<12 else "交替提膝"
            for pet in (host,guest):
                # Independent window timers have different elapsed times.
                dt = .02 if pet is host else .02+.002*math.sin(frame*.3)
                self.assertTrue(pet.dance_tick(dt,now,floor,state=state,beat=phase,choice=choice))
                self.assertEqual(pet.dance_beats, phase)
                self.assertEqual(pet.dance_move, choice)
            self.assertEqual(host.move_start, guest.move_start)
            self.assertEqual(host.footwork_phase, guest.footwork_phase)
            self.assertEqual(host.rig.turn_phase, guest.rig.turn_phase)
        signal.assert_not_called()
        self.assertIsNone(guest.music)
        for frame in range(40):
            guest.dance_tick(.02,now+.02*frame,floor)
        self.assertEqual(guest.mode, "walk")
