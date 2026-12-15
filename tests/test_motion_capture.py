"""Local tracker protocol and geometry tests. No device or ML dependency."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication

from deskpet.mocap import capture
from deskpet.mocap.frame import ArmView, BodyOutline, HandPose, MotionFrame
from deskpet.mocap.worker import ShoulderTrack, _track, motion_frame


def point(x, y, z=0., visible=1.):
    return SimpleNamespace(x=x, y=y, z=z, visibility=visible, presence=visible)


def hand(x, y, dx, dy):
    return [point(x, y)] + [point(x+dx*i, y+dy*i) for _ in range(5) for i in range(1, 5)]


class MotionFrameTests(unittest.TestCase):
    def setUp(self):
        self.body = [point(.5, .4) for _ in range(33)]
        self.body[11:13] = [point(.35, .5), point(.65, .5)]
        self.body[15:17] = [point(.15, .35), point(.85, .32)]
        self.hands = [hand(.85, .32, .03, 0.), hand(.15, .35, 0., -.03)]
        self.face = SimpleNamespace(face_landmarks=[], facial_transformation_matrixes=[], face_blendshapes=[])

    def frame(self, mirror=True, tracker=None, timestamp=2.):
        values = motion_frame(timestamp, 640, 480, SimpleNamespace(pose_landmarks=[self.body] if self.body else []),
                              self.face, SimpleNamespace(hand_landmarks=self.hands), mirror, tracker)
        return MotionFrame.from_dict(values)

    def test_frame_mirrors_hand_targets_and_converts_pixels_to_arm_lengths(self):
        a, b = self.frame(False), self.frame(True)
        self.assertEqual((a.left.gesture, b.left.gesture), ("open", "down"))
        self.assertAlmostEqual(a.left.x, -.2/.45)
        self.assertAlmostEqual(a.left.x, -b.right.x)
        self.assertAlmostEqual(b.left.y, -.18*.75/.45)
        self.assertAlmostEqual(b.left.x, -a.right.x)

    def test_outline_contains_only_selected_body_points_and_unpaired_mirrored_hands(self):
        self.body[0] = point(.2, .3, z=1.)
        self.hands.append(hand(.5, .5, .02, 0.))
        plain, mirror = self.frame(False).outline, self.frame(True).outline
        self.assertEqual(plain.aspect, 4/3)
        self.assertEqual(len(plain.body), 25)
        self.assertEqual([i for i, p in enumerate(plain.body) if p is not None],
                         [0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24])
        self.assertEqual(plain.body[0], (.2, .3))
        self.assertEqual(mirror.body[0], (.8, .3))
        self.assertEqual([len(hand) for hand in mirror.hands], [21, 21])
        for hand_a, hand_b in zip(plain.hands, mirror.hands):
            for (x, y), flipped in zip(hand_a, hand_b):
                self.assertEqual(flipped, (1.-x, y))

    def test_outline_survives_missing_shoulders_pose_and_empty_scene_without_predictions(self):
        self.body[11].visibility = .2
        self.body[12].x = 1.01
        self.hands[0][8].y = -.1
        self.hands[0][9].presence = .1
        self.hands[1].pop()
        frame = self.frame(False)
        self.assertFalse(frame.tracked)
        self.assertEqual(frame.outline.body[11:13], (None, None))
        self.assertEqual(frame.outline.body[15], (.15, .35))
        self.assertEqual(frame.outline.hands[0][8:10], (None, None))
        self.assertIsNone(frame.outline.hands[1][20])
        self.body = []
        frame = self.frame(False)
        self.assertFalse(frame.tracked)
        self.assertEqual(frame.outline.body, (None,)*25)
        self.assertEqual(frame.outline.hands[0][0], (.85, .32))
        self.hands = []
        self.assertEqual(self.frame().outline, BodyOutline(4/3, (None,)*25, ()))

    def test_outline_protocol_is_optional_and_rejects_bad_coordinates_and_counts(self):
        self.assertIsNone(MotionFrame.from_dict({"timestamp": 1.}).outline)
        body = [[0., 1.]] + [None]*24
        palm = [[1., 0.]] + [None]*20
        data = dict(aspect=16/9, body=body, hands=[palm])
        frame = MotionFrame.from_dict(dict(timestamp=1., outline=data))
        self.assertEqual(frame.outline.hands[0][0], (1., 0.))
        for invalid in ([], {}, dict(data, aspect=0), dict(data, aspect=float("inf")),
                        dict(data, body=body[:-1]), dict(data, body=body+[None]),
                        dict(data, body=[[0, 1], [0, 1]] + [None]*23), dict(data, hands=[palm]*3),
                        dict(data, hands=[palm[:-1]]), dict(data, hands=[palm+[None]])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                MotionFrame.from_dict(dict(timestamp=1., outline=invalid))
        for bad in ([0], [0, 1, 2], [0, True], [1.01, 0], [0, -.01], [float("nan"), .5]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                MotionFrame.from_dict(dict(timestamp=1., outline=dict(data, hands=[[bad]+palm[1:]])))

    def test_arm_view_uses_pixel_span_and_mirrors_edges_and_elbows(self):
        # Shoulder separation is (256, 192) pixels, giving a 480-pixel arm.
        self.body[11:15] = [point(.2, .3), point(.6, .7), point(.125, .2), point(.75, .85)]
        original, mirror = self.frame(False), self.frame(True)
        left, right = original.left_view, original.right_view
        self.assertAlmostEqual(left.left, 128/480)
        self.assertAlmostEqual(left.right, 512/480)
        self.assertAlmostEqual(left.top, .3)
        self.assertAlmostEqual(left.elbow[0], -.1)
        self.assertAlmostEqual(left.elbow[1], -.1)
        self.assertAlmostEqual(right.elbow[0], .2)
        self.assertAlmostEqual(right.elbow[1], .15)
        for view, flipped in ((left, mirror.right_view), (right, mirror.left_view)):
            self.assertAlmostEqual(view.left, flipped.right)
            self.assertAlmostEqual(view.right, flipped.left)
            self.assertAlmostEqual(view.top, flipped.top)
            self.assertAlmostEqual(view.elbow[0], -flipped.elbow[0])
            self.assertAlmostEqual(view.elbow[1], flipped.elbow[1])

    def test_out_of_frame_wrists_leave_only_visible_elbows(self):
        self.body[13:17] = [point(0., .6), point(1., .4), point(-.01, .3), point(.8, -.01)]
        frame = self.frame(False)
        self.assertIsNone(frame.left)
        self.assertIsNone(frame.right)
        self.assertAlmostEqual(frame.left_view.elbow[0], -frame.left_view.left)
        self.assertAlmostEqual(frame.right_view.elbow[0], frame.right_view.right)
        self.body[13:15] = [point(.1, 1.01), point(.9, .6, visible=.49)]
        frame = self.frame(False)
        self.assertIsNone(frame.left_view.elbow)
        self.assertIsNone(frame.right_view.elbow)
        self.body[11] = point(.1, -.01)
        frame = self.frame(False)
        self.assertFalse(frame.tracked)
        self.assertIsNone(frame.left_view)
        self.assertIsNone(frame.right_view)

    def test_clipped_fingers_keep_palm_position_but_clear_both_gestures(self):
        before = self.frame(False)
        self.assertEqual((before.left.gesture, before.right.gesture), ("open", "down"))
        self.hands[0][8].x = 1.01
        self.hands[1][20].y = -.01
        after = self.frame(False)
        for old, new in ((before.left, after.left), (before.right, after.right)):
            self.assertEqual(new, HandPose(old.x, old.y, nose_distance=old.nose_distance))

    def test_partial_hand_or_clipped_palm_falls_back_to_pose_wrist(self):
        self.hands[0][9].x = 1.01
        self.hands[1].pop()
        frame = self.frame(False)
        self.hands = []
        wrists = self.frame(False)
        for dropped, pose in ((frame.left, wrists.left), (frame.right, wrists.right)):
            self.assertEqual(dropped, HandPose(pose.x, pose.y))
            self.assertIsNone(dropped.nose_distance)
        self.assertEqual((frame.left.gesture, frame.right.gesture), ("", ""))

    def test_arm_view_protocol_accepts_json_elbow_and_suppresses_estimated_gesture(self):
        frame = MotionFrame.from_dict(dict(timestamp=2., left_view=dict(left=0, right=1, top=0, elbow=[.2, -.1]),
                                           left=dict(x=.2, y=-.3, gesture="open", estimated=True)))
        self.assertEqual(frame.left_view, ArmView(0., 1., 0., (.2, -.1)))
        self.assertIsNone(frame.right_view)
        self.assertEqual(frame.left, HandPose(.2, -.3, "", True))
        with self.assertRaises(ValueError):
            MotionFrame.from_dict(dict(timestamp=2., right=dict(x=0, y=0, estimated=1)))

    def test_arm_view_protocol_rejects_malformed_limits_and_elbows(self):
        limits = dict(left=.3, right=.8, top=.4)
        for view in ([], {}, dict(limits, left=-.01), dict(limits, right=True), dict(limits, top=float("inf")),
                     dict(limits, elbow="00"), dict(limits, elbow=[1]), dict(limits, elbow=[0, 1, 2]),
                     dict(limits, elbow=[0, float("nan")])):
            with self.subTest(view=view), self.assertRaises(ValueError):
                MotionFrame.from_dict(dict(timestamp=2., right_view=view))

    def test_wrists_can_cross_and_low_confidence_releases_one_hand(self):
        self.body[15], self.body[16] = self.body[16], self.body[15]
        self.assertEqual(self.frame().right.gesture, "down")
        self.body[16].visibility = .02
        self.assertIsNone(self.frame().left)
        self.hands = []
        self.assertEqual(self.frame().right.gesture, "")

    def test_single_shoulder_reuses_recent_span_and_lean_only_for_visible_side(self):
        self.body[11].y = .43
        for mirror in (False, True):
            tracker = ShoulderTrack()
            self.body[11].x = .35
            original = self.frame(mirror, tracker)
            self.body[11].x = -.01
            for timestamp in (2.2, 2.4, 2.6, 2.8, 3.):
                frame = self.frame(mirror, tracker, timestamp)
                self.assertTrue(frame.tracked)
                self.assertEqual(frame.lean, original.lean)
                keep, lost = ("left", "right") if mirror else ("right", "left")
                self.assertEqual(getattr(frame, keep), getattr(original, keep))
                self.assertEqual(getattr(frame, keep+"_view"), getattr(original, keep+"_view"))
                self.assertIsNone(getattr(frame, lost))
                self.assertIsNone(getattr(frame, lost+"_view"))
            self.assertFalse(self.frame(mirror, tracker, 3.1).tracked)

    def test_shoulder_history_is_scoped_to_continuous_frames_from_one_source(self):
        for timestamp, mirror in ((1.9, False), (2., False), (2.6, False), (2.03, True)):
            with self.subTest(timestamp=timestamp, mirror=mirror):
                tracker = ShoulderTrack()
                self.body[12].visibility = 1.
                self.frame(False, tracker)
                self.body[12].visibility = .2
                self.assertFalse(self.frame(mirror, tracker, timestamp).tracked)
        tracker = ShoulderTrack()
        self.body[12].visibility = 1.
        self.frame(False, tracker)
        body, self.body = self.body, []
        self.assertFalse(self.frame(False, tracker, 2.05).tracked)
        self.body = body
        self.body[12].visibility = .2
        self.assertFalse(self.frame(False, tracker, 2.1).tracked)

    def test_shoulder_width_is_smoothed_without_lagging_a_horizontal_shift(self):
        tracker = ShoulderTrack()
        original = self.frame(False, tracker)
        for p in self.body + self.hands[0] + self.hands[1]:
            p.x -= .11
        self.hands.reverse()
        shifted = self.frame(False, tracker, 2.04)
        for a, b in ((original.left, shifted.left), (original.right, shifted.right)):
            self.assertAlmostEqual(a.x, b.x)
            self.assertAlmostEqual(a.y, b.y)
            self.assertEqual(a.gesture, b.gesture)
        self.body[11].x -= .06
        smoothed = self.frame(False, tracker, 2.08)
        self.assertLess(smoothed.right.x, shifted.right.x)
        self.assertGreater(smoothed.right.x, self.frame(False).right.x)

    def test_weak_wrist_needs_recent_unique_hand_match_relative_to_shoulder(self):
        tracker = ShoulderTrack()
        original = self.frame(False, tracker)
        self.body[16].visibility = .3
        self.assertIsNone(self.frame(False).right)
        for p in self.body + self.hands[0] + self.hands[1]:
            p.x -= .11
        recovered = self.frame(False, tracker, 2.1)
        self.assertEqual(recovered.right.gesture, "down")
        self.assertAlmostEqual(recovered.right.x, original.right.x)
        self.assertIsNone(self.frame(False, tracker, 2.28).right)

    def test_ambiguous_or_out_of_frame_wrists_cannot_borrow_a_gesture(self):
        tracker = ShoulderTrack()
        self.frame(False, tracker)
        self.body[16].visibility = .3
        self.hands[1] = hand(.86, .32, 0., -.03)
        self.assertIsNone(self.frame(False, tracker, 2.04).right)
        self.hands.pop()
        self.body[15] = point(.84, .32)
        frame = self.frame(False, tracker, 2.08)
        self.assertEqual(frame.left.gesture, "")
        self.assertIsNone(frame.right)
        self.body[16] = point(1.01, .32)
        self.assertIsNone(self.frame(False, tracker, 2.12).right)

    def test_closed_hand_beside_nose_overrides_misplaced_pose_wrist_when_leaning(self):
        # At this angle the right wrist is slightly closer to the left
        # shoulder, and the pose detector places it back by the shoulder.
        def pixel(x, y):
            return point((x-1500)/640., (y-960)/480.)

        self.body[11:17] = [pixel(1725, 1251), pixel(1936, 1215), point(-1., -1.),
                            point(-1., -1.), point(-1., -1.), pixel(1905, 1228)]
        self.body[0] = pixel(1690, 1090)
        face = [pixel(1773, 1133) for _ in range(478)]
        self.face.face_landmarks = [face]
        fist = [pixel(1817, 1166)] + [pixel(1817+x, 1145) for x in range(-10, 10)]
        self.hands = [fist]
        for mirror in (False, True):
            tracker = ShoulderTrack()
            first = self.frame(mirror, tracker)
            wrist = first.left if mirror else first.right
            self.assertEqual(wrist.gesture, "")
            self.assertAlmostEqual(wrist.nose_distance, (44**2+33**2)**.5/(211**2+36**2)**.5)
            self.assertIsNone(first.right if mirror else first.left)
            self.body[16].visibility = .1
            moved = self.frame(mirror, tracker, 2.1)
            self.assertEqual(moved.left if mirror else moved.right, wrist)
            self.body[16].visibility = 1.

    def test_two_real_palms_match_without_pose_wrists_and_ignore_detection_order(self):
        self.body[15:17] = [point(.5, .5, visible=.01), point(.5, .5, visible=.01)]
        for palm in self.hands:
            palm[5].x -= .03
            palm[17].x += .03
        tracker = ShoulderTrack()
        first = self.frame(False, tracker)
        self.assertLess(first.left.x, 0.)
        self.assertGreater(first.right.x, 0.)
        self.hands.reverse()
        second = self.frame(False, tracker, 2.05)
        self.assertEqual((second.left, second.right), (first.left, first.right))

    def test_hand_ambiguity_or_invalid_landmarks_cannot_signal_nose_contact(self):
        self.body[15:17] = [point(.5, .4, visible=.1), point(.5, .4, visible=.1)]
        self.hands = [hand(.5, .4, 0., -.03)]
        ambiguous = self.frame(False)
        self.assertIsNone(ambiguous.left)
        self.assertIsNone(ambiguous.right)
        self.body[16] = point(.56, .4)
        self.hands = [hand(.56, .4, 0., -.03), hand(.57, .4, .03, 0.)]
        self.assertIsNone(self.frame(False).right.nose_distance)
        self.hands = [hand(1.01, .4, -.03, 0.)]
        self.assertIsNone(self.frame(False).right.nose_distance)
        self.hands = []
        self.assertAlmostEqual(self.frame(False).right.nose_distance, .2)
        self.body[16].visibility = .65
        self.assertIsNone(self.frame(False).right.nose_distance)
        self.body[0].visibility = .2
        self.body[16].visibility = 1.
        self.assertIsNone(self.frame(False).right.nose_distance)

    def test_hand_dropout_keeps_palm_reference_but_measures_only_current_wrist(self):
        tracker = ShoulderTrack()
        self.body[16].x = .84
        original = self.frame(False, tracker).right
        self.hands = []
        fallback = self.frame(False, tracker, 2.05).right
        self.assertAlmostEqual(original.x, fallback.x)
        self.assertAlmostEqual(original.y, fallback.y)
        self.assertEqual(fallback.gesture, "")
        self.assertNotEqual(original.nose_distance, fallback.nose_distance)
        self.frame(False, tracker, 2.25)
        self.assertEqual(self.frame(False, tracker, 2.42).right, self.frame(False).right)

    def test_no_person_returns_untracked_frame_and_face_only_still_animates(self):
        self.body = []
        self.assertFalse(self.frame().tracked)
        eyes = [point(.5, .3) for _ in range(478)]
        eyes[33], eyes[263] = point(.4, .3), point(.6, .4)
        self.face.face_landmarks = [eyes]
        self.face.facial_transformation_matrixes = [[[1., 0., 0.], [0., .98, -.2], [0., .2, .98]]]
        scores = {"eyeBlinkLeft": .6, "eyeBlinkRight": .8, "jawOpen": .9, "mouthSmileRight": .5}
        self.face.face_blendshapes = [[SimpleNamespace(category_name=k, score=v) for k, v in scores.items()]]
        frame = self.frame()
        self.assertTrue(frame.tracked)
        self.assertLess(frame.tilt, 0.)
        self.assertGreater(frame.nod, 0.)
        self.assertEqual((frame.blink, frame.smile, frame.mouth), (.7, .25, 1.))
        self.assertIsNone(frame.right)

    def test_camera_failure_releases_stream(self):
        for opened in (False, True):
            cv = Mock()
            stream = cv.VideoCapture.return_value
            stream.isOpened.return_value = opened
            stream.read.return_value = False, None
            with patch("deskpet.mocap.worker._emit") as emit:
                _track(cv, None, None, None, SimpleNamespace(camera=0), SimpleNamespace(is_set=lambda: False))
            stream.release.assert_called_once()
            self.assertIn("error", emit.call_args.args[0])


class CaptureProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.helper = capture.MotionCapture()
        self.frames, self.errors, self.stops = [], [], []
        self.helper.frame.connect(self.frames.append)
        self.helper.error.connect(self.errors.append)
        self.helper.stopped.connect(lambda: self.stops.append(True))
        self.addCleanup(self.helper.shutdown)

    def wait_for(self, values):
        until = monotonic()+5.
        while not values and monotonic() < until:
            self.app.processEvents()
            sleep(.005)
        self.assertTrue(values)

    def run_helper(self, code):
        # Replace the entire process invocation. The synthetic worker does not
        # import cv2 or need the optional models.
        self.enterContext(patch.object(capture, "_tracker",
                                       side_effect=lambda: (Path(sys.executable), ["-c", code], Path("."))))
        self.enterContext(patch.object(self.helper, "availability", return_value=""))
        self.assertTrue(self.helper.start())

    def test_offline_protocol_forwards_pose_and_closes_child_stdin(self):
        self.run_helper("""import sys
print('{"timestamp":2.3,"tracked":false}',flush=True)
sys.stdin.read()
""")
        self.wait_for(self.frames)
        self.assertEqual(self.frames, [MotionFrame(2.3, tracked=False)])
        self.helper.stop()
        self.helper.stop()
        self.wait_for(self.stops)
        self.assertFalse(self.errors)
        self.assertEqual(len(self.stops), 1)

    def test_stop_watcher_allows_fd_access_during_startup_and_detects_eof(self):
        # A blocked os.read(0) holds the Windows CRT file descriptor lock.
        # Mimic a native library duplicating stdin before it can emit any frames.
        script = """
import os, sys, threading
from deskpet.mocap.worker import _wait_for_stop
done = threading.Event()
threading.Thread(target=_wait_for_stop, args=(done,), daemon=True).start()
assert not done.wait(.15)
os.close(os.dup(sys.stdin.fileno()))
print('ready', flush=True)
assert done.wait(5.)
"""
        process = QProcess()
        process.setWorkingDirectory(str(capture.ROOT))
        process.start(sys.executable, ["-B", "-c", script])
        try:
            self.assertTrue(process.waitForReadyRead(4000))
            self.assertEqual(bytes(process.readLine()).strip(), b"ready")
        finally:
            process.closeWriteChannel()
            if not process.waitForFinished(2000):
                process.kill()
                process.waitForFinished(1000)
        self.assertEqual(process.exitCode(), 0, bytes(process.readAllStandardError()))

    def test_discovery_and_selection_use_the_same_name_index_and_backend(self):
        code = """import sys, json
args = sys.argv[1:]
if args == ['--list-cameras']:
    print(json.dumps({'cameras': [{'name': '-摄像头 A', 'index': 3, 'backend': 700}]}))
else:
    assert args[:5] == ['--camera','3','--backend','700','--camera-name=-摄像头 A']
    print(json.dumps({'timestamp': 1.}), flush=True)
    sys.stdin.read()
"""
        results = []
        self.helper.cameras.connect(lambda cameras, error: results.append((cameras, error)))
        device = capture.Camera("-摄像头 A", 3, 700)
        with patch.object(capture, "_tracker", side_effect=lambda: (Path(sys.executable), ["-c", code], Path("."))), \
                patch.object(self.helper, "availability", return_value=""):
            self.helper.list_cameras()
            self.wait_for(results)
            self.assertEqual(results, [([device], "")])
            self.assertIsNone(self.helper._process)
            self.assertTrue(self.helper.start(device))
            self.wait_for(self.frames)
            self.helper.stop()
            self.wait_for(self.stops)
            self.assertFalse(self.errors)

    def test_discovery_fails_gracefully_with_old_addon(self):
        results = []
        self.helper.cameras.connect(lambda cameras, error: results.append((cameras, error)))
        with patch.object(capture, "_tracker", return_value=(Path(sys.executable), ["-c", "print('{}')"], Path("."))):
            self.helper.list_cameras()
            self.wait_for(results)
        self.assertEqual(results[0][0], [])
        self.assertIn("更新", results[0][1])
        self.assertFalse(self.errors or self.stops)

    def test_invalid_data_or_worker_failure_reported_once(self):
        self.run_helper("""print('{"timestamp":NaN}')""")
        self.wait_for(self.stops)
        self.assertEqual(len(self.errors), 1)
        self.assertFalse(self.frames)

    def test_restart_waits_for_release_and_latest_request_wins(self):
        self.run_helper("""import sys, json
print(json.dumps({'timestamp':int(sys.argv[sys.argv.index('--camera')+1])}),flush=True)
sys.stdin.read()
""")
        self.wait_for(self.frames)
        self.frames.clear()
        self.helper.stop()
        self.assertTrue(self.helper.start(camera=1))
        self.assertTrue(self.helper.start(camera=2))
        self.wait_for(self.frames)
        self.assertEqual([f.timestamp for f in self.frames], [2.])
        self.assertFalse(self.stops)
        self.helper.stop()
        self.wait_for(self.stops)
        self.assertFalse(self.errors)

    def test_exit_reaps_an_unresponsive_worker_and_cancels_pending_restart(self):
        self.run_helper("""import time
print('{"timestamp":1}',flush=True)
time.sleep(10)
""")
        self.wait_for(self.frames)
        self.helper.stop()
        self.assertTrue(self.helper.start())
        self.helper.shutdown()
        self.assertEqual(self.stops, [True])
        self.assertFalse(self.helper.start())
        self.assertFalse(self.errors)

    def test_missing_models_do_not_launch_anything(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        with patch.object(capture, "_tracker", return_value=(Path(sys.executable), [], folder)):
            self.assertFalse(self.helper.start())
            self.assertIn("模型", self.errors[0])
