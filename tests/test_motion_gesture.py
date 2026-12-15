"""Camera-free tests using MediaPipe's 21-point hand layout in camera pixels."""
import math
import unittest

from deskpet.mocap.worker import _gesture


def hand(elevation=0., *, toward_camera=False, curl=0., fingers=4, reach=30.):
    """Raise the fingertips from horizontal, then curl them out of the palm plane."""
    angle = math.radians(elevation)

    def joint(length, spread=0., depth=0.):
        x = length*math.cos(angle) + spread*math.sin(angle)
        y = -length*math.sin(angle) + spread*math.cos(angle)
        if toward_camera:
            x, depth = depth, -x
        return 310.+x, 230.+y, depth

    points = [joint(0.)]
    points.extend(joint(i*12., -i*8.) for i in range(1, 5))  # Thumb
    for i, spread in enumerate((-18., -6., 6., 18.)):
        points.extend((joint(50., spread), joint(80., spread)))
        bend = math.radians(curl if i < fingers else 150.)
        for distance in (reach*.55, reach):
            points.append(joint(80.+distance*math.cos(bend), spread, distance*math.sin(bend)))
    return points


class MotionGestureTest(unittest.TestCase):
    def assert_gesture(self, expected, points):
        for mirror in (False, True):
            with self.subTest(mirror=mirror):
                sample = [(640.-x, y, z) for x, y, z in points] if mirror else points
                self.assertEqual(_gesture(sample), expected)

    def test_horizontal_and_gently_sloping_fingers_pat_the_head(self):
        for angle in (0., -35., 20.):
            with self.subTest(elevation=angle):
                self.assert_gesture("down", hand(angle))

    def test_shortened_fingers_pointing_at_camera_still_pat(self):
        # There is no wrist-to-tip displacement in the image plane on average.
        self.assert_gesture("down", hand(toward_camera=True, reach=15.))

    def test_bent_wrist_with_level_fingers_is_not_a_high_five(self):
        points = hand(toward_camera=True)
        points[0] = (310., 290., -50.)
        self.assert_gesture("down", points)

    def test_upright_palm_facing_camera_is_for_high_five(self):
        self.assert_gesture("open", hand(90.))
        self.assert_gesture("open", hand(65., toward_camera=True))

    def test_slight_curl_or_one_folded_finger_preserves_direction(self):
        for angle, action in ((0., "down"), (90., "open")):
            with self.subTest(elevation=angle):
                self.assert_gesture(action, hand(angle, curl=25., fingers=3))

    def test_fist_two_fingers_and_hanging_hand_do_not_trigger(self):
        for count in (0, 1, 2):
            with self.subTest(extended=count):
                self.assert_gesture("", hand(fingers=count))
        self.assert_gesture("", hand(-75.))
        self.assert_gesture("", [(320., 240., 0.)]*21)

    def test_claw_bent_in_depth_is_not_an_open_hand(self):
        # These fingers look straight in 2D and pass the wrist-distance test.
        self.assert_gesture("", hand(curl=65.))
