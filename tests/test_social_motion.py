"""Exercise short social routes on real rigs without starting the desktop loop."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from deskpet.desktop.social_motion import SocialMotion, can_move
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class SocialMotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = QSettings(str(folder/"prefs.ini"), QSettings.IniFormat)
        settings.setValue("updates/automatic", False)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.a = Amiya("阿米娅", size=60)
        self.desk = RoamingDesktop(self.a, identity_directory=folder/"identity")
        self.addCleanup(self.desk.close)
        self.b = Amiya("新约能天使", size=60, owner="guest")
        self.b.desktop = self.desk
        self.b.local_guest = True
        self.desk.local_guests[self.b] = float("inf")
        self.area = self.a.display.availableGeometry()
        self.height = .5*(self.a.rig.standing_height+self.b.rig.standing_height)
        for i, pet in enumerate((self.a, self.b)):
            pet.show()
            pet.timer.stop()
            pet.root.setX(self.area.center().x()+(.5-i)*self.height)
            pet.root.setY(self.area.bottom()-6+pet.ground_offset())
            pet.facing = 1 if i else -1
            self.enterContext(patch.object(pet, "render_motion"))

    def advance(self, motion):
        # The order can differ from the roles cast by the local planner.
        for pet in (self.b, self.a):
            before = pet.render_motion.call_count
            status = motion.advance(.04, pet)
            self.assertEqual(pet.render_motion.call_count-before, int(status == "running"))
            self.assertLessEqual(self.area.left(), pet.root.x())
            self.assertLessEqual(pet.root.x(), self.area.right())
            self.assertEqual(pet.mode, "walk")
            if status != "running":
                return status
        return status

    def test_chase_head_start_wait_and_catch(self):
        a, b = self.a, self.b
        motion = SocialMotion(a, b, "chase")
        start = a.root.x(), b.root.x()
        for _ in range(8):
            self.assertEqual(self.advance(motion), "running")
        self.assertGreater(a.root.x(), start[0])
        self.assertEqual(b.root.x(), start[1])
        self.assertGreater(a.angle, 0.)
        wait = 0
        for _ in range(150):
            x, y = a.root.x(), b.root.x()
            status = self.advance(motion)
            if a.facing == -1 and a.root.x() == x and b.root.x() > y:
                wait += 1
            if status != "running":
                break
        self.assertEqual(status, "completed")
        self.assertGreater(wait, 4)
        self.assertAlmostEqual(a.root.x()-b.root.x(), .78*self.height)
        self.assertEqual((a.angle, b.angle), (0., 0.))
        self.assertEqual((a.facing, b.facing), (-1, 1))

    def test_stroll_keeps_an_equal_pace_with_different_walk_speeds(self):
        self.assertNotEqual(self.a.rig.walk_speed, self.b.rig.walk_speed)
        self.b.root.setX(self.a.root.x()-.3*self.height)
        motion = SocialMotion(self.b, self.a, "stroll")
        together = 0
        for _ in range(220):
            x, y = self.a.root.x(), self.b.root.x()
            status = self.advance(motion)
            if status != "running":
                break
            dx, dy = self.a.root.x()-x, self.b.root.x()-y
            if dx < 0. and dy < 0. and motion.elapsed[0] >= motion.join+.04:
                self.assertAlmostEqual(dx, dy)
                self.assertAlmostEqual(self.a.root.x()-self.b.root.x(), .78*self.height)
                together += 1
        self.assertEqual(status, "completed")
        self.assertGreater(together, 25)
        self.assertEqual((self.a.facing, self.b.facing), (-1, -1))

    def test_paused_partner_releases_the_remaining_walker(self):
        motion = SocialMotion(self.a, self.b, "chase")
        for _ in range(8):
            status = motion.advance(.04, self.a)
        self.assertEqual(status, "cancelled")
        self.assertEqual(self.a.angle, 0.)
        self.b.render_motion.assert_not_called()

    def test_held_pet_keeps_user_pose_and_position(self):
        motion = SocialMotion(self.a, self.b, "chase")
        for _ in range(15):
            self.advance(motion)
        self.b.mode = "held"
        self.b.angle = -.8
        self.b.root.setX(32.)
        self.assertEqual(motion.advance(.02, self.a), "cancelled")
        motion.cancel()
        self.assertEqual((self.b.mode, self.b.angle, self.b.root.x()), ("held", -.8, 32.))
        self.assertEqual(self.a.angle, 0.)
        self.assertFalse(can_move(self.a, self.b, "stroll"))

    def test_wall_and_higher_priority_changes(self):
        self.a.root.setX(self.area.right()-.5*self.height)
        self.b.root.setX(self.a.root.x()-self.height)
        self.assertFalse(can_move(self.a, self.b, "chase"))
        self.assertTrue(can_move(self.b, self.a, "chase"))
        for name, value in (("exit_direction", 1), ("fullscreen_hidden", True),
                            ("size_percent", 80), ("file_drag_over", True)):
            with self.subTest(name=name):
                motion = SocialMotion(self.b, self.a, "chase")
                self.assertTrue(motion.valid())
                with patch.object(self.a, name, value):
                    self.assertEqual(motion.advance(.02, self.b), "cancelled")
                    self.b.render_motion.assert_not_called()
        self.a.carry_files(True)
        self.assertFalse(can_move(self.b, self.a, "stroll"))
