"""Exercise the floating media controls on real pet windows without sending system keys."""
from contextlib import contextmanager
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.animation.operator_effects import TALULAH
from deskpet.animation.rig import CHEST
from deskpet.animation.roster import ROSTER
from deskpet.desktop.screen_edges import UP
from pet import Amiya, SIZE_OPTIONS
from tests.courier_process_smoke import windows_window_probe


class MediaControlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建媒体按钮的桌面窗体测试所需的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        """隔离角色设置与指针位置，并在 Windows 后端准备原生命中检查。"""
        self.native_hit = windows_window_probe()[0] if self.app.platformName() == "windows" else None
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = QSettings(str(Path(tmp.name) / "settings.ini"), QSettings.IniFormat)
        settings.setValue("windowSeatingEnabled", False)
        settings_patch = patch("pet.QSettings", return_value=settings)
        settings_patch.start()
        self.addCleanup(settings_patch.stop)
        cursor_patch = patch("pet.QCursor.pos")
        self.cursor = cursor_patch.start()
        self.addCleanup(cursor_patch.stop)

    @contextmanager
    def open_pet(self, **options):
        """打开暂停自动计时的测试角色，退出时释放抓取和窗体资源。"""
        pet = Amiya(**options)
        pet.timer.stop()
        pet.show()
        self.app.processEvents()
        try:
            yield pet
        finally:
            pet.cancel_pointer_interaction()
            pet.close()
            pet.rig.close()
            pet.deleteLater()
            self.app.sendPostedEvents(pet, QEvent.DeferredDelete)

    def hover_at(self, pet, point, frames=1):
        """将模拟光标放到指定窗体局部位置，并手动推进若干动画帧。"""
        self.cursor.return_value = pet.mapToGlobal(point)
        for _ in range(frames):
            pet.last_time -= .03
            pet.tick()

    def chest(self, pet):
        """计算当前胸口抓点在测试窗体中的局部坐标。"""
        return (pet.origin + pet.basis().map(pet.rig.grip_point(CHEST, 0))).toPoint()

    def test_head_height_and_visitor_name_at_display_edges(self):
        """验证屏幕边缘的按钮留在角色头顶上方，访客标签位于按钮之上。"""
        for size, edge, owner in ((60, "left", "访客"), (80, "middle", ""), (100, "right", "访客")):
            with self.subTest(size=size, edge=edge), self.open_pet(size=size, owner=owner) as pet:
                area = pet.display.availableGeometry()
                pet.root.setX({"left": area.left()+12, "middle": area.center().x(),
                               "right": area.right()-12}[edge])
                pet.redraw()
                initial_top = pet.body_region.boundingRect().top()
                self.hover_at(pet, self.chest(pet), 34)
                self.assertTrue(all(b.isVisible() for b in pet.buttons))
                first = pet.buttons[0].geometry()
                self.assertLess(first.bottom(), initial_top)
                for button in pet.buttons:
                    self.assertTrue(area.contains(button.rect().translated(button.mapToGlobal(QPoint()))))
                if owner:
                    badge = pet.name_rect
                    self.assertTrue(area.contains(badge.translated(pet.pos())))
                    self.assertTrue(all(not badge.intersects(b.geometry()) for b in pet.buttons))
                    self.hover_at(pet, first.center(), 30)
                    self.assertEqual(pet.mode, "hover")
                    self.assertLess(pet.name_rect.bottom(), pet.buttons[0].y())

    def test_all_operators_keep_collar_grabbable_at_each_size(self):
        """验证所有角色在三档体型、两种朝向下举手和待机时都可抓住领口。"""
        for role in ROSTER:
            for size in SIZE_OPTIONS.values():
                for facing in (-1, 1):
                    with self.subTest(role=role, size=size, facing=facing), self.open_pet(role=role, size=size) as pet:
                        pet.facing = facing
                        if role == TALULAH:
                            pet.effects.ready_at = 0.
                        pet.redraw()
                        self.hover_at(pet, self.chest(pet))
                        self.assertEqual(pet.mode, "hover")
                        # Check the pop animation with raised hands, and the idle pose after it.
                        for elapsed, hands in ((.48, 1.), (1.2, 0.)):
                            pet.hover_time = elapsed
                            pet.rig.step(.04, pet.side, 0., 0., hands=hands)
                            pet.redraw()
                            self.assertTrue(all(b.isVisible() for b in pet.buttons))
                            row = pet.buttons[0].geometry().united(pet.buttons[-1].geometry())
                            self.assertLess(row.bottom(), pet.body_region.boundingRect().top())
                            if not pet.effects.target.isEmpty():
                                self.assertLess(row.bottom(), pet.effects.target.toAlignedRect().top())
                            self.assertTrue(pet.display.availableGeometry().contains(row.translated(pet.pos())))

                        collar = self.chest(pet)
                        self.assertTrue(pet.input_contains(collar))
                        self.assertIsNone(pet.childAt(collar))
                        if self.native_hit:
                            self.app.processEvents()
                            self.assertTrue(self.native_hit(pet, collar))
                        with patch("pet.send_media", return_value=None) as send:
                            QTest.mousePress(pet.windowHandle(), Qt.LeftButton, pos=collar)
                            self.assertEqual((pet.mode, pet.grip, pet.side), ("held", CHEST, 0))
                            QTest.mouseRelease(pet.windowHandle(), Qt.LeftButton, pos=collar)
                            send.assert_not_called()

    def test_hides_controls_when_there_is_no_room_above_head(self):
        """验证头顶空间不足时收起媒体按钮并释放悬停区域。"""
        with self.open_pet() as pet:
            self.hover_at(pet, self.chest(pet), 24)
            self.assertTrue(all(b.isVisible() for b in pet.buttons))
            area = pet.rect()
            area.setTop(pet.body_region.boundingRect().top()-20)
            self.assertTrue(pet.layout_media(area).isEmpty())
            self.assertTrue(pet.media_hover_bridge.isEmpty())
            self.assertTrue(all(b.isHidden() for b in pet.buttons))

    def test_ceiling_visitor_keeps_the_buttons_and_badge_below_the_head(self):
        with self.open_pet(owner="访客") as pet:
            pet.set_gravity_direction(UP)
            pet.enter_screen(0, screen=pet.display)
            pet.timer.stop()
            self.hover_at(pet, self.chest(pet), 34)
            self.assertTrue(all(button.isVisible() for button in pet.buttons))
            row = pet.buttons[0].geometry()
            self.assertGreater(row.top(), pet.body_region.boundingRect().bottom())
            self.assertGreater(pet.name_rect.top(), row.bottom())
            self.assertTrue(pet.display.availableGeometry().contains(pet.name_rect.translated(pet.pos())))

    def test_lost_button_release_does_not_hold_hover_after_pointer_leaves(self):
        with self.open_pet() as pet, patch("pet.left_button_pressed", return_value=True) as pressed:
            self.hover_at(pet, self.chest(pet), 30)
            button = pet.buttons[0]
            button.setDown(True)
            away = QPoint(-500, -500)
            self.hover_at(pet, away, 15)
            self.assertEqual(pet.mode, "hover")
            pressed.return_value = False
            self.hover_at(pet, away, 15)
            self.assertFalse(button.isDown())
            self.assertEqual(pet.mode, "walk")

    def test_missed_file_drag_leave_does_not_stop_walking(self):
        with self.open_pet() as pet:
            pet.file_drag_over = True
            self.hover_at(pet, self.chest(pet), 4)
            self.assertTrue(pet.file_drag_over)
            before = pet.root.x()
            self.hover_at(pet, QPoint(-500, -500), 20)
            self.assertFalse(pet.file_drag_over)
            self.assertNotEqual(pet.root.x(), before)

    def test_slow_approach_padded_clicks_and_leave(self):
        """验证慢速移向按钮仍可点击透明边缘，离开后恢复走路。"""
        with self.open_pet(size=60) as pet:
            entry_body = pet.body_region
            self.hover_at(pet, self.chest(pet), 30)
            buttons = pet.buttons
            self.assertEqual([b.accessibleName() for b in buttons], ["上一首", "播放 / 暂停", "下一首"])
            row = buttons[0].geometry().united(buttons[-1].geometry())
            # The gap keeps hover active while letting input reach the desktop.
            gap = QPoint(row.center().x(), row.bottom()+2)
            self.assertTrue(pet.media_hover_bridge.contains(gap))
            self.assertFalse(entry_body.contains(gap))
            self.assertFalse(pet.input_region.contains(gap))
            start = self.chest(pet)
            for step in range(1, 17):
                self.hover_at(pet, (QPointF(start) + (QPointF(gap)-start)*(step/16)).toPoint())
            self.hover_at(pet, gap, 20)
            self.assertEqual(pet.mode, "hover")
            self.assertTrue(all(b.isVisible() for b in buttons))
            if self.native_hit:
                self.app.processEvents()
                self.assertFalse(self.native_hit(pet, gap))

            with patch("pet.send_media", return_value=None) as send:
                start = gap
                for button in buttons:
                    # A corner inside the hit box but outside the painted round icon.
                    local = QPoint(button.width()//12, button.height()//12)
                    target = button.mapTo(pet, local)
                    for step in range(1, 17):
                        self.hover_at(pet, (QPointF(start) + (QPointF(target)-start)*(step/16)).toPoint())
                    self.assertTrue(pet.input_region.contains(target))
                    self.assertIs(pet.childAt(target), button)
                    if self.native_hit:
                        self.app.processEvents()
                        self.assertTrue(self.native_hit(pet, target))
                    QTest.mouseClick(pet.windowHandle(), Qt.LeftButton, pos=target)
                    start = target
                self.assertEqual(send.call_args_list, [call(i, pet) for i in range(3)])

            self.hover_at(pet, QPoint(-pet.width(), -pet.height()), 24)
            self.assertEqual(pet.mode, "walk")
            self.assertTrue(all(b.isHidden() for b in buttons))
