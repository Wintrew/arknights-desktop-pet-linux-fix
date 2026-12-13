"""Joint and expression regressions for the three Reverse: 1999 rigs."""
import ctypes as ct
import math
import re
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from deskpet.animation.role_assets import role_asset_root
from deskpet.animation.rig import CHEST, HAND, LEG, Rig
from deskpet.animation.roster import ROSTER


class ReverseRigChecks:
    def setUp(self):
        self.rig = Rig(self.role)
        self.addCleanup(self.rig.close)

    def leg_pose(self):
        points = (ct.c_float * 36)()
        self.rig.api.model_costume_pose(self.rig.handle, points)
        return points[18:24], points[24:30]

    def assert_knees(self, walking=False):
        # Screen Y points down. Only Sonetto reverses the pelvis between
        # the frontal view and the profile walk.
        sign = -1 if self.role == "十四行诗" and not walking else 1
        for side, (hx, hy, kx, ky, ax, ay) in enumerate(self.leg_pose()):
            dx, dy = ax-hx, ay-hy
            offset = (dy*(kx-hx) - dx*(ky-hy)) / math.hypot(dx, dy)
            self.assertGreaterEqual(sign*offset, -.001,
                                    f"side {side}, walking={walking}, offset={offset}")

    def test_knees_through_walk_dance_and_seat_transitions(self):
        r = self.rig
        for frame in range(180):
            r.set_walk_phase(frame/180)
            r.step(0., 0, 0., 0., redraw=False)
            self.assert_knees(walking=True)
        r.walk(False)
        for move in ({}, {"footwork": (0., 1.)}, {"soft": (1., 0.)},
                     {"stage": (0., 1., 0., 0., 0.)}):
            with self.subTest(move=move):
                for frame in range(240):
                    mix = min(1., frame/15, (239-frame)/15)
                    r.step(1/60, 0, 0., 0., dance=(frame/30, mix, 1., 1., 0., 0.),
                           redraw=False, **move)
                    self.assert_knees()
        r.sit(.35)
        for frame in range(90):
            r.step(1/60, 0, 0., 0., seat_swing=math.sin(frame/10), redraw=False)
            self.assert_knees()
        r.walk(True)
        for _ in range(20):
            r.step(1/60, 0, 0., 0., redraw=False)
            self.assert_knees(walking=True)

    def test_air_and_waist_turns_keep_the_boot_on_the_shin(self):
        r = self.rig
        r.walk(False)
        for frame in range(120):
            lag = math.sin(frame/12)
            # The idle clip animates scale, so compare at the same clip time.
            r.step(1/60, 0, 0., 0., redraw=False)
            lengths = [math.dist(leg[2:4], leg[4:]) for leg in self.leg_pose()]
            r.step(0., frame % 2, 0., 0., air=max(0., lag), lag=lag,
                   impact=max(0., -lag), redraw=False)
            self.assert_knees()
            r.rotate_joint("waist", 30*lag, redraw=False)
            self.assert_knees()
            for leg, length in zip(self.leg_pose(), lengths):
                self.assertAlmostEqual(math.dist(leg[2:4], leg[4:]), length, delta=.01)

    def test_knees_during_drag_flip_and_foot_placement(self):
        r = self.rig
        r.walk(False)
        for grip in (HAND, CHEST, LEG):
            for frame in range(61):
                mix = frame/60
                r.step(1/60, frame % 2, mix, 1.4, lag=.8, grip=grip, redraw=False)
                self.assert_knees()
                r.step(0., 0, 0., 0., flip=(86*mix, 55*mix, -40*mix, 45., 51., .8), redraw=False)
                self.assert_knees()
                r.crouch(12*mix, redraw=False)
                self.assert_knees()
                for side in (0, 1):
                    target = r.sole_point(side)
                    target.setY(target.y()-15.)
                    r.aim_sole(side, target, 0., mix)
                    self.assert_knees()

    def test_reverse_joint_turn_is_corrected_without_sliding_the_boot(self):
        r = self.rig
        r.walk(False)
        r.step(.3, 0, 0., 0., redraw=False)
        for side, leg in enumerate(self.leg_pose()):
            hx, hy, kx, ky, ax, ay = leg
            sole = r.sole_point(side)
            # Deliberately request the opposite solution for the same ankle.
            axis = math.atan2(ay-hy, ax-hx)
            thigh = 2*math.degrees(axis-math.atan2(ky-hy, kx-hx))
            shin = 2*math.degrees(axis-math.atan2(ay-ky, ax-kx))
            r.rotate_leg(side, thigh, shin, 0., redraw=False)
            self.assert_knees()
            for actual, expected in zip(self.leg_pose()[side], leg):
                self.assertAlmostEqual(actual, expected, delta=.001)
            self.assertLess((r.sole_point(side)-sole).manhattanLength(), .001)

    def test_switching_views_keeps_the_shoes_attached(self):
        # Interpolating the opposite IK axes puts the shoes below the shins.
        # The first frame in either direction should match a clean clip start.
        for walking in (False, True):
            with self.subTest(walking=walking):
                self.rig.step(.72, 0, 0., 0.)
                self.rig.walk(walking)
                self.rig.step(1/60, 0, 0., 0.)
                reference = Rig(self.role)
                self.addCleanup(reference.close)
                reference.walk(walking)
                reference.step(1/60, 0, 0., 0.)
                self.assertEqual(self.rig.paint_region, reference.paint_region)
                self.assertEqual(self.rig.frame, reference.frame)

    def test_face_swaps_do_not_move_the_body(self):
        for walking in (True, False):
            with self.subTest(walking=walking):
                self.rig.walk(walking)
                self.rig.step(.4, 0, 0., 0.)
                neutral = self.rig.frame.copy()
                top = round(self.rig.base.y() + self.rig.head_bounds().bottom()*self.rig.scale) + 4
                body = neutral.copy(0, top, neutral.width(), neutral.height()-top)
                faces = set()
                for face in (0, 1, 2, 3, 8, 9):
                    self.rig.step(0., 0, 0., 0., face=face)
                    image = self.rig.frame
                    head = image.copy(0, 0, image.width(), top)
                    faces.add(bytes(head.constBits()))
                    self.assertEqual(body, image.copy(0, top, body.width(), body.height()))
                self.assertEqual(len(faces), 6)
                self.rig.step(0., 0, 0., 0.)
                self.assertEqual(neutral, self.rig.frame)


class SonettoTest(ReverseRigChecks, unittest.TestCase):
    role = "十四行诗"


class ToothFairyTest(ReverseRigChecks, unittest.TestCase):
    role = "牙仙"

    def test_bottle_hidden_only_during_dance(self):
        r = self.rig
        # Render only the bottle regions so the test also catches a stray
        # cap or strap without relying on a particular hand position.
        atlas = (role_asset_root(self.role) / f"{ROSTER[self.role].asset}.atlas").read_text()
        mask = QImage(r.width, r.height, QImage.Format_RGBA8888)
        mask.fill(Qt.transparent)
        painter = QPainter(mask)
        for rotation, x, y, w, h in re.findall(
                r"305301_guanzi_\w+\s+rotate: (\w+)\s+xy: (\d+), (\d+)\s+size: (\d+), (\d+)", atlas):
            if rotation in ("true", "90", "270"):
                w, h = h, w
            painter.fillRect(int(x), int(y), int(w), int(h), Qt.white)
        painter.end()
        r.texture = bytes(mask.constBits())

        def visible(**kwargs):
            r.step(1/60, 0, 0., 0., redraw=False, **kwargs)
            r.draw_front()
            return any(r.frame.constBits()[3::4])

        r.walk(False)
        self.assertTrue(visible())
        for mix, move in ((.01, {}), (1., {}), (1., {"quiet": 1.}),
                          (1., {"turn": .3}), (.01, {"footwork": (0., 1.)})):
            with self.subTest(mix=mix, move=move):
                self.assertFalse(visible(dance=(.5, mix, 1., .7, 0., 0.), **move))
        self.assertTrue(visible())
        r.walk(True)
        self.assertTrue(visible())


class ThirtySevenTest(ReverseRigChecks, unittest.TestCase):
    role = "37"
