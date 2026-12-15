"""Measure the rendered Amiya rig in arm lengths, without camera hardware."""
import math
import unittest

from PySide6.QtCore import QPointF

from deskpet.animation.rig import Rig
from deskpet.mocap.frame import HandPose, MotionFrame
from deskpet.mocap.pose import MotionStage


DT = 1./30.


def length(point):
    return math.hypot(point.x(), point.y())


def peak_step(points):
    return max(length(b-a) for a, b in zip(points, points[1:]))


class MotionStabilityTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig("阿米娅")
        self.addCleanup(self.rig.close)
        self.stage = MotionStage(self.rig)

    def follow(self, positions):
        """Drive both arms symmetrically. Factor out the body's idle motion."""
        traces = [[], []]
        for point in positions:
            left = HandPose(-point[0], point[1]) if point else None
            right = HandPose(*point) if point else None
            self.stage.advance(DT, MotionFrame(self.stage.time+DT, left=left, right=right))
            for side, trace, sign in zip(self.stage.actor.sides, traces, (-1., 1.)):
                shoulder = self.rig.shoulder(side)
                span = self.rig.arm_span(side)
                palm = (self.rig.palm(side)-shoulder)/span
                elbow = (self.rig.elbow(side)-shoulder)/span
                trace.append((QPointF(sign*palm.x(), palm.y()), QPointF(sign*elbow.x(), elbow.y())))
        return [tuple(zip(*trace)) for trace in traces]

    def test_quiet_hand_suppresses_small_measurement_noise(self):
        goal = QPointF(.38, -.47)
        frames = [(.38+.022*math.sin(i*1.3), -.47+.022*math.cos(i*1.7)) for i in range(60)]
        for palms, elbows in self.follow(frames):
            stable = palms[12:]
            rms = math.sqrt(sum(length(p-goal)**2 for p in stable)/len(stable))
            self.assertLess(rms, .01)
            self.assertLess(peak_step(elbows[12:]), .02)

    def test_folding_at_shoulder_does_not_spin_the_forearm(self):
        # A small error circles the shoulder inside the arm's minimum reach.
        frames = [(.047*math.sin(i*1.4), .05*math.cos(i*1.4)) for i in range(60)]
        for palms, elbows in self.follow(frames):
            self.assertLess(max(map(length, palms[12:])), .5)
            self.assertLess(peak_step(palms[12:]), .05)
            self.assertLess(peak_step(elbows[12:]), .05)

    def test_elbow_does_not_flip_when_hand_crosses_vertical(self):
        frames = [(.13*math.sin(i*.17), -.5) for i in range(75)]
        for palms, elbows in self.follow(frames):
            xs = [p.x() for p in palms[12:]]
            self.assertLess(min(xs), -.08)
            self.assertGreater(max(xs), .08)
            self.assertLess(peak_step(elbows[12:]), .08)

    def test_brief_hand_dropouts_keep_a_raised_pose(self):
        frames = [None if i % 16 in (10, 11) else (.1, -.45) for i in range(50)]
        for palms, elbows in self.follow(frames):
            self.assertLess(max(p.y() for p in palms[8:]), -.35)
            self.assertLess(peak_step(palms[8:]), .05)
            self.assertLess(peak_step(elbows[8:]), .05)

    def test_fast_raise_reaches_the_target_within_a_tenth_of_a_second(self):
        for palms, _ in self.follow([(.36, .71)]*12 + [(.36, -.77)]*3):
            self.assertGreater(palms[11].y(), .6)
            self.assertLess(length(palms[-1]-QPointF(.36, -.77)), .1)

    def test_tracking_loss_and_stream_timeout_both_return_to_idle(self):
        for source in ("lost_person", "stopped_stream"):
            with self.subTest(source=source):
                for palms, _ in self.follow([(.4, -.65)]*12):
                    self.assertLess(palms[-1].y(), -.55)
                for _ in range(15):
                    frame = MotionFrame(self.stage.time+DT, tracked=False) if source == "lost_person" else None
                    self.stage.advance(DT, frame)
                    self.assertFalse(self.stage.contact_confirmed)
                for side in self.stage.actor.sides:
                    delta = self.rig.palm(side)-self.rig.shoulder(side)
                    self.assertGreater(delta.y(), .5*self.rig.arm_span(side))
