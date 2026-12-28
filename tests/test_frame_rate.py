"""Frame pacing, persistence and visit lifecycle checks."""
import math
import os
from pathlib import Path
import tempfile
from threading import current_thread, main_thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QRect, QSettings
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtWidgets import QApplication

from deskpet.desktop.frame_rate import FRAME_RATES, FrameClock
from deskpet.desktop.quick_display import PetFrameDisplay, enable_gpu_display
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
        self.enterContext(patch("pet.log_render_error"))

    def pet(self):
        pet = Amiya("阿米娅", size=60)
        self.addCleanup(lambda: pet.rig.close())
        self.addCleanup(pet.close)
        self.addCleanup(pet.timer.stop)
        return pet

    def test_software_launch_skips_gpu_initialization_even_with_a_saved_adapter(self):
        app = Mock()
        app.platformName.return_value = "windows"
        with patch.dict(os.environ, QT_QUICK_BACKEND="software"), patch("deskpet.desktop.quick_display.QQuickWindow") as quick:
            enable_gpu_display(app, "saved-gpu")
        app.setProperty.assert_not_called()
        self.assertFalse(quick.mock_calls)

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

    def test_scheduled_steps_use_frame_time_when_windows_clock_is_coarse(self):
        """模拟 15.625 ms 的系统计时粒度，低于该间隔的实际帧也应正常移动。"""
        pet = self.pet()
        pet.timer.stop()
        with (patch("deskpet.desktop.frame_rate.perf_counter") as precise,
              patch("pet.time.monotonic") as coarse, patch.object(pet, "update_hover"),
              patch.object(pet, "redraw")):
            for fps in (60, 120):
                with self.subTest(fps=fps):
                    precise.return_value = coarse.return_value = pet.last_time = 0.
                    pet.set_frame_rate(fps)
                    pet.timer.start()
                    clock = pet.timer._clock
                    clock.start()
                    start = pet.root.x()
                    for frame in range(1, fps // 2 + 1):
                        precise.return_value = frame / fps
                        coarse.return_value = math.floor(64 * frame / fps) / 64
                        clock.timeout.emit()
                        self.assertAlmostEqual(pet.root.x() - start, pet.rig.walk_speed * frame / fps)
                    precise.return_value += 1.
                    clock.timeout.emit()
                    self.assertAlmostEqual(pet.root.x() - start, pet.rig.walk_speed * .54)
                    pet.timer.stop()

    def test_manual_tick_and_resuming_a_pet_do_not_reuse_a_previous_frame(self):
        pet = self.pet()
        pet.timer.stop()
        with (patch("deskpet.desktop.frame_rate.perf_counter", return_value=0.) as precise,
              patch("pet.time.monotonic", return_value=0.) as coarse,
              patch.object(pet, "update_hover"), patch.object(pet, "redraw")):
            pet.last_time = 0.
            pet.timer.start()
            clock = pet.timer._clock
            clock.start()
            start = pet.root.x()
            precise.return_value = .017
            clock.timeout.emit()
            coarse.return_value = .006
            precise.return_value = .023
            pet.tick()
            self.assertAlmostEqual(pet.root.x()-start, pet.rig.walk_speed*.023)
            pet.timer.stop()
            precise.return_value = 8.
            pet.timer.start()
            precise.return_value += .009
            clock.timeout.emit()
            self.assertAlmostEqual(pet.root.x()-start, pet.rig.walk_speed*.032)

    def test_distant_seated_input_keeps_dirty_pixels_until_pointer_returns(self):
        widget = Mock(mode="rest", rest_progress=1., bench=object(), menu_open=False)
        display = SimpleNamespace(widget=widget, draws_mesh=False, _input_dirty=QRect(),
                                  _input_deadline=0., _input_near=PetFrameDisplay._input_near)
        corner = QPoint(150, 150)
        far, near = QPoint(-500, -500), corner + QPoint(5, 5)
        first, second = QRect(1, 1, 6, 6), QRect(9, 9, 3, 3)
        with patch("deskpet.desktop.quick_display.perf_counter", return_value=1.) as clock:
            PetFrameDisplay.update_input(display, first, corner, far)
            PetFrameDisplay.update_input(display, second, corner, far)
            widget.update.assert_called_once_with(first)
            PetFrameDisplay.update_input(display, first, corner, near)
            widget.update.assert_called_with(first.united(second))
            self.assertTrue(display._input_dirty.isEmpty())
            clock.return_value += .06
            PetFrameDisplay.update_input(display, first, corner, far)
            self.assertEqual(widget.update.call_count, 3)
            widget.bench = None
            PetFrameDisplay.update_input(display, second, corner, far)
            self.assertEqual(widget.update.call_count, 4)
            self.assertEqual(display._input_deadline, 0.)

    def test_walk_reuses_input_only_for_small_steps_away_from_the_pointer(self):
        widget = Mock(mode="walk", menu_open=False)
        widget.pos.return_value = QPoint(300, 200)
        display = SimpleNamespace(widget=widget, draws_mesh=True, _input_dirty=QRect(),
                                  _input_deadline=1.05, _input_near=PetFrameDisplay._input_near)
        bounds = QRect(50, 100, 40, 70)
        corner, far = QPoint(304, 200), QPoint(-500, -500)
        with patch("deskpet.desktop.quick_display.perf_counter", return_value=1.) as clock:
            reuse = PetFrameDisplay.can_reuse_input
            self.assertTrue(reuse(display, bounds, corner, far))
            self.assertFalse(reuse(display, bounds, corner, corner + bounds.center()))
            self.assertFalse(reuse(display, bounds, QPoint(550, 200), far))
            clock.return_value += .06
            self.assertFalse(reuse(display, bounds, corner, far))

    def test_shared_layer_failures_count_until_success_without_blocking_other_frames(self):
        actor, other = self.pet(), self.pet()
        actor.start_rest()
        clock = actor.timer._clock
        with (patch("sys.excepthook") as report, patch("pet.QCursor.pos", return_value=QPoint(-500, -500)),
              patch.object(actor.bench, "redraw", side_effect=RuntimeError("layer failed"))):
            for _ in range(3):
                before = other.frame.cacheKey()
                clock._advance()
                self.assertNotEqual(before, other.frame.cacheKey())
                self.assertIsNone(clock.pending_layers)
            report.assert_called_once()
            self.assertEqual(actor.mode, "rise")
        clock._advance()
        self.assertEqual(actor.timer._failures, 0)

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

    def test_presented_mesh_counts_once_even_when_reusing_input_image(self):
        pet = self.pet()
        pet.timer.stop()
        with patch.object(pet, "gpu_display", Mock(supports_mesh=True, available=True)):
            pet.redraw()
            pet.record_rendered_frame()
            before = pet.rendered_frame_count
            key = pet.frame.cacheKey()
            pet.rig.step(.04, 0, 0, 0, redraw=False)
            pet.rig.draw_mesh()
            pet.redraw(reuse_input=True)
            self.assertTrue(pet.rig.mesh_only)
            self.assertEqual(pet.frame.cacheKey(), key)
            self.assertEqual(pet.rendered_frame_count, before)
            pet.record_rendered_frame()
            pet.record_rendered_frame()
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

    def test_worker_fault_retries_same_actor_on_main_thread(self):
        actor, visitor = self.pet(), self.pet()
        original_draw = actor.rig.draw
        threads = []

        def draw():
            threads.append(current_thread())
            if current_thread() is not main_thread():
                raise RuntimeError("worker failed")
            original_draw()

        with (patch("pet.QCursor.pos", return_value=QPoint(-500, -500)), patch("sys.excepthook") as report,
              patch.object(actor.rig, "draw", side_effect=draw)):
            first = actor.frame.cacheKey()
            actor.timer._clock._advance()
            self.assertEqual(first, actor.frame.cacheKey())
            other = visitor.frame.cacheKey()
            actor.timer._clock._advance()
            self.assertNotEqual(first, actor.frame.cacheKey())
            self.assertNotEqual(other, visitor.frame.cacheKey())
            self.assertIsNot(threads[0], main_thread())
            self.assertIs(threads[1], main_thread())
            report.assert_called_once()

    def test_solo_rebuild_preserves_seat_outfit_and_automatic_rise(self):
        actor = self.pet()
        actor.switch_role("阿米娅", "build_char_002_amiya_epoque#4")
        actor.start_rest(automatic=True)
        seat, deadline, original = actor.bench, actor.rest_until, actor.rig
        with patch("sys.excepthook"), patch.object(original, "draw", side_effect=RuntimeError("damaged rig")):
            for _ in range(3):
                actor.timer._clock._advance()
            self.assertIsNot(actor.rig, original)
            self.assertIsNone(original.handle)
            self.assertEqual(actor.rig.outfit, original.outfit)
            self.assertEqual((actor.bench, actor.rest_until), (seat, deadline))
            before = actor.frame.cacheKey()
            actor.timer._clock._advance()
            self.assertNotEqual(actor.frame.cacheKey(), before)
            self.assertTrue(actor.rig.sitting)
            actor.rest_until = 0.
            actor.timer._clock._advance()
            self.assertIn(actor.mode, ("rise", "walk"))

    def test_continuous_presentation_failure_keeps_sprite_moving_and_retries(self):
        actor = self.pet()
        with (patch("pet.QCursor.pos", return_value=QPoint(-500, -500)), patch("sys.excepthook"),
              patch.object(actor, "redraw", side_effect=RuntimeError("broken overlays")) as present):
            for _ in range(3):
                actor.tick()
            first = actor.frame.cacheKey()
            position = actor.root.x()
            actor.tick()
            self.assertNotEqual(first, actor.frame.cacheKey())
            self.assertNotEqual(position, actor.root.x())
            self.assertEqual(present.call_count, 3)
        with patch("pet.time.monotonic", return_value=actor.last_time+10.), patch.object(actor, "redraw") as present:
            actor.tick()
            present.assert_called_once()

    def test_bad_rig_and_unavailable_replacement_use_basic_drawing_without_reloading_each_frame(self):
        actor = self.pet()
        original = actor.rig
        with (patch("pet.QCursor.pos", return_value=QPoint(-500, -500)), patch("sys.excepthook"),
              patch.object(original, "draw", side_effect=RuntimeError("broken rig")),
              patch("pet.Rig", side_effect=OSError("missing model")) as rebuild):
            for _ in range(3):
                actor.tick()
            for _ in range(4):
                first = actor.frame.cacheKey()
                actor.tick()
                self.assertNotEqual(actor.frame.cacheKey(), first)
                self.assertFalse(actor.body_region.isEmpty())
            rebuild.assert_called_once()
            self.assertIs(actor.rig, original)
            self.assertIsNotNone(original.handle)

    def test_gpu_presentation_failure_falls_back_to_this_widget_only(self):
        actor = self.pet()
        actor.show()
        display = Mock(available=True, supports_mesh=False, widget=actor, opacity=.8, backend="D3D11", _corner=None)
        display.present.side_effect = RuntimeError("unavailable GPU")
        display.use_software.side_effect = lambda message: PetFrameDisplay.use_software(display, message)
        with (patch.object(actor, "gpu_display", display), patch("sys.excepthook"),
              patch("deskpet.desktop.quick_display.log_render_error") as log,
              patch("pet.QCursor.pos", return_value=QPoint(-500, -500))):
            actor.tick()
            self.assertTrue(display.available)
            actor.tick()
            self.assertFalse(display.available)
            display.window.hide.assert_called_once()
            log.assert_called_once()
            first = actor.frame.cacheKey()
            actor.tick()
            self.assertNotEqual(actor.frame.cacheKey(), first)
            self.assertEqual(display.present.call_count, 2)

    def test_unavailable_wheelchair_layers_do_not_leave_a_broken_pose(self):
        actor = self.pet()
        with patch("pet.wheelchair_layers", side_effect=RuntimeError("轮椅图层不可用")), patch("pet.QToolTip.showText"):
            self.assertFalse(actor.set_wheelchair(True))
        self.assertFalse(actor.rig.wheelchair)
        self.assertFalse(actor.rig.sitting)
        first = actor.frame.cacheKey()
        actor.tick()
        self.assertNotEqual(first, actor.frame.cacheKey())

    def test_swap_timeout_requires_continuous_visible_submissions(self):
        display = SimpleNamespace(window=Mock(), _awaiting_swap=None, _last_submission=0., backend="D3D11")
        with patch("deskpet.desktop.quick_display.perf_counter") as clock:
            for moment in (0., .25, .5, 15., 15.5, 16., 16.5):
                clock.return_value = moment
                self.assertFalse(PetFrameDisplay._swap_stalled(display))
            PetFrameDisplay._confirm_adapter(display)
            for moment in (17., 17.5, 18., 18.5, 19.):
                clock.return_value = moment
                self.assertEqual(PetFrameDisplay._swap_stalled(display), moment == 19.)
            display.window.isExposed.return_value = False
            self.assertFalse(PetFrameDisplay._swap_stalled(display))
            display.window.isExposed.return_value = True
            self.assertFalse(PetFrameDisplay._swap_stalled(display))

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
