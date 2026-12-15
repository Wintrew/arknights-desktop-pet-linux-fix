"""Offline shoulder-relative controls from synthetic camera landmarks to real rigs."""
from dataclasses import replace
from itertools import product
import math
from types import SimpleNamespace
import unittest

from deskpet.animation.contacts import world_anchor
from deskpet.animation.rig import Rig
from deskpet.mocap.frame import MotionFrame
from deskpet.mocap.pose import MotionStage
from deskpet.mocap.worker import ShoulderTrack, motion_frame
from tests.test_motion_gesture import hand


DT = 1./30.


def sample(tick, *, side="right", x=0., y=-.15, lean=0., centre=320., gesture="down", tracker=None):
    """One 640×480 frame. Offset the palm centre from its own shoulder in arm lengths."""
    def point(px, py, z=0.):
        return SimpleNamespace(x=px/640., y=py/480., z=z/640., visibility=1., presence=1.)

    # The shoulders are 200 pixels apart, even when the torso tilts.
    pose = [point(-1., -1.) for _ in range(33)]
    angle = math.radians(lean)
    for i, dx in ((11, -100.), (12, 100.)):
        sx, sy = centre+dx*math.cos(angle), 280.+dx*math.sin(angle)
        pose[i] = point(sx, sy)
        pose[i+2] = point(sx, sy+75.)
    index = 11 if side == "left" else 12
    shoulder = pose[index]
    # A flat palm reaches toward the camera. A vertical palm faces it.
    shape = hand(90.) if gesture == "open" else hand(toward_camera=True)
    base = [shape[i] for i in (0, 5, 9, 13, 17)]
    ox, oy = (sum(p[i] for p in base)/5 for i in (0, 1))
    palm_x, palm_y = shoulder.x*640.+300.*x, shoulder.y*480.+300.*y
    landmarks = [point(palm_x+.7*(a-ox), palm_y+.7*(b-oy), .7*c) for a, b, c in shape]
    pose[index+4] = landmarks[0]
    hands = SimpleNamespace(hand_landmarks=[landmarks] if gesture else [])
    face = SimpleNamespace(face_landmarks=[], facial_transformation_matrixes=[], face_blendshapes=[])
    result = motion_frame(tick*DT, 640, 480, SimpleNamespace(pose_landmarks=[pose]),
                          face, hands, False, tracker=tracker)
    return MotionFrame.from_dict(result)


class MotionOffsetTest(unittest.TestCase):
    def stage(self, paired=True):
        actor = Rig("凯尔希")
        self.addCleanup(actor.close)
        if not paired:
            return MotionStage(actor)
        guest = Rig("阿米娅")
        self.addCleanup(guest.close)
        return MotionStage(actor, guest)

    def contact(self, stage, frames, action):
        for count, frame in enumerate(frames, 1):
            stage.advance(DT, frame)
            if not stage.contact_confirmed:
                continue
            self.assertEqual(stage.action, action)
            palm = world_anchor(stage.actor, "hand", stage.actor.front)
            target = (stage.pat_target if action == "pat"
                      else world_anchor(stage.partner, "hand", stage.partner.front))
            gap = (palm-target).manhattanLength()
            self.assertLess(gap, 3. if action == "pat" else 2.)
            return count
        self.fail(f"No {action} contact within the available frames")

    def test_either_palm_near_its_shoulder_can_pat_when_leaning(self):
        for side, x, y, lean in product(("left", "right"), (0., -.15), (-.15, -.65), (-15., 15.)):
            with self.subTest(side=side, x=x, y=y, lean=lean):
                frame = sample(0, side=side, x=x, y=y, lean=lean)
                palm = getattr(frame, side)
                self.assertEqual(palm.gesture, "down")
                self.assertAlmostEqual(palm.x, x)
                self.assertAlmostEqual(palm.y, y)
                self.assertAlmostEqual(frame.lean, lean)
                frames = (replace(frame, timestamp=i*DT) for i in range(20))
                self.contact(self.stage(), frames, "pat")

    def test_low_repeated_alternating_or_estimated_palms_do_not_start_a_pat(self):
        frame = sample(0)
        for case in ("low", "repeated", "alternating", "estimated"):
            with self.subTest(case=case):
                stage = self.stage()
                for i in range(26):
                    if case == "low":
                        incoming = sample(i, y=.35)
                    elif case == "repeated":
                        incoming = frame
                    elif case == "alternating":
                        incoming = sample(i, side="left" if i % 2 else "right")
                    else:
                        incoming = replace(frame, timestamp=i*DT, right=replace(frame.right, estimated=True))
                    stage.advance(DT, incoming)
                    self.assertEqual(stage.action, "idle")
                    self.assertFalse(stage.contact_confirmed)

    def test_intermittent_missing_fingers_at_half_the_render_rate(self):
        # A 15 Hz camera drops one finger detection out of four. Each
        # observation appears twice on the 30 Hz stage.
        frames = [sample(i, gesture="" if i % 8 == 6 else "down") for i in range(0, 28, 2)]
        count = self.contact(self.stage(), (f for f in frames for _ in range(2)), "pat")
        self.assertEqual(frames[(count-1)//2].right.gesture, "down")

    def test_visible_palm_at_right_edge_can_high_five_then_pat_without_lowering(self):
        stage = self.stage()
        upright = sample(0, x=-.04, centre=510., gesture="open")
        self.assertEqual(upright.right.gesture, "open")
        self.assertLess(upright.right_view.right, .15)
        clap = (replace(upright, timestamp=i*DT) for i in range(30))
        count = self.contact(stage, clap, "high_five")
        flat = (sample(i, x=-.04, centre=510.) for i in range(count, count+22))
        self.contact(stage, flat, "pat")

    def test_sliding_sideways_preserves_arm_amplitude(self):
        for side, x in (("left", -.28), ("right", .28)):
            with self.subTest(side=side):
                stage = self.stage(paired=False)
                tracker = ShoulderTrack()
                rig = stage.actor.rig
                index = stage.actor.sides[0 if side == "left" else 1]
                for i in range(6):  # Let the tracking weight settle before measuring the palm.
                    stage.advance(DT, sample(i, side=side, x=x, tracker=tracker))
                baseline = (rig.palm(index)-rig.shoulder(index))/rig.arm_span(index)
                self.assertGreater(abs(baseline.x()), abs(x))
                for i, centre in enumerate((240., 210., 320., 400., 430.), 6):
                    frame = sample(i, side=side, x=x, centre=centre, tracker=tracker)
                    self.assertEqual(getattr(frame, side).gesture, "down")
                    stage.advance(DT, frame)
                    delta = (rig.palm(index)-rig.shoulder(index))/rig.arm_span(index)
                    self.assertLess((delta-baseline).manhattanLength(), .005)
