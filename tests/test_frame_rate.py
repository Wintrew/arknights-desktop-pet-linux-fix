"""Frame pacing, persistence and visit lifecycle checks."""
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtWidgets import QApplication

from deskpet.desktop.frame_rate import FRAME_RATES, FrameClock
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class FrameRateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = QSettings(str(self.folder / "settings.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))

    def pet(self):
        pet = Amiya("阿米娅", size=60)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        self.addCleanup(pet.timer.stop)
        return pet

    def test_fractional_periods_do_not_drift_or_burst_after_a_stall(self):
        """模拟 Qt 按整数毫秒唤醒，验证长期误差与暂停后的间隔。"""
        with patch("deskpet.desktop.frame_rate.perf_counter") as clock:
            for fps in FRAME_RATES:
                with self.subTest(fps=fps):
                    clock.return_value = 0.
                    timer = FrameClock(fps)
                    timer.frame.connect(lambda: None)
                    timer.start()
                    for frame in range(1, fps * 4 + 1):
                        clock.return_value += timer.interval() / 1000
                        self.assertAlmostEqual(clock.return_value, frame / fps, delta=.001001)
                        timer.timeout.emit()
                    clock.return_value += 1.
                    timer.timeout.emit()
                    self.assertEqual(timer.interval(), math.ceil(1000 / fps))
                    timer.stop()

    def test_windows_over_budget_frame_leaves_time_for_input(self):
        with (patch("deskpet.desktop.frame_rate.sys.platform", "win32"),
              patch("deskpet.desktop.frame_rate.perf_counter") as clock):
            timer = FrameClock(60)
            self.addCleanup(timer.stop)
            timer.frame.connect(lambda: setattr(clock, "return_value", .045))
            clock.return_value = 0.
            timer.start()
            clock.return_value = .017
            timer.timeout.emit()
            self.assertEqual(timer.interval(), 2)

    def test_standalone_rate_survives_restart_and_invalid_settings(self):
        self.settings.setValue("frameRate", "bad")
        home = self.pet()
        self.assertEqual(home.frame_rate, 60)
        home.set_frame_rate(45)
        self.assertEqual(home.timer._clock.fps, 45)
        with self.assertRaises(ValueError):
            home.set_frame_rate(0)
        self.settings.sync()
        self.assertEqual(self.pet().frame_rate, 45)
        self.assertEqual(self.settings.value("frameRate", type=int), 45)

    def test_render_count_only_advances_when_a_new_frame_is_painted(self):
        pet = self.pet()
        pet.timer.stop()
        pet.show()
        self.app.processEvents()
        before = pet.rendered_frame_count
        self.assertGreater(before, 0)
        pet.redraw()
        pet.redraw()
        self.assertEqual(pet.rendered_frame_count, before)
        self.app.processEvents()
        self.assertEqual(pet.rendered_frame_count, before+1)
        pet.update()
        self.app.processEvents()
        self.assertEqual(pet.rendered_frame_count, before+1)

    def test_settings_samples_rendered_frames_and_resets_on_limit_change(self):
        pet = self.pet()
        pet.timer.stop()
        pet.show()
        with patch("deskpet.desktop.settings.perf_counter", return_value=10.) as clock:
            dialog = pet.show_settings()
            self.addCleanup(dialog.close)
            self.assertIn("采样中", dialog.actual_fps.text())
            pet.rendered_frame_count += 55
            clock.return_value = 11.
            dialog.refresh()
            self.assertEqual(dialog.actual_fps.text(), "本机实时 55 FPS")
            dialog.fps.setCurrentText("30 FPS")
            self.assertIn("采样中", dialog.actual_fps.text())
            pet.rendered_frame_count += 28
            clock.return_value = 12.
            dialog.refresh()
            self.assertEqual(dialog.actual_fps.text(), "本机实时 28 FPS")
            pet.hide()
            dialog.refresh()
            self.assertEqual(dialog.actual_fps.text(), "本机角色暂未显示")

    def test_rate_follows_home_local_network_and_departing_pets(self):
        home = Amiya("阿米娅", size=60)
        desk = RoamingDesktop(home, identity_directory=self.folder)
        self.addCleanup(desk.close)
        home.show()
        home.timer.stop()
        desk.set_frame_rate(30)
        self.assertFalse(home.timer.isActive())
        desk.set_local_visits(True)
        with patch("deskpet.network.roaming_ui.random.choice", side_effect=lambda values: values[0]):
            desk.local_visit_tick()
        local, = desk.local_guests
        self.assertEqual(local.frame_rate, 30)

        link = desk.net.watch(QTcpSocket())
        link.live = True
        link.offer = dict(role="阿米娅", size=60, direction=1)
        desk.net.incoming.add(link)
        desk.arrive(link, dict(link.offer, name="访客"))
        remote = desk.guests[link]
        self.assertEqual(remote.frame_rate, 30)
        self.assertEqual(remote.size_percent, 60)
        home.show_settings().change_size(80)
        self.assertEqual((home.size_percent, local.size_percent, remote.size_percent), (80, 80, 80))
        home.set_frame_rate(90)
        self.assertEqual((desk.frame_rate, local.frame_rate, remote.frame_rate), (90, 90, 90))
        desk.leaving.add(desk.guests.pop(link))
        remote.start_exit(1)
        home.show_settings().change_size(100)
        self.assertEqual((home.size_percent, local.size_percent, remote.size_percent), (100, 100, 100))
        local.set_frame_rate(120)
        self.assertEqual(remote.timer._clock.fps, 120)
        self.assertFalse(home.timer.isActive())
        home.enter_screen(0)
        self.assertIs(home.timer._clock, remote.timer._clock)
        home.timer.stop()
        home.start_portal_entry(1)
        self.assertIs(home.timer._clock, remote.timer._clock)
        self.assertTrue(home.timer.isActive())

    def test_clock_batches_pets_with_independent_stop_restart_and_rate_changes(self):
        """同一档只唤醒一次，切档和暂停不影响其余角色，也不重复订阅。"""
        first, second = self.pet(), self.pet()
        clock = first.timer._clock
        self.assertIs(clock, second.timer._clock)
        frames = []
        first.timer.timeout.connect(lambda: frames.append(1))
        second.timer.timeout.connect(lambda: frames.append(2))
        first.timer.start()
        clock.frame.emit()
        self.assertEqual(frames, [1, 2])
        first.timer.stop()
        clock.frame.emit()
        self.assertEqual(frames, [1, 2, 2])
        second.set_frame_rate(45)
        clock.frame.emit()
        second.timer._clock.frame.emit()
        self.assertEqual(frames, [1, 2, 2, 2])
        first.timer.start()
        clock.frame.emit()
        self.assertEqual(frames[-1], 1)

    def test_failed_draw_or_present_does_not_freeze_other_pets(self):
        broken, healthy = self.pet(), self.pet()
        clock = healthy.timer._clock
        with patch("pet.QCursor.pos", return_value=QPoint(-500, -500)), patch("sys.excepthook") as report:
            for mode in ("walk", "rest"):
                if mode == "rest":
                    healthy.start_rest(automatic=True)
                with self.subTest(mode=mode), patch.object(broken, "redraw") as present:
                    before = healthy.frame.cacheKey()
                    with patch.object(broken.rig, "draw", side_effect=RuntimeError("绘制失败")):
                        clock._advance()
                    present.assert_not_called()
                    self.assertNotEqual(healthy.frame.cacheKey(), before)
                    before = healthy.frame.cacheKey()
                    present.side_effect = RuntimeError("显示失败")
                    clock._advance()
                    self.assertNotEqual(healthy.frame.cacheKey(), before)
                    self.assertEqual(healthy.mode, mode)
            self.assertEqual(report.call_count, 4)
            before = broken.frame.cacheKey()
            clock._advance()
            self.assertNotEqual(broken.frame.cacheKey(), before)

    def test_walking_speed_tracks_elapsed_time(self):
        pet = self.pet()
        pet.timer.stop()
        with (patch("pet.time.monotonic") as clock, patch.object(pet, "update_hover"),
              patch.object(pet, "redraw")):
            for fps in (30, 120):
                pet.set_frame_rate(fps)
                initial = pet.root.x()
                pet.last_time = 0.
                for frame in range(1, fps // 2 + 1):
                    clock.return_value = frame / fps
                    pet.tick()
                self.assertAlmostEqual(pet.root.x() - initial, pet.rig.walk_speed / 2)
