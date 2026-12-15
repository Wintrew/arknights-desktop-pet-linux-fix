"""Resting uses the same entry points as the desktop and visiting pets."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from pet import Amiya, ROSTER, visible_region
from deskpet.animation.rig import CHEST, HAND, LEG


class RestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建休息动作测试共用的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        """准备隔离配置下的桌宠、屏幕和鼠标状态。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = QSettings(str(Path(tmp.name)/"settings.ini"), QSettings.IniFormat)
        with patch("pet.QSettings", return_value=settings):
            self.pet = Amiya(size=100)
        self.pet.timer.stop()
        self.addCleanup(lambda: self.pet.rig.close())
        self.addCleanup(self.pet.close)
        self.addCleanup(self.pet.timer.stop)

    def select_rest(self):
        """通过测试右键菜单选择坐下休息。"""
        class RestMenu(QMenu):
            def exec(self, pos):
                """在模拟菜单中返回坐下休息动作。"""
                return next(a for a in self.actions() if a.text() == "坐下休息" and a.isEnabled())

        with patch("pet.QMenu", RestMenu):
            self.pet.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(10, 10), QPoint(10, 10)))
        self.assertEqual(self.pet.mode, "rest")

    def step(self, frames=20):
        """手动推进指定数量的坐姿或恢复动画帧。"""
        for _ in range(frames):
            self.pet.last_time -= .02
            self.pet.tick()

    def mouse(self, kind, local):
        """生成指定类型和窗体局部位置的鼠标事件。"""
        button = Qt.NoButton if kind == QMouseEvent.MouseMove else Qt.LeftButton
        held = Qt.NoButton if kind == QMouseEvent.MouseButtonRelease else Qt.LeftButton
        ev = QMouseEvent(kind, local, QPointF(self.pet.pos())+local, button, held, Qt.NoModifier)
        self.app.sendEvent(self.pet, ev)

    def test_rising_keeps_viewport_height_when_returning_to_walk(self):
        pet = self.pet
        pet.show()
        pet.start_rest()
        self.step()
        pet.start_rise()
        seated_y = pet.y()
        self.step()
        self.assertEqual(pet.mode, "walk")
        self.assertEqual(pet.y(), seated_y)

    def test_unreadable_bench_does_not_block_walking_after_hover(self):
        pet = self.pet
        pet.show()
        pet.next_rest = 0.
        away = QPoint(-500, -500)
        with patch("pet.QCursor.pos", return_value=away) as cursor:
            with (patch("pet.bench_image", side_effect=RuntimeError("板凳不可读")) as load,
                  patch("pet.log_render_error") as report):
                self.step(2)
                chest = pet.origin + pet.basis().map(pet.rig.grip_point(CHEST, 0))
                cursor.return_value = pet.mapToGlobal(chest.toPoint())
                self.step(3)
                self.assertEqual(pet.mode, "hover")
                cursor.return_value = away
                before = pet.root.x()
                self.step()
                self.assertEqual(pet.mode, "walk")
                self.assertNotEqual(pet.root.x(), before)
                self.assertIsNone(pet.bench)
                load.assert_called_once()
                report.assert_called_once()
                self.assertEqual(report.call_args.args[1], "bench")
            pet.next_rest = 0.
            self.step()
            self.assertEqual(pet.mode, "rest")
            pet.rest_until = 0.
            self.step()
            self.assertEqual(pet.mode, "walk")
            self.assertIsNone(pet.bench)

    def test_automatic_rise_clears_unfinished_seat_click(self):
        pet = self.pet
        pet.show()
        pet.start_rest(automatic=True)
        self.step()
        chest = pet.origin + pet.basis().map(pet.rig.grip_point(CHEST, 0))
        self.mouse(QMouseEvent.MouseButtonPress, chest)
        self.assertTrue(pet.captures_pointer())
        pet.rest_until = 0.
        self.step()
        self.assertEqual(pet.mode, "walk")
        self.assertFalse(pet.captures_pointer())

    def test_sit_cannot_be_dragged_and_click_resumes_walk(self):
        """验证坐下时拖不动角色，单击会让它起身恢复走路。"""
        p = self.pet
        p.show()
        self.select_rest()
        self.step()
        self.assertEqual(p.rest_progress, 1.)
        self.assertFalse(any(b.isVisible() for b in p.buttons))
        bench = p.background_layer
        self.assertTrue(bench.windowFlags() & Qt.WindowTransparentForInput)
        furniture = visible_region(bench.source, bench.size()).translated(bench.pos()-p.pos()) - p.body_region
        self.assertFalse(furniture.isEmpty())
        empty_seat = furniture.begin().center()
        self.assertFalse(p.input_contains(empty_seat))
        self.mouse(QMouseEvent.MouseButtonPress, QPointF(empty_seat))
        self.mouse(QMouseEvent.MouseButtonRelease, QPointF(empty_seat))
        self.assertEqual(p.mode, "rest")
        for kind, side in ((HAND, 0), (CHEST, 0), (LEG, 1)):
            at = p.origin+p.basis().map(p.rig.grip_point(kind, side))
            self.mouse(QMouseEvent.MouseButtonPress, at)
            self.mouse(QMouseEvent.MouseMove, at+QPointF(45, -22))
            self.mouse(QMouseEvent.MouseButtonRelease, at)
            self.assertEqual(p.mode, "rest")
            self.assertIsNot(QWidget.mouseGrabber(), p)
        at = p.origin+p.basis().map(p.rig.grip_point(CHEST, 0))
        self.assertTrue(p.input_contains(at.toPoint()))
        self.mouse(QMouseEvent.MouseButtonPress, at)
        self.mouse(QMouseEvent.MouseButtonRelease, at)
        self.assertEqual(p.mode, "rise")
        with patch("pet.QCursor.pos", return_value=p.mapToGlobal(at.toPoint())):
            self.step()
            self.assertEqual(p.mode, "walk")
            old_x = p.root.x()
            self.step(3)
            self.assertNotEqual(old_x, p.root.x())
        self.assertEqual(p.rest_progress, 0.)

    def test_role_picker_works_during_rise_and_can_restore_a_hidden_picker(self):
        pet = self.pet
        pet.show()
        self.select_rest()
        self.step()
        pet.start_rise()
        dialog = pet.show_settings()
        self.addCleanup(dialog.close)
        self.addCleanup(lambda: pet.role_picker and pet.role_picker.close())
        self.assertTrue(dialog.role.isEnabled())
        dialog.role.click()
        picker = pet.role_picker
        self.assertIsNotNone(picker)
        picker.hide()
        dialog.role.click()
        self.assertIs(pet.role_picker, picker)
        self.assertTrue(picker.isVisible())
        picker.search.setText("新约能天使")
        picker.apply_button.click()
        self.assertEqual(pet.rig.name, "新约能天使")
        self.assertEqual(pet.mode, "walk")
        self.assertIsNone(pet.bench)
        self.assertTrue(pet.background_layer.isHidden())
        self.assertTrue(dialog.role.isEnabled())

    def test_seated_paint_stall_releases_the_pet_but_a_healthy_bench_can_stay(self):
        pet = self.pet
        pet.show()
        self.select_rest()
        self.step()
        pet.timer.start()
        self.app.processEvents()
        pet.check_bench_progress()
        self.assertEqual(pet.mode, "rest")
        stalled_layer = pet.background_layer
        stalled_layer.setUpdatesEnabled(False)
        with patch("pet.time.monotonic", return_value=pet.last_time+3.), patch("pet.log_render_error"):
            pet.check_bench_progress()
        self.assertIsNone(pet.bench)
        self.assertEqual(pet.mode, "walk")
        self.assertTrue(pet.can_switch_role)
        self.assertTrue(stalled_layer.isHidden())
        old_x = pet.root.x()
        self.step(4)
        self.assertNotEqual(old_x, pet.root.x())
        pet.start_rest()
        self.assertIsNot(pet.background_layer, stalled_layer)
        self.assertTrue(pet.background_layer.updatesEnabled())

    def test_rest_and_picker_reacquire_an_invalidated_screen(self):
        pet = self.pet
        pet.show()
        self.select_rest()
        self.step()
        screen = pet.display
        stale = object()
        with (patch("pet.Shiboken.isValid", side_effect=lambda obj: obj is not stale),
              patch("pet.QApplication.screenAt", return_value=screen)):
            pet.display = stale
            before = pet.frame.cacheKey()
            pet.tick()
            self.assertIs(pet.display, screen)
            self.assertNotEqual(pet.frame.cacheKey(), before)
            pet.display = stale
            pet.show_role_picker()
            self.assertIsNotNone(pet.role_picker)
            pet.role_picker.reject()
            self.assertIs(pet.display, screen)

    def test_roles_sizes_and_visitor(self):
        """验证不同干员、体型和访客身份都能正确入座。"""
        p = self.pet
        p.owner = "访客"
        p.facing = -1
        self.select_rest()
        self.step()
        for name in ROSTER:
            p.switch_role(name)
            if name in ("蕾缪安", "尤里卡"):
                self.assertIsNone(p.bench)
                self.assertEqual(p.mode, "walk")
                for size in (60, 80, 100):
                    p.set_character_size(size)
                    p.start_rest()
                    self.assertEqual(p.mode, "walk")
                    self.assertAlmostEqual(p.root.y()-p.ground_offset(), p.rest_area().bottom()-6, places=3)
                continue
            if p.mode == "walk":
                self.select_rest()
                self.step()
            for size in (60, 80, 100):
                p.set_character_size(size)
                self.step(2)
                floor = p.rest_area().bottom()-6
                self.assertAlmostEqual(p.bench_rect.bottom(), floor, places=3)
                hip = p.root + p.basis().map(p.rig.hip())
                self.assertAlmostEqual(hip.x(), p.rest_x, places=3)
                self.assertAlmostEqual(hip.y()+6*size/100,
                                       p.bench_rect.top()+.10*p.bench_rect.height(), places=3)
                self.assertEqual(p.mode, "rest")
        p.enter_screen(1)
        self.assertEqual(p.mode, "enter")
        self.assertEqual(p.rest_progress, 0.)

    def test_reversing_a_partial_sit_keeps_the_current_position(self):
        """验证坐下动画中途反向起身时，角色的位置保持连续。"""
        p = self.pet
        area = p.rest_area()
        p.facing = 1
        p.root.setX(area.left()+62)
        p.start_rest()
        p.advance_rest(.10, area)
        x = p.root.x()
        self.assertGreater(p.rest_x-x, 20.)

        p.start_rise()
        p.advance_rest(0., area)
        self.assertAlmostEqual(p.root.x(), x, delta=1.)

    def test_talulah_raises_and_lowers_her_hand_on_the_authored_side(self):
        """验证塔露拉举手和放手期间始终使用素材所设定的同一侧手。"""
        pet = self.pet
        pet.switch_role("塔露拉（友方）")
        rig = pet.rig
        rig.walk(False)
        rig.step(.45, 0, 0., 0.)
        for facing in (-1, 1):
            pet.facing = facing
            def palm_offset():
                """获取当前手掌相对角色根节点的姿态偏移。"""
                return pet.basis().map(rig.palm(0))-pet.basis().map(rig.grip_point(CHEST, 0))
            relaxed = palm_offset()
            self.assertGreater(relaxed.x()*facing, 0.)
            for greeting in (True, False):
                for frame in range(41):
                    mix = 1.-abs(frame-20)/20.
                    rig.step(1/60, 0, 0. if greeting else mix, 0., hands=mix if greeting else 0.)
                    hand = palm_offset()
                    self.assertGreater(hand.x()*relaxed.x(), 0.)
                    if frame == 20:
                        self.assertLess(hand.y(), relaxed.y()-35.)

    def test_single_armed_talulah_has_one_hand_and_two_independent_boots_to_grab(self):
        """验证塔露拉只能抓取实际拥有的一只手，而两只脚可以分别抓取。"""
        p = self.pet
        p.switch_role("塔露拉（友方）")
        for facing in (-1, 1):
            p.facing = facing
            targets = list(p.grip_targets())
            self.assertCountEqual([(kind, side) for kind, side, _, _ in targets],
                                  [(HAND, 0), (LEG, 0), (LEG, 1), (CHEST, 0)])
            for kind, side, center, _ in targets:
                self.assertEqual(p.pick_grip(center), (kind, side))
