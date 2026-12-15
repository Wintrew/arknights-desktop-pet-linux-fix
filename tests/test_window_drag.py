import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from pet import Amiya
from deskpet.desktop.window_edges import WindowEdge


class DragToWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建拖向窗沿测试使用的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        """创建被拎起的测试角色、可坐的模拟窗口及高亮替身。"""
        directory = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.query = self.enterContext(patch("pet.visible_windows"))
        self.overlay = self.enterContext(patch("pet.WindowHighlight")).return_value
        self.pet = Amiya(size=80)
        self.pet.timer.stop()
        self.addCleanup(self.pet.rig.close)
        self.addCleanup(self.pet.close)
        self.pet.mode = "held"
        self.screen = self.pet.display
        area = self.screen.availableGeometry()
        self.x = area.center().x()
        self.y = area.center().y()
        self.host = WindowEdge(12, QRect(area.left()+40, self.y, area.width()-80, 130))
        self.query.return_value = [self.host]

    def hip_at(self, x, y):
        """移动角色根节点，使髋部落到指定桌面位置。"""
        self.pet.root = QPointF(x, y) - self.pet.basis().map(self.pet.rig.hip())

    def release(self, position):
        """在指定全局坐标模拟松开被拖动的角色。"""
        self.pet.last_cursor = position
        event = QMouseEvent(QMouseEvent.MouseButtonRelease, QPointF(), position,
                            Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        self.pet.mouseReleaseEvent(event)

    def latch_drag(self, *, right_first):
        pet = self.pet
        pet.mode = "walk"
        pet.show()
        point = QPointF(pet.body_region.boundingRect().center())
        pos = QPointF(pet.pos())+point

        def send(kind, button, buttons):
            self.app.sendEvent(pet, QMouseEvent(kind, point, pos, button, buttons, Qt.NoModifier))

        send(QMouseEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton)
        self.assertEqual(pet.mode, "held")
        send(QMouseEvent.MouseButtonPress, Qt.RightButton, Qt.LeftButton | Qt.RightButton)
        self.assertTrue(pet.hands_free_drag)
        first, second = (Qt.RightButton, Qt.LeftButton) if right_first else (Qt.LeftButton, Qt.RightButton)
        send(QMouseEvent.MouseButtonRelease, first, second)
        send(QMouseEvent.MouseButtonRelease, second, Qt.NoButton)
        menu = QContextMenuEvent(QContextMenuEvent.Mouse, point.toPoint(), pos.toPoint())
        with patch("pet.QMenu.exec") as show_menu:
            self.app.sendEvent(pet, menu)
            show_menu.assert_not_called()
        self.assertEqual(pet.mode, "held")
        self.assertIs(pet.mouseGrabber(), pet)
        self.addCleanup(pet.cancel_pointer_interaction)

    def test_hands_free_drag_follows_after_both_releases_and_drops_on_next_click(self):
        self.latch_drag(right_first=True)
        pet = self.pet
        self.query.return_value = []
        target = QPointF(self.x, self.y)
        with patch("pet.QCursor.pos", return_value=target.toPoint()):
            pet.tick()
        self.assertEqual(pet.last_cursor, target)
        for now in range(8):
            pet.update_pin_hold(target, self.screen.availableGeometry(), now)
        self.assertIsNone(pet.pin_hold.progress)
        self.assertEqual(pet.mode, "held")
        pet.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, QPointF(), target,
                                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.release(target)
        self.assertFalse(pet.hands_free_drag)
        self.assertEqual(pet.mode, "fall")
        self.assertIsNone(pet.mouseGrabber())

    def test_hands_free_double_click_drops_on_window_instead_of_entering_control(self):
        self.latch_drag(right_first=False)
        self.hip_at(self.x, self.y)
        target = QPointF(self.x, self.y)
        point = QPointF(self.pet.body_region.boundingRect().center())
        self.pet.mouseDoubleClickEvent(QMouseEvent(QMouseEvent.MouseButtonDblClick, point, target,
                                                   Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.release(target)
        self.assertFalse(self.pet.control.active)
        self.assertEqual(self.pet.mode, "perch")
        self.assertIsNone(self.pet.mouseGrabber())

    def test_hands_free_drag_ends_when_capture_is_lost(self):
        self.latch_drag(right_first=False)
        self.hip_at(self.x, self.y)
        self.pet.update_window_highlight()
        self.overlay.set_target.assert_called()
        self.pet.releaseMouse()
        self.pet.tick()
        self.assertFalse(self.pet.hands_free_drag)
        self.assertNotEqual(self.pet.mode, "held")
        self.overlay.clear.assert_called()

    def test_strict_height_limit_and_brightness_on_both_sides(self):
        """验证窗沿上下两侧严格使用屏幕高度的十分之一作为阈值，接近时亮度增加。"""
        limit = self.screen.geometry().height() * .10
        for sign in (1, -1):
            self.hip_at(self.x, self.y + sign*(limit-.5))
            self.pet.update_window_highlight()
            seat, screen, dim = self.overlay.set_target.call_args.args
            self.assertEqual((seat.window_id, screen), (12, self.screen))
            self.assertAlmostEqual(seat.edge_left, self.host.rect.left())
            self.assertAlmostEqual(seat.edge_right, self.host.rect.right())
            self.hip_at(self.x, self.y + sign*2)
            self.pet.update_window_highlight()
            bright = self.overlay.set_target.call_args.args[2]
            self.assertLess(dim, bright)
            self.hip_at(self.x, self.y + sign*limit)
            self.assertIsNone(self.pet.drag_window_offer())
            self.pet.update_window_highlight()
            self.overlay.clear.assert_called()

    def test_occluder_clips_glow_and_disappearing_host_cancels_drop(self):
        """验证高亮避开遮挡部分，宿主消失时松手会改为下落。"""
        rect = self.host.rect
        front = WindowEdge(9, QRect(rect.left(), self.y-110, rect.width()//2, 140), False)
        self.query.return_value = [front, self.host]
        self.hip_at(rect.right()-100, self.y+5)
        self.pet.update_window_highlight()
        seat, _, _ = self.overlay.set_target.call_args.args
        self.assertGreater(seat.edge_left, front.rect.right())
        self.assertEqual(seat.edge_right, rect.right())
        self.query.return_value = [front]
        self.release(QPointF(rect.right()-100, self.y))
        self.assertEqual(self.pet.mode, "fall")
        self.overlay.clear.assert_called()

    def test_cursor_on_edge_does_not_capture_distant_hips(self):
        """验证光标在窗沿但角色髋部太远时不会触发入座。"""
        self.hip_at(self.x, self.y + self.screen.geometry().height()*.11)
        self.release(QPointF(self.x, self.y))
        self.assertEqual(self.pet.mode, "fall")

    def test_negative_origin_screen_uses_its_full_logical_height(self):
        """验证负坐标屏幕使用完整逻辑高度计算窗沿吸附距离。"""
        other = Mock()
        other.geometry.return_value = QRect(-1600, -200, 1600, 1000)
        other.availableGeometry.return_value = QRect(-1600, -165, 1600, 925)
        self.query.return_value = [WindowEdge(7, QRect(-1250, 200, 700, 380))]
        with patch.object(QApplication, "screenAt", return_value=other):
            self.hip_at(-900, 299.)
            self.assertEqual(self.pet.drag_window_offer()[1], other)
            self.query.assert_called_with(wait=False, screen=other)
            self.hip_at(-900, 300.)
            self.assertIsNone(self.pet.drag_window_offer())

    def test_disabled_drag_falls_without_querying_for_windows(self):
        """验证关闭窗沿设置后不查询窗口，松手直接下落。"""
        self.hip_at(self.x, self.y)
        self.pet.set_window_seating_enabled(False)
        self.pet.update_window_highlight()
        self.release(QPointF(self.x, self.y))
        self.query.assert_not_called()
        self.overlay.set_target.assert_not_called()
        self.assertEqual(self.pet.mode, "fall")

    def test_release_uses_the_previewed_seat(self):
        """验证拖拽松手时落座到高亮预览的同一个窗沿。"""
        self.hip_at(self.x, self.y-30)
        self.pet.update_window_highlight()
        preview = self.overlay.set_target.call_args.args[0]
        self.release(QPointF(self.x, self.y+24))
        self.assertEqual(self.pet.mode, "perch")
        self.assertEqual(self.pet.window_seat, preview)
        self.overlay.clear.assert_called()
