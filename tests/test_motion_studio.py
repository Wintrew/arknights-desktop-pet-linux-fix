"""Exercise the two broadcast modes without a camera, OBS, or the optional helper."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from deskpet.animation.outfits import CLOUD_STUDIO
from deskpet.animation.roster import ROSTER
from deskpet.animation.wheelchair import uses_seat
from deskpet.mocap.capture import Camera
from deskpet.mocap.frame import ArmView, BodyOutline, HandPose, MotionFrame, demo_frame
from deskpet.mocap.outline import _guide
from deskpet.mocap.scene import ACCENTS, BACKGROUNDS, CHAT_RECT, WIDTH, HEIGHT
from deskpet.mocap.studio import Calibration, HOST, OBS_WINDOW, Studio, UOFFICIAL


class CalibrationTest(unittest.TestCase):
    def test_wait_for_two_uninterrupted_seconds_and_subtract_median(self):
        calibration = Calibration()
        for t in (0., .2, .4, .6):
            self.assertIsNone(calibration.apply(MotionFrame(t, tilt=-15.)))
        lost = MotionFrame(.7, tracked=False)
        self.assertEqual(calibration.apply(lost), lost)
        for i in range(10):
            self.assertIsNone(calibration.apply(MotionFrame(1.+i*.2, tilt=4., nod=1., lean=-2.)))
        self.assertIsNone(calibration.apply(MotionFrame(3.5, tilt=10.)))
        for i in range(1, 10):
            self.assertIsNone(calibration.apply(MotionFrame(3.5+i*.2, tilt=3., nod=2., lean=-1.)))
        frame = calibration.apply(MotionFrame(5.5, tilt=5., nod=2., lean=1., mouth=.6))
        self.assertEqual(frame, MotionFrame(5.5, tilt=2., lean=2., mouth=.6))


class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.s = self.open_studio()

    def open_studio(self, home=None):
        studio = Studio(home)
        self.addCleanup(studio.deleteLater)
        self.addCleanup(studio.close)
        for view in (studio, studio.obs, studio.floating):
            view.setAttribute(Qt.WA_DontShowOnScreen)
        with patch.object(studio.capture, "list_cameras", side_effect=lambda: studio.capture.cameras.emit([], "")):
            studio.show()
        studio.timer.stop()  # Step the clock ourselves.
        return studio

    def render(self):
        image = QImage(WIDTH, HEIGHT, QImage.Format_RGB32)
        with QPainter(image) as painter:
            self.s.scene.paint(painter)
        return image

    def test_one_capture_window_for_both_modes_and_live_switches(self):
        s = self.s
        self.assertEqual(s.role.currentText(), "阿米娅")
        self.assertFalse(s.camera.isChecked())
        with patch.object(s.capture, "start") as start:
            s.obs_button.click()
            s.float_button.click()
            s.demo.click()
            s.tick()
            self.assertEqual(s.scene.source, "demo")
            hwnd = s.obs.winId()
            self.assertEqual(s.obs.windowTitle(), OBS_WINDOW)
            self.assertEqual((s.obs.width(), s.obs.height()), (WIDTH, HEIGHT))
            s.mode.setCurrentIndex(1)
            self.assertEqual(s.scene.stage.actor.rig.name, HOST)
            self.assertEqual(s.scene.role, "阿米娅")
            self.assertEqual(s.role.findText(HOST), -1)
            self.assertEqual(s.scene.accent, ACCENTS["阿米娅"])
            self.assertIs(s.obs.scene, s.floating.scene)
            self.assertIs(s.preview.scene, s.obs.scene)
            s.role.setCurrentText("新约能天使")
            s.mode.setCurrentIndex(0)
            self.assertEqual(s.scene.role, "阿米娅")
            s.mode.setCurrentIndex(1)
            self.assertEqual(s.role.currentText(), "新约能天使")
            self.assertEqual(hwnd, s.obs.winId())
            s.close()
            self.assertFalse(s.obs.isVisible() or s.floating.isVisible())
            self.assertIsNone(s.preview.scene)
            start.assert_not_called()

    def test_solo_ignores_desktop_rider_and_saved_scooter_but_keeps_manual_choices(self):
        picnic = "build_char_1016_agoat2_epoque#34"
        scooter = "build_char_002_amiya_epoque#4"
        home = SimpleNamespace(rig=SimpleNamespace(name="纯烬艾雅法拉", outfit=picnic), settings=object())
        with patch("deskpet.mocap.studio.saved_outfit", return_value=scooter) as saved:
            s = self.open_studio(home)
            actor = s.scene.stage.actor
            self.assertEqual((actor.rig.name, actor.rig.outfit), ("阿米娅", ""))
            self.assertFalse(actor.rig.has_mount or uses_seat(actor.rig))
            self.assertEqual(len(actor.sides), 2)
            s.role.setCurrentText(home.rig.name)
            self.assertEqual(s.outfit.currentData(), "")
            s.role.setCurrentText("阿米娅")
            self.assertEqual(s.outfit.currentData(), "")
            saved.assert_not_called()
            s.outfit.setCurrentIndex(s.outfit.findData(scooter))
            s.mode.setCurrentIndex(1)
            self.assertEqual(s.scene.stage.actor.rig.name, HOST)
            guest = s.scene.stage.partner.rig
            self.assertEqual(guest.outfit, picnic)
            self.assertTrue(guest.has_mount)
            self.assertFalse(guest.mount_visible)
            s.mode.setCurrentIndex(0)
            self.assertEqual(s.scene.stage.actor.rig.outfit, scooter)
            s.role.setCurrentText(home.rig.name)
            s.outfit.setCurrentIndex(s.outfit.findData(picnic))
            s.scene.advance(.05, demo_frame(.7))
            self.assertFalse(s.scene.stage.actor.rig.mount_visible)

    def test_solo_prioritizes_two_free_hands_without_hiding_special_roles(self):
        s = self.s
        self.assertEqual(s.role.itemText(0), "阿米娅")
        for name in ("缪尔赛思", "Mon3tr", "予愿安洁莉娜", "蕾缪安", UOFFICIAL):
            self.assertGreater(s.role.findText(name), s.role.findText("新约能天使"))
        with patch("deskpet.mocap.studio.installed_roles", return_value=(UOFFICIAL, "蕾缪安", "塞雷娅")):
            s._roles(("阿米娅", ""))
        self.assertEqual(s.scene.role, "塞雷娅")
        with patch("deskpet.mocap.studio.installed_roles", return_value=(UOFFICIAL, "蕾缪安")):
            s._roles(("阿米娅", ""))
        self.assertIsNone(s.scene)
        s.role.setCurrentText(UOFFICIAL)
        self.assertEqual(s.scene.role, UOFFICIAL)

    def test_manually_selected_cloud_outfit_works_in_both_views(self):
        s = self.s
        s.role.setCurrentText(UOFFICIAL)
        self.assertEqual(s.outfit.currentData(), CLOUD_STUDIO)
        self.assertEqual(s.scene.cast[0][1].width(), 144)
        actor = s.scene.stage.actor
        self.assertEqual(actor.rig.outfit, CLOUD_STUDIO)
        self.assertFalse(uses_seat(actor.rig))
        self.assertFalse(actor.rig.profile.chair_only)
        self.assertEqual(len(actor.sides), 2)
        for tick in range(80):
            s.scene.advance(.05, demo_frame(.05*tick))
        for side in actor.sides:
            self.assertLess(actor.rig.palm(side).y(), actor.rig.shoulder(side).y())
        s.outfit.setCurrentIndex(s.outfit.findData(""))
        self.assertTrue(uses_seat(s.scene.stage.actor.rig))
        self.assertIs(s.floating.scene, s.obs.scene)
        s.mode.setCurrentIndex(1)
        s.role.setCurrentText(UOFFICIAL)
        self.assertEqual(s.scene.stage.partner.rig.outfit, CLOUD_STUDIO)
        seen = set()
        for tick in range(185):
            s.scene.advance(.05, demo_frame(.05*tick, True))
            if s.scene.stage.contact_confirmed:
                seen.add(s.scene.stage.action)
        self.assertEqual(seen, {"high_five", "pat"})
        s.mode.setCurrentIndex(0)
        self.assertTrue(uses_seat(s.scene.stage.actor.rig))

    def test_title_activity_chroma_and_empty_chat_rect(self):
        s = self.s
        self.assertEqual(set(ROSTER), set(ACCENTS))
        s.title.setText("今晚一起值班")
        self.assertEqual(s.scene.title, "今晚一起值班")
        full = self.render()
        s.chat.click()
        blank = self.render().copy(*CHAT_RECT)
        plain = QImage(blank.size(), blank.format())
        plain.fill(QColor("#fffdfd"))
        self.assertEqual(blank, plain)
        self.assertNotEqual(full.copy(*CHAT_RECT), blank)
        s.mode.setCurrentIndex(1)
        for i in range(170):
            s.scene.advance(.05, demo_frame(i*.05, True))
            if i == 88:
                self.assertNotIn("high_five", [name for _, name in s.scene.activity])
            if i == 101:
                self.assertIn("high_five", [name for _, name in s.scene.activity])
        self.assertIn("pat", [name for _, name in s.scene.activity])
        self.assertEqual(self.render().copy(*CHAT_RECT), plain)
        for key, hex_code in BACKGROUNDS.items():
            s.background.setCurrentIndex(s.background.findData(key))
            image = self.render()
            self.assertEqual(image.pixelColor(0, 0), QColor(hex_code))
            self.assertEqual(image.pixelColor(WIDTH-10, HEIGHT-10), QColor(hex_code))
            self.assertFalse(s.chat.isEnabled())

    def test_custom_theme_is_per_operator_and_resettable(self):
        s = self.s
        s.role.setCurrentText(UOFFICIAL)
        with patch("deskpet.mocap.studio.QColorDialog.getColor", return_value=QColor("#5c46aa")):
            s.swatch.click()
        self.assertEqual(s.scene.accent, "#5c46aa")
        s.role.setCurrentText("阿米娅")
        self.assertEqual(s.scene.accent, ACCENTS["阿米娅"])
        s.outfit.setCurrentIndex(1)
        self.assertEqual(s.scene.stage.actor.rig.outfit, s.outfit.currentData())
        s.role.setCurrentText(UOFFICIAL)
        self.assertEqual(s.scene.accent, "#5c46aa")
        s.reset.click()
        self.assertEqual(s.scene.accent, ACCENTS[UOFFICIAL])

    def test_named_camera_refresh_and_disconnection(self):
        s = self.s
        laptop = Camera("Integrated Camera", 0, 1400)
        usb = Camera("直播摄像头", 1, 1400)
        with patch.object(s.capture, "list_cameras") as scan, patch.object(s.capture, "start") as start:
            s.refresh_devices.click()
            scan.assert_called_once()
            self.assertFalse(s.camera.isEnabled() or s.refresh_devices.isEnabled())
            s.capture.cameras.emit([laptop, usb], "")
            self.assertIn("内置摄像头", s.device.currentText())
            self.assertIn(laptop.name, s.device.currentText())
            self.assertFalse(s.device_number.isVisible())
            s.device.setCurrentIndex(1)
            self.assertEqual(s.device.currentText(), usb.name)
            s.refresh_devices.click()
            moved = Camera(usb.name, 0, 1400)
            s.capture.cameras.emit([moved], "")
            self.assertEqual(s.device.currentData(), moved)
            start.assert_not_called()
            s.camera.click()
            start.assert_called_once_with(moved, True)
            self.assertFalse(s.device.isEnabled() or s.refresh_devices.isEnabled())
            s.camera.click()
            s.refresh_devices.click()
            s.capture.cameras.emit([laptop], "")
            self.assertFalse(s.camera.isEnabled())
            self.assertEqual(s.device.currentIndex(), -1)
            s.device.setCurrentIndex(0)
            self.assertTrue(s.camera.isEnabled())

    def test_duplicate_names_and_manual_fallback(self):
        s = self.s
        s.capture.cameras.emit([Camera("USB", 0, 700), Camera("USB", 1, 700)], "")
        self.assertEqual([s.device.itemText(i) for i in range(2)], ["USB（1）", "USB（2）"])
        s.device.setCurrentIndex(1)
        s.capture.cameras.emit([Camera("USB", 0, 700)], "")
        self.assertFalse(s.camera.isEnabled())
        s.device.setCurrentText("手动指定编号")
        self.assertTrue(s.device_number.isVisible())
        s.device_number.setValue(4)
        s.capture.cameras.emit([], "未发现摄像头")
        self.assertTrue(s.camera.isEnabled())
        with patch.object(s.capture, "start") as start:
            s.camera.click()
            start.assert_called_once_with(4, True)
            self.assertFalse(s.device_number.isEnabled())

    def test_compensation_notice_is_local_and_toggle_survives_mode_switch(self):
        s = self.s
        self.assertTrue(s.compensate.isChecked())
        with patch.object(s.capture, "start"):
            s.camera.click()
            for i in range(11):
                s.capture.frame.emit(MotionFrame(i*.2))
            view = ArmView(1., .45, .45, (.18, -.06))
            s.capture.frame.emit(MotionFrame(2.1, right=HandPose(.41, -.09), right_view=view))
            s.tick()
            s.capture.frame.emit(MotionFrame(2.2, right_view=view))
            s.tick()
            self.assertIn("出画", s.status.text())
            self.assertFalse(s.obs.scene.activity)
            s.compensate.click()
            s.capture.frame.emit(MotionFrame(2.3, right_view=view))
            s.tick()
            self.assertNotIn("出画", s.status.text())
            s.mode.setCurrentIndex(1)
            self.assertFalse(s.scene.stage.edge_compensation)
            s.compensate.click()
            self.assertTrue(s.scene.stage.edge_compensation)

    def test_preview_only_outline_during_calibration_and_after_camera_stop(self):
        s = self.s
        points = [None]*25
        points[2], points[5] = (.45, .23), (.55, .23)
        points[11:17] = [(.3, .58), (.7, .58), (.25, .83), (.78, .77), (.14, .47), (.82, .41)]
        shape = BodyOutline(16./9., tuple(points), (tuple((.82-i*.004, .41-i*.005) for i in range(21)),))
        self.assertFalse(s.outline.isVisible())
        self.assertTrue(s.show_outline.isChecked())
        with patch.object(s.capture, "start"):
            s.camera.click()
            s.obs_button.click()
            s.float_button.click()
            blank = s.outline.grab().toImage()
            obs = s.obs.grab().toImage()
            floating = s.floating.grab().toImage()
            s.capture.frame.emit(MotionFrame(0., outline=shape))
            self.assertIsNone(s.latest)
            self.assertIsNone(s.calibration.samples[-1].outline)
            self.assertIs(s.outline.parent(), s.preview)
            self.assertTrue(s.outline.isVisible())
            self.assertIs(s.outline.landmarks, shape)
            self.assertNotEqual(s.outline.grab().toImage(), blank)
            for _ in range(2):
                sensor = s.outline.sensor_rect()
                self.assertAlmostEqual(sensor.width()/sensor.height(), shape.aspect)
                s.outline.click()
                self.assertEqual(s.outline.size() == s.preview.size(), s.outline.isChecked())
            s.show_outline.click()
            self.assertFalse(s.outline.isVisible())
            self.assertIsNone(s.outline.landmarks)
            s.show_outline.click()
            for i in range(1, 12):
                s.capture.frame.emit(MotionFrame(i*.2, outline=shape))
            self.assertIsNone(s.latest.outline)
            self.assertEqual(s.obs.grab().toImage(), obs)
            self.assertEqual(s.floating.grab().toImage(), floating)
            s.last_seen -= 1.
            s.tick()
            self.assertIsNone(s.outline.landmarks)
            s.capture.frame.emit(MotionFrame(2.3, outline=shape))
            s.outline.click()
            s.camera.click()
            self.assertFalse(s.outline.isChecked() or s.outline.isVisible())
            self.assertIsNone(s.outline.landmarks)

    def test_outline_suggests_direction_and_flags_clipped_fingertips(self):
        points = [None]*25
        for a, b, phrase in ((.03, .41, "向画面右侧"), (.58, .94, "向画面左侧"), (.25, .75, "请抬手")):
            points[11:13] = [(a, .5), (b, .5)]
            self.assertIn(phrase, _guide(BodyOutline(4/3, tuple(points), ()))[0])
        hand = [(.5, .5)]*21
        for tip in (None, (.94, .51), (.02, .55), (.36, .01)):
            hand[8] = tip
            self.assertIn("往里收", _guide(BodyOutline(4/3, tuple(points), (tuple(hand),)))[0])

    def test_real_palm_feedback_from_either_side_and_direct_contact(self):
        s = self.s
        s.mode.setCurrentIndex(1)
        with patch.object(s.capture, "start"):
            s.camera.click()
            for i in range(10):
                s.capture.frame.emit(MotionFrame(i*.2))
            states = set()
            for i in range(25):
                s.capture.frame.emit(MotionFrame(2.+i/30., left=HandPose(0., -.1, "down")))
                s.last_tick -= 1./30.
                s.tick()
                states.add(s.status.text())
            for word in ("已识别平掌", "正在靠近", "摸到阿米娅"):
                self.assertTrue(any(word in state for state in states), states)

    def test_unavailable_helper_and_camera_lifecycle(self):
        s = self.s
        with patch.object(s.capture, "availability", return_value="未安装动捕组件"):
            s.camera.click()
            self.assertFalse(s.camera.isChecked())
            self.assertIn("未安装", s.status.text())
        with patch.object(s.capture, "start") as start, patch.object(s.capture, "stop") as stop:
            s.camera.click()
            start.assert_called_once_with(0, True)
            for i in range(13):
                s.capture.frame.emit(MotionFrame(i*.2))
            s.tick()
            self.assertEqual(s.scene.source, "camera")
            s.capture.frame.emit(MotionFrame(2.6, tracked=False))
            s.tick()
            self.assertEqual(s.scene.source, "idle")
            s.recenter.click()
            self.assertIsNone(s.latest)
            s.demo.click()
            self.assertFalse(s.camera.isChecked())
            stop.assert_called_once()
            s.camera.click()
            self.assertFalse(s.demo.isChecked())
            s.close()
            self.assertEqual(stop.call_count, 2)
