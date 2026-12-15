"""Camera registry and selection tests. No hardware or model files required."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import sys
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from deskpet.mocap import worker


def device(index, name):
    return SimpleNamespace(cam_idx=index, cam_name=name)


class CameraDeviceTests(unittest.TestCase):
    def setUp(self):
        self.cv = Mock(CAP_MSMF=1400, CAP_DSHOW=700, error=RuntimeError)
        self.enumerate = self.cv.videoio_registry.enumerateDevices
        self.cv.VideoCapture.return_value.isOpened.return_value = False

    def test_listing_is_one_json_line_without_models_mediapipe_or_streams(self):
        self.enumerate.side_effect = [
            [device(0, "Integrated Camera"), device(3, " USB 摄像头 "), device(4, "USB 摄像头")],
            [device(0, "USB 摄像头"), device(1, "integrated camera"), device(2, "OBS"),
             device(3, "USB 摄像头"), device(5, "USB 摄像头")],
        ]
        with (patch.dict(sys.modules, cv2=self.cv, mediapipe=None),
              patch.object(sys, "argv", ["worker", "--list-cameras"]),
              patch.object(worker, "Thread") as thread,
              redirect_stdout(io.StringIO()) as output):
            self.assertIsNone(worker.main())
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertEqual(json.loads(output.getvalue()), {"cameras": [
            {"index": 0, "backend": 1400, "name": "Integrated Camera"},
            {"index": 3, "backend": 1400, "name": "USB 摄像头"},
            {"index": 4, "backend": 1400, "name": "USB 摄像头"},
            {"index": 2, "backend": 700, "name": "OBS"},
            {"index": 5, "backend": 700, "name": "USB 摄像头"},
        ]})
        self.assertEqual(self.enumerate.call_args_list, [call(1400), call(700)])
        thread.assert_not_called()
        self.cv.VideoCapture.assert_not_called()

    def test_missing_backend_keeps_other_devices_and_filters_invalid_entries(self):
        self.enumerate.side_effect = [RuntimeError(), [
            device(-1, "invalid"), device(1, ""), device(2, "bad\0name"), device(4, "External"),
        ]]
        self.assertEqual(worker._list_cameras(self.cv), [{"index": 4, "backend": 700, "name": "External"}])
        self.cv.VideoCapture.assert_not_called()

    def test_named_selection_requires_both_arguments_and_camera_mode(self):
        for args in (["--camera", "0", "--backend", "700"],
                     ["--camera", "0", "--camera-name", "OBS"],
                     ["--check", "--camera-name", "OBS", "--backend", "700"]):
            with (self.subTest(args=args), patch.object(sys, "argv", ["worker", "--models", ".", *args]),
                  redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc):
                worker.main()
            self.assertEqual(exc.exception.code, 2)

    def test_named_selection_uses_explicit_backend_after_validation(self):
        self.enumerate.return_value = [device(2, "-USB Camera")]
        args = ["worker", "--models", ".", "--camera", "2", "--backend", "700", "--camera-name=-USB Camera"]
        with (patch.dict(sys.modules, cv2=self.cv, mediapipe=Mock(), numpy=Mock()),
              patch.object(sys, "argv", args), patch.object(worker, "Thread"),
              patch.object(worker, "_models"), patch.object(worker, "_emit") as emit):
            worker.main()
        self.enumerate.assert_called_once_with(700)
        self.cv.VideoCapture.assert_called_once_with(2, 700)
        self.cv.VideoCapture.return_value.release.assert_called_once()
        self.assertNotIn("编号", emit.call_args.args[0]["error"])

    def test_missing_or_reordered_selection_never_opens_a_camera(self):
        args = SimpleNamespace(camera=1, backend=1400, camera_name="Selected")
        for devices in ([], [device(1, "Other"), device(2, "Selected")]):
            self.enumerate.return_value = devices
            with self.subTest(devices=devices), patch.object(worker, "_emit") as emit:
                worker._track(self.cv, None, None, None, args, Event())
                self.assertIn("刷新", emit.call_args.args[0]["error"])
        self.cv.VideoCapture.assert_not_called()

    def test_manual_index_preserves_automatic_backend_choice(self):
        with patch.object(worker, "_emit"):
            worker._track(self.cv, None, None, None, SimpleNamespace(camera=2, backend=None), Event())
        self.enumerate.assert_not_called()
        self.cv.VideoCapture.assert_called_once_with(2)


if __name__ == "__main__":
    unittest.main()
