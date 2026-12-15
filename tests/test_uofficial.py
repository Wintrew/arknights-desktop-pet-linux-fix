"""The streamer's own chair, palm contacts and camera-controlled expressions."""
from contextlib import closing
from types import SimpleNamespace
import unittest
from zipfile import ZipFile

from PySide6.QtCore import QPointF, QRect

from deskpet import ROOT
from deskpet.animation.outfits import CATEGORY_BY_ROLE, CLOUD_STUDIO, outfit_choices, valid_outfit
from deskpet.animation.rig import DENSITY, Rig
from deskpet.animation.role_assets import PACK_REPOSITORY_PATH, pack_filename, role_files
from deskpet.animation.roster import STANDING_ROLES
from deskpet.animation.wheelchair import UOFFICIAL, pair_allowed, uses_seat, uses_wheelchair


class UOfficialTest(unittest.TestCase):
    def test_pack_includes_the_chair_and_the_front_only_studio_skin(self):
        self.assertEqual(CATEGORY_BY_ROLE[UOFFICIAL], "辅助")
        self.assertEqual(outfit_choices(UOFFICIAL), (("", "默认服装"),))
        self.assertIn((CLOUD_STUDIO, "云上直播间"), outfit_choices(UOFFICIAL, studio=True))
        self.assertFalse(valid_outfit(UOFFICIAL, CLOUD_STUDIO))
        self.assertFalse(valid_outfit("阿米娅", CLOUD_STUDIO, studio=True))
        self.assertNotIn(UOFFICIAL, STANDING_ROLES)
        expected = set()
        for base in ("build_char_4091_ulika", CLOUD_STUDIO):
            expected.update(base + "." + ext for ext in ("atlas", "skel", "png"))
            expected.add(f"portraits/{base}.png")
        self.assertEqual(set(role_files(UOFFICIAL)), expected)
        with ZipFile(ROOT / PACK_REPOSITORY_PATH / pack_filename(UOFFICIAL)) as archive:
            self.assertEqual(set(archive.namelist()), expected | {"manifest.json"})
            for name in expected:
                self.assertTrue(archive.read(name) == (ROOT / "assets" / name).read_bytes(), name)

    def test_the_original_chair_is_the_only_support(self):
        with closing(Rig(UOFFICIAL)) as rig:
            rig.set_wheelchair(True)
            self.assertTrue(uses_seat(rig))
            self.assertFalse(uses_wheelchair(rig))
            actor = SimpleNamespace(rig=SimpleNamespace(name="阿米娅"))
            rider = SimpleNamespace(rig=rig)
            for action in ("push_wheelchair", "carry", "drag", "hand_run", "broom_ride"):
                self.assertFalse(pair_allowed(action, actor, rider))
                self.assertFalse(pair_allowed(action, rider, actor))
            rig.sit()
            rig.step(.45, 0, 0., 0., redraw=False)
            left, right, floor, balance = rig.support()
            self.assertLess(left, -30.)
            self.assertGreater(right, 30.)
            self.assertAlmostEqual(floor, -1.185, delta=.1)
            self.assertEqual(balance, .5)
            for angle in (-.4, .4):
                self.assertLess(rig.support(angle)[2], floor - 10.)
            for moving in (True, False):
                rig.walk(moving)
                for _ in range(72):
                    rig.step(.1, 0, 0., 0., redraw=False)
                    self.assertAlmostEqual(rig.support()[2], floor, delta=.5)
            lift = rig.step(0., 0, 1., 0., dance=(1., 1., 1., .9, 1., 0.), turn=.5)
            self.assertEqual(lift, 0.)
            self.assertIsNone(rig.turn_phase)
            self.assertAlmostEqual(rig.support()[2], floor, delta=.1)

    def test_both_palms_reach_their_contacts_without_moving_the_chair(self):
        with closing(Rig(UOFFICIAL)) as rig:
            for moving in (False, True):
                rig.walk(moving)
                rig.step(.5, 0, 0., 0., redraw=False)
                floor = rig.support()
                for side, dx in enumerate((-30., 30.)):
                    target = rig.shoulder(side) + QPointF(dx, -20.)
                    rig.aim_hand(side, target, elbow_down=True, redraw=False)
                    self.assertLess((rig.palm(side) - target).manhattanLength(), .01)
                rig.draw()
                for side in rig.profile.hand_sides:
                    point = (rig.base + DENSITY * rig.palm(side)).toPoint()
                    self.assertGreater(rig.frame.pixelColor(point).alpha(), 100)
                self.assertEqual(rig.support(), floor)

    def test_live_face_drives_eyes_and_mouth_independently_and_releases(self):
        for role in (UOFFICIAL, "阿米娅", "塞雷娅"):
            with self.subTest(role=role), closing(Rig(role)) as rig:
                rig.walk(False)
                rig.step(.45, 0, 0., 0.)
                original = rig.frame.copy()
                point = (rig.base + DENSITY * rig.mouth()).toPoint()
                lips = QRect(point.x() - 8, point.y() - 4, 17, 9)

                def sample(blink, smile, mouth):
                    rig.step(0., 0, 0., 0., redraw=False)
                    rig.set_live_face(blink, smile, mouth)
                    rig.draw()
                    return rig.frame.copy()

                neutral = sample(0., 0., 0.)
                blink = sample(1., 0., 0.)
                self.assertNotEqual(neutral, blink)
                self.assertEqual(neutral.copy(lips), blink.copy(lips))
                self.assertNotEqual(neutral.copy(lips), sample(0., 1., 0.).copy(lips))
                self.assertNotEqual(neutral.copy(lips), sample(0., 0., .5).copy(lips))
                self.assertEqual(sample(1., 1., 0.), sample(2., 3., -1.))
                rig.step(0., 0, 0., 0.)
                self.assertEqual(original, rig.frame)
