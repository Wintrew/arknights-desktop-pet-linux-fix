"""Riding and standing poses of Eyjafjalla's picnic outfit."""
from contextlib import closing
import unittest

from deskpet.animation.rig import DENSITY, Rig


class SheepMountTest(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(closing(Rig("纯烬艾雅法拉", outfit="build_char_1016_agoat2_epoque#34")))

    def test_riding_defaults_and_one_frame_interactions(self):
        rig = self.rig
        self.assertTrue(rig.has_mount)
        for walking in (True, False):
            rig.walk(walking)
            rig.step(.5, 0, 0., 0.)
            self.assertTrue(rig.mount_visible)
            self.assertTrue(all(rig.sole_point(i).y() < -20. for i in (0, 1)))
            self.assertAlmostEqual(rig.support()[2], -1., delta=1.)
        riding = rig.hip().y()
        # The front hoof sits outside both of the standing boots.
        hoof = round(rig.base.x() + 96*rig.scale), round(rig.base.y() - 24*rig.scale)
        self.assertGreater(rig.frame.pixelColor(*hoof).alpha(), 200)
        rig.step(0., 0, 0., 0., hands=1., mount_visible=False)
        self.assertTrue(rig.mount_enabled)
        self.assertFalse(rig.mount_visible)
        self.assertGreater(rig.hip().y(), riding + 20.)
        self.assertEqual(rig.frame.pixelColor(*hoof).alpha(), 0)
        for side in (0, 1):
            self.assertAlmostEqual(-rig.sole_point(side).y(), rig.support()[2], delta=.5)
            self.assertLess(rig.palm(side).y(), rig.shoulder(side).y())
        rig.step(0., 0, 0., 0.)
        self.assertTrue(rig.mount_visible)
        self.assertAlmostEqual(rig.hip().y(), riding, delta=.01)
        self.assertGreater(rig.frame.pixelColor(*hoof).alpha(), 200)

    def test_disabled_mount_walks_at_desktop_speed(self):
        rig = self.rig
        rig.set_mount_visible(False)
        gait = rig.profile.gait
        scale = rig.scale / DENSITY
        for side, sole in enumerate((gait.left, gait.right)):
            mid = gait.left_midstance + .5 * side
            rig.set_walk_phase((mid - .1) / gait.cycles)
            rig.step(0., 0, 0., 0., redraw=False)
            start = rig.sole_point(side)
            self.assertAlmostEqual(start.x(), (sole.midstance_x + .1*gait.stride)*scale, delta=.1)
            dt = .1 * gait.stride * scale / rig.walk_speed
            rig.step(dt, 0, 0., 0., redraw=False)
            planted = rig.sole_point(side)
            self.assertAlmostEqual(start.x() - planted.x(), rig.walk_speed * dt, delta=.1)
            self.assertAlmostEqual(-planted.y(), rig.support()[2], delta=.1)
            self.assertLess(rig.sole_point(1-side).y(), planted.y() - 5.)
        rig.walk(False)
        rig.step(.5, 0, 0., 0.)
        self.assertFalse(rig.mount_visible)
        rig.set_mount_visible(True)
        rig.step(0., 0, 0., 0.)
        self.assertTrue(rig.mount_visible)

    def test_lifting_dancing_and_sitting_do_not_change_preference(self):
        rig = self.rig
        rig.walk(False)
        rig.step(.4, 0, 1., 0., air=1.)
        self.assertFalse(rig.mount_visible)
        rig.step(.2, 0, 0., 0., dance=(.5, 1., 1., .8, 0., 1.))
        self.assertFalse(rig.mount_visible)
        self.assertAlmostEqual(max(rig.sole_point(i).y() for i in (0, 1)), -rig.support()[2], delta=.5)
        rig.sit()
        rig.step(.4, 0, 0., 0.)
        self.assertFalse(rig.mount_visible)
        rig.walk(True)
        rig.step(.1, 0, 0., 0.)
        self.assertFalse(rig.mount_visible)
        rig.step(.3, 0, 0., 0.)
        self.assertTrue(rig.mount_enabled)
        self.assertTrue(rig.mount_visible)

    def test_other_outfits_ignore_visibility(self):
        with closing(Rig("纯烬艾雅法拉", outfit="build_char_1016_agoat2_epoque#57")) as rig:
            self.assertFalse(rig.has_mount)
            rig.set_mount_visible(True)
            rig.step(.3, 0, 0., 0., mount_visible=True, redraw=False)
            self.assertFalse(rig.mount_visible)
