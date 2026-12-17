"""Check live mouth contacts and action expressions against rendered rigs."""
from contextlib import closing
import ctypes as ct
import unittest

from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QTransform

from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import CHEST, DENSITY, Rig
from deskpet.animation.roster import ROSTER
from deskpet.animation.wheelchair import uses_seat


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

    def test_head_pickup_keeps_the_face_attached_across_outfits(self):
        # A rear hair bone can be named F_Head_B even when the face is
        # outside its subtree. Compare the face in the moving head's frame.
        def local_mouth(rig):
            pose = (ct.c_float * 36)()
            rig.api.model_costume_pose(rig.handle, pose)
            pivot = QPointF(pose[0], pose[1]) * (rig.scale / DENSITY)
            return QTransform().rotate(-pose[34]).map(rig.mouth() - pivot)

        for name in ROSTER:
            for key, title in outfit_choices(name):
                with self.subTest(role=name, outfit=title), closing(Rig(name, outfit=key)) as rig:
                    if uses_seat(rig):
                        continue  # Dragging the whole chair does not bend the torso.
                    rig.walk(False)
                    # Freeze the idle clip and keep riders dismounted in both poses.
                    rig.step(.6, 0, 0., 0., grip=CHEST, mount_visible=False, redraw=False)
                    rest = local_mouth(rig)
                    rig.step(0., 0, 1., 0., air=1., grip=CHEST, mount_visible=False, redraw=False)
                    self.assertLess((local_mouth(rig) - rest).manhattanLength(), 1.)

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
