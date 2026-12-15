"""Reproduce wrist-to-face tracking in the studio without opening a camera."""

from dataclasses import asdict
import math
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from deskpet.animation.rig import Rig
from deskpet.mocap.frame import HandPose, MotionFrame
from deskpet.mocap.pose import MotionStage
from deskpet.mocap.scene import BroadcastScene


class WristPoseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def scene(self, paired=False):
        rigs = []
        for name in (("凯尔希", "阿米娅") if paired else ("阿米娅",)):
            rig = Rig(name)
            self.addCleanup(rig.close)
            rigs.append(rig)
        return BroadcastScene(MotionStage(*rigs), "阿米娅", paired=paired)

    @staticmethod
    def step(scene, distance, *, side="right", gesture="", estimated=False):
        hand = HandPose(-.22 if side == "right" else .22, -.28, gesture, estimated, distance)
        frame = MotionFrame(scene.elapsed, lean=-10., tilt=-11., **{side: hand})
        scene.advance(1./30., frame)

    def test_protocol_rejects_bad_distance_and_discards_predictions(self):
        hand = HandPose(-.3, -.25, nose_distance=.257)
        self.assertEqual(HandPose.from_dict(asdict(hand)), hand)
        self.assertIsNone(HandPose.from_dict(dict(asdict(hand), estimated=True)).nose_distance)
        for distance in (-.2, True, "0", math.nan, math.inf):
            with self.assertRaises(ValueError):
                HandPose.from_dict(dict(asdict(hand), nose_distance=distance))

    def test_closed_hand_at_screenshot_distance_poses_cuff_on_either_side(self):
        for index, side in enumerate(("left", "right")):
            scene = self.scene()
            stage = scene.stage
            rig = stage.actor.rig
            arm = stage.actor.control_sides[index]
            last = None
            for i in range(26):
                self.step(scene, .257, side=side)
                elbow = rig.elbow(arm)-rig.shoulder(arm)
                if i >= 4:
                    delta = elbow-last
                    self.assertLess(math.hypot(delta.x(), delta.y()), .25*rig.arm_span(arm))
                last = elbow
            self.assertEqual(stage.action, "sniff")
            self.assertEqual(scene.activity[0][1], "sniff")
            offset = rig.palm(arm)-rig.mouth()
            self.assertLess(abs(offset.x()), .10*rig.standing_height)
            self.assertLess(abs(offset.y()), .06*rig.standing_height)
            self.assertGreater(offset.x()*(1 if index == 0 else -1), 0.)
            self.assertAlmostEqual(stage.actor.root.y(), rig.support()[2])

    def test_wrist_near_face_takes_priority_over_partner_gestures_and_releases(self):
        scene = self.scene(paired=True)
        stage = scene.stage
        for i in range(30):
            self.step(scene, .26, gesture="down")
            self.assertFalse(stage.contact_confirmed)
            self.assertNotEqual(stage.action, "pat")
        self.assertEqual(stage.action, "sniff")
        for distance in (.38, .39, None, None, .34):
            self.step(scene, distance)
            self.assertTrue(stage.wrist.active)
        for _ in range(35):
            self.step(scene, .72, gesture="down")
        self.assertEqual(stage.action, "pat")
        self.assertTrue(stage.contact_confirmed)
        self.assertEqual(stage.wrist.amount, 0.)

    def test_repeated_or_inferred_samples_cannot_start_and_stale_input_releases(self):
        scene = self.scene()
        frame = MotionFrame(0., right=HandPose(-.3, -.25, nose_distance=.2))
        for _ in range(18):
            scene.advance(1./30., frame)
            self.assertFalse(scene.stage.wrist.active)
        for i in range(24):
            self.step(scene, .2, estimated=True)
            self.assertFalse(scene.stage.wrist.active)
        for i in range(20):
            self.step(scene, .2)
        self.assertTrue(scene.stage.wrist.active)
        for _ in range(15):
            scene.advance(1./30., None)
        self.assertEqual(scene.stage.action, "idle")
        self.assertEqual(scene.stage.wrist.amount, 0.)
