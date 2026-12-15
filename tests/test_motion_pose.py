"""Camera-free tests of the shared interactive / OBS stage with real Spine rigs."""

from dataclasses import asdict
import unittest

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter

from deskpet.animation.contacts import world_anchor
from deskpet.animation.rig import Rig
from deskpet.mocap.frame import HandPose, MotionFrame, demo_frame
from deskpet.mocap.pose import MotionStage


class MotionStageTest(unittest.TestCase):
    def rig(self, name):
        rig = Rig(name, .75)
        self.addCleanup(rig.close)
        return rig

    def tick(self, stage, hand, ticks=1):
        for _ in range(ticks):
            stage.advance(1/30., MotionFrame(stage.time+1/30., right=hand))

    def test_frame_roundtrip_and_bad_inputs(self):
        sample = demo_frame(4.8, paired=True)
        self.assertEqual(MotionFrame.from_dict(asdict(sample)), sample)
        for fields in ({"mouth": float("inf")}, {"tilt": float("nan")}, {"tracked": 1},
                       {"left": "hand"}, {"right": {"x": .5}}, {"left": {"x": .5, "y": 0, "gesture": []}}):
            with self.assertRaises(ValueError):
                MotionFrame.from_dict(dict(timestamp=1., **fields))

    def test_solo_follows_partial_reach_and_releases_stale_frame(self):
        stage = MotionStage(self.rig("凯尔希"))
        actor = stage.actor
        side = actor.front
        hand = HandPose(.59, -.33)
        self.tick(stage, hand, 10)
        delta = actor.rig.palm(side)-actor.rig.shoulder(side)
        target = QPointF(hand.x, hand.y)*actor.rig.arm_span(side)
        self.assertLess((delta-target).manhattanLength(), 1.)
        self.assertAlmostEqual(actor.root.y(), actor.rig.support()[2])
        for _ in range(24):
            stage.advance(1/30., MotionFrame(2., right=hand))
        self.assertEqual(stage.right.weight, 0.)
        self.assertGreater(actor.rig.palm(side).y(), actor.rig.shoulder(side).y())
        self.assertEqual(stage.action, "idle")

    def test_backing_off_cancels_before_contact(self):
        stage = MotionStage(self.rig("凯尔希"), self.rig("阿米娅"))
        start = stage.partner.root.x()
        self.tick(stage, HandPose(.12, -.4, "open"), 24)
        self.assertEqual(stage.action, "high_five")
        self.assertFalse(stage.contact_confirmed)
        self.assertLess(stage.partner.root.x(), start)
        for _ in range(40):
            stage.advance(1/30., None)
            self.assertFalse(stage.contact_confirmed)
        self.assertEqual(stage.action, "idle")
        self.assertAlmostEqual(stage.partner.root.x(), start, delta=.02*stage.height)

    def test_crossing_arms_preserves_sides_and_respects_held_props(self):
        left, right = HandPose(.51, -.53), HandPose(-.41, -.31)
        for role in ("凯尔希", "缪尔赛思"):
            with self.subTest(role=role):
                rig = self.rig(role)
                stage = MotionStage(rig)
                for i in range(8):
                    stage.advance(.05, MotionFrame(i, left=left, right=right))
                self.assertEqual(len(stage.actor.sides), 2 if role == "凯尔希" else 1)
                for side, hand in zip(stage.actor.sides, (left, right)):
                    delta = rig.palm(side)-rig.shoulder(side)
                    target = QPointF(hand.x, hand.y)*rig.arm_span(side)
                    self.assertLess((delta-target).manhattanLength(), 1.)

    def test_held_palm_strikes_once_then_rearms_only_after_release(self):
        stage = MotionStage(self.rig("凯尔希"), self.rig("塔露拉（友方）"))
        raised = HandPose(.8, -.3, "open")
        hits = 0
        for i in range(95):
            self.tick(stage, raised)
            if stage.contact_confirmed:
                self.assertLess(i, 45)
                a, b = (world_anchor(p, "hand", p.front) for p in stage.pets)
                self.assertLess((a-b).manhattanLength(), 2.)
                hits += 1
        self.assertGreater(hits, 2)
        self.assertEqual(stage.action, "idle")
        self.tick(stage, None, 10)
        self.tick(stage, raised, 12)
        self.assertEqual(stage.action, "high_five")

    def test_head_pat_on_seated_tall_and_long_eared_rigs(self):
        for name in ("尤里卡", "牙仙", "阿米娅"):
            with self.subTest(role=name):
                stage = MotionStage(self.rig("凯尔希"), self.rig(name))
                self.tick(stage, HandPose(.72, -.43, "down"), 54)
                self.assertEqual(stage.action, "pat")
                self.assertTrue(stage.contact_confirmed)
                self.assertAlmostEqual(stage.partner.root.y(), stage.partner.rig.support()[2])
                palm = world_anchor(stage.actor, "hand", stage.actor.front)
                self.assertLess((palm-stage.pat_target).manhattanLength(), 3.)
                self.tick(stage, None, 9)
                self.assertFalse(stage.contact_confirmed)
                self.assertIsNone(stage.pat_target)

    def test_demo_visits_all_three_actions_and_paints_without_advancing(self):
        stage = MotionStage(self.rig("凯尔希"), self.rig("阿米娅"))
        seen = set()
        for tick in range(200):
            stage.advance(.05, demo_frame(tick*.05, paired=True))
            if stage.action in seen or stage.action == "idle":
                continue
            if stage.action != "wave" and not stage.contact_confirmed:
                continue
            seen.add(stage.action)
            time = stage.time
            for _ in range(2):
                image = QImage(500, 250, QImage.Format_ARGB32_Premultiplied)
                image.fill(Qt.transparent)
                painter = QPainter(image)
                try:
                    painter.translate(250, 216)
                    stage.paint(painter)
                finally:
                    painter.end()
                self.assertTrue(any(image.constBits()[3::4]))
                self.assertEqual(stage.time, time)
        self.assertEqual(seen, {"wave", "pat", "high_five"})
