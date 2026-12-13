"""Check live mouth contacts and action expressions against rendered rigs."""
import ctypes as ct
import unittest

from PySide6.QtCore import QRect

from deskpet.animation.rig import DENSITY, Rig


class MouthAnchorTest(unittest.TestCase):
    def rig(self, name):
        rig = Rig(name)
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.6, 0, 0., 0.)
        return rig

    def test_attachment_costume_and_estimated_anchor_follow_head_before_draw(self):
        for name, direct in (("阿米娅", True), ("异客", True), ("赫拉格", False), ("大肥鱼", None)):
            with self.subTest(role=name):
                rig = self.rig(name)
                if direct is not None:
                    xy = (ct.c_float * 2)()
                    self.assertEqual(bool(rig.api.model_mouth(rig.handle, xy)), direct)
                initial = rig.mouth()
                self.assertTrue(rig.head_bounds().contains(initial))
                rig.rotate_joint("head", 26., redraw=False)
                rotated = rig.mouth()
                self.assertGreater((rotated-initial).manhattanLength(), 1.)
                rig.draw()
                self.assertEqual(rig.mouth(), rotated)
                self.assertTrue(rig.head_bounds().contains(rotated))

    def test_smile_changes_mouth_pixels_and_releases_at_next_pose(self):
        for name in ("大肥鱼", "阿米娅", "异客"):
            with self.subTest(role=name):
                rig = self.rig(name)
                pixel = (rig.base + DENSITY*rig.mouth()) * (rig.frame.width()/rig.size)
                mouth = QRect(round(pixel.x())-9, round(pixel.y())-6, 19, 13)
                neutral = rig.frame.copy(mouth)
                rig.set_action_face(1)
                rig.draw()
                self.assertNotEqual(rig.frame.copy(mouth), neutral)
                rig.step(0., 0, 0., 0., face=0)
                self.assertEqual(rig.frame.copy(mouth), neutral)
