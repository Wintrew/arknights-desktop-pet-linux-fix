import math
import os
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRect, QSettings
from PySide6.QtWidgets import QApplication

from pet import Amiya
from deskpet.animation.rig import HAND, CHEST, LEG
from deskpet.animation.roster import ROSTER
from deskpet.desktop.window_seat import Seat


class PerchArrivalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        settings_dir = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(settings_dir)/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))

    def release(self, role, grip, angle, facing=1):
        pet = Amiya(role=role, size=80)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.mode, pet.grip, pet.side, pet.facing = "held", grip, 0, facing
        pet.angle, pet.weight, pet.air, pet.leg_lag = angle, .96, .92, .3
        pet.rig.walk(False)
        pet.rig.step(.5, pet.side, pet.weight, angle*facing, pet.air, pet.leg_lag, grip=grip)
        area = pet.display.availableGeometry()
        pin = QPointF(area.center())
        hip = pin + QPointF(-12, 38)
        pet.root = hip-pet.basis().map(pet.rig.hip())
        seat = Seat(1, QRect(area.left(), round(pin.y()), area.width(), 155), pin, area.left(), area.right())
        before, frame = QPointF(pet.root), pet.rig.frame.copy()
        pet.start_perch(seat)
        pet.perch_poll = math.inf
        self.assertEqual(pet.root, before)
        self.assertEqual(pet.rig.frame, frame)
        return pet

    def test_held_ik_releases_into_contact_and_settles_on_moving_window(self):
        for grip, angle, facing in ((HAND, .5, 1), (CHEST, -.8, -1), (LEG, 2.9, -1)):
            with self.subTest(grip=grip):
                pet = self.release("阿米娅", grip, angle, facing)
                pet.advance_perch(1/60, 1.)
                self.assertGreater(pet.weight, .90)
                self.assertAlmostEqual(pet.angle, angle, delta=.08)
                duration = pet.perch_duration
                # At contact the IK has released and the hips compress slightly over the lip.
                pet.advance_perch(.81*duration-1/60, 1.+.81*duration)
                hip = pet.root+pet.basis().map(pet.rig.hip())
                self.assertEqual(pet.weight, 0.)
                self.assertAlmostEqual(pet.angle, 0.)
                self.assertGreater(hip.y(), pet.window_seat.point.y()-4.8)
                if grip == LEG:
                    self.assertGreater(duration, .5)
                offset = QPointF(20., -10.)
                pet.window_seat = replace(pet.window_seat, point=pet.window_seat.point+offset,
                                          rect=pet.window_seat.rect.translated(offset.toPoint()))
                pet.advance_perch(.25*duration, 1.+duration)
                hip = pet.root+pet.basis().map(pet.rig.hip())
                self.assertLess((hip-(pet.window_seat.point-QPointF(0., 4.8))).manhattanLength(), .01)

    def test_grabbed_arm_unwinds_continuously_as_seated_clip_starts(self):
        pet = self.release("霍尔海雅", HAND, .5)
        def palm():
            return pet.root + pet.basis().map(pet.rig.palm(pet.side))
        previous = palm()
        while pet.perch_progress < 1.:
            pet.advance_perch(1/60, 2.)
            current = palm()
            step = current-previous
            self.assertLess(math.hypot(step.x(), step.y()), 17.)
            previous = current

    def test_shoes_do_not_flip_relative_to_the_shins_during_arrival(self):
        def sole_offsets(rig):
            # Project the same sole contact point onto both axes, then take
            # out the motion of the lower leg carrying that boot.
            x, y = rig.support(), rig.support(math.pi/2)
            return [QPointF(x[i], -y[i])-rig.grip_point(LEG, i) for i in (0, 1)]

        for role in ROSTER:
            with self.subTest(role=role):
                pet = self.release(role, HAND, .16)
                previous = sole_offsets(pet.rig)
                for _ in range(24):
                    pet.advance_perch(1/30, 2.)
                    current = sole_offsets(pet.rig)
                    for a, b in zip(previous, current):
                        self.assertLess(math.hypot(b.x()-a.x(), b.y()-a.y()), 7.)
                    previous = current
