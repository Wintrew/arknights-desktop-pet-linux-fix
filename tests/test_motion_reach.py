"""Repeatable narrow-camera sequences, independent of camera hardware."""

from dataclasses import replace
import unittest

from deskpet.animation.rig import Rig
from deskpet.mocap.frame import ArmView, HandPose, MotionFrame
from deskpet.mocap.pose import MotionStage
from deskpet.mocap.reach import ArmReach


class ReachTests(unittest.TestCase):
    def test_range_depends_on_room_in_direction_of_travel(self):
        reach = ArmReach()
        view = ArmView(1., .42, .39)
        palm = HandPose(.36, -.35, "open")
        result = reach.update(0., palm, view)
        self.assertGreater(result.x, .6)
        self.assertLess(result.y, -.6)
        self.assertEqual(result.gesture, "open")
        for hand in (HandPose(-.36, .3), HandPose(.03, -.02)):
            self.assertEqual(reach.update(.1, hand, view), hand)
        self.assertEqual(reach.update(.2, palm, ArmView(1., 1., .9)), palm)
        self.assertEqual(reach.update(.3, palm, None), palm)

    def test_left_top_and_right_crops_follow_elbow_then_expire(self):
        for dx, dy in ((-1., 0.), (0., -1.), (1., 0.)):
            with self.subTest(direction=(dx, dy)):
                reach = ArmReach()
                view = ArmView(.45, .45, .45, (.13*dx, .13*dy))
                palm = HandPose(.42*dx, .42*dy, "open")
                first = reach.update(0., palm, view)
                moved = replace(view, elbow=(.2*dx, .2*dy))
                for i in range(1, 9):
                    guess = reach.update(i*.1, None, moved)
                    self.assertTrue(guess.estimated)
                    self.assertEqual(guess.gesture, "")
                    self.assertGreater(guess.x*dx+guess.y*dy, first.x*dx+first.y*dy)
                    self.assertAlmostEqual(guess.x*dx+guess.y*dy, .49*1.9)
                self.assertIsNone(reach.update(1., None, moved))

    def test_both_points_missing_only_holds_near_edge(self):
        reach = ArmReach()
        view = ArmView(1., .5, .5)
        for hand in (HandPose(.1, .05), HandPose(0., .7)):
            reach.update(0., hand, view)
            self.assertIsNone(reach.update(.05, None, view))
        reach.update(0., HandPose(.41, -.15), view)
        for i in range(1, 7):
            self.assertTrue(reach.update(i*.05, None, view).estimated)
        self.assertIsNone(reach.update(.35, None, view))
        for t in (-.1, .45):
            reach.update(0., HandPose(.41, -.15), view)
            self.assertIsNone(reach.update(t, None, view))

    def test_elbow_alone_needs_strong_evidence_of_clipping(self):
        reach = ArmReach()
        view = ArmView(1., .45, .5, (.39, -.05))
        arm = reach.update(0., None, view)
        self.assertTrue(arm.estimated)
        self.assertGreater(arm.x, .8)
        for elbow in ((.1, -.1), (.2, .35), (.2, .85), None):
            self.assertIsNone(reach.update(.05, None, replace(view, elbow=elbow)))

    def stage(self, paired=False):
        rigs = [Rig(name, .75) for name in (("凯尔希", "阿米娅") if paired else ("阿米娅",))]
        for rig in rigs:
            self.addCleanup(rig.close)
        return MotionStage(*rigs)

    def test_single_side_recovers_smoothly_and_stale_stream_releases_both(self):
        stage = self.stage()
        view = ArmView(.46, .46, .46, (0., -.2))
        frame = MotionFrame(0., left=HandPose(-.42, -.1), right=HandPose(.1, -.41),
                            left_view=view, right_view=view)
        for i in range(16):
            sample = replace(frame, timestamp=i/30., right=frame.right if i < 6 else None)
            stage.advance(1/30., sample)
        self.assertFalse(stage.left.estimated)
        self.assertTrue(stage.right.estimated)
        self.assertEqual(stage.right.weight, 1.)
        side = stage.actor.front
        rig = stage.actor.rig
        self.assertLess(rig.palm(side).y(), rig.shoulder(side).y())
        before = stage.right.offset.y()
        sample = replace(frame, timestamp=16/30., right=HandPose(.16, .35))
        stage.advance(1/30., sample)
        self.assertFalse(stage.right.estimated)
        self.assertLess(stage.right.offset.y()-before, .4)
        for _ in range(20):
            stage.advance(1/30., sample)
        self.assertEqual((stage.right.weight, stage.left.weight), (0., 0.))

    def test_cropped_hand_cannot_start_or_complete_interaction(self):
        for gesture in ("open", "down"):
            stage = self.stage(paired=True)
            view = ArmView(1., .45, .5, (.32, -.05))
            frame = MotionFrame(0., right=HandPose(.41, -.2, gesture), right_view=view)
            for i in range(12):
                stage.advance(1/30., replace(frame, timestamp=i/30.))
            self.assertNotEqual(stage.action, "idle")
            for i in range(12, 70):
                stage.advance(1/30., replace(frame, timestamp=i/30., right=None))
                self.assertTrue(stage.right.estimated)
                self.assertFalse(stage.contact_confirmed)
                self.assertFalse(stage.right.waving())
            self.assertEqual(stage.action, "idle")
            self.assertIsNone(stage._strike)
            for i in range(70, 130):
                stage.advance(1/30., replace(frame, timestamp=i/30.))
                if stage.contact_confirmed:
                    break
            self.assertTrue(stage.contact_confirmed)

    def test_no_carryover_after_lost_person_or_disabling_compensation(self):
        stage = self.stage()
        frame = MotionFrame(0., right=HandPose(.39, 0.), right_view=ArmView(1., .4, .55))
        stage.advance(.04, frame)
        stage.advance(.04, MotionFrame(.04, tracked=False))
        stage.advance(.04, replace(frame, timestamp=.08, right=None))
        self.assertFalse(stage.right.estimated)
        stage.edge_compensation = False
        for i in range(4, 20):
            stage.advance(.04, replace(frame, timestamp=.04*i))
        self.assertAlmostEqual(stage.right.offset.x(), .39, places=5)
        stage.advance(.04, replace(frame, timestamp=.8, right=None))
        self.assertFalse(stage.right.estimated)
