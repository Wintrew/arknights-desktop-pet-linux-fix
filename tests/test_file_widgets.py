import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QDrag, QDropEvent, QFontMetrics, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.network.file_widgets import DevicePicker, DiscardCorner, FILE_SHELF_MIME, FileShelf, font_px, portrait
from deskpet.animation.roster import ROSTER


class FileWidgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建测试文件浮条和设备选择器所需的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def window(self, obj):
        """显示待测窗体并登记清理，返回该窗体供断言使用。"""
        self.addCleanup(obj.close)
        return obj

    def test_list_refresh_by_identity_and_existing_portraits(self):
        """验证设备列表按身份刷新，并使用当前角色已有的头像。"""
        for role in ROSTER:
            self.assertEqual(portrait(role).width(), 144, role)
        devices = [("111111", "小北", "万顷", "192.168.1.11"),
                   ("222222", "小北", "阿米娅", "192.168.1.11")]
        picker = self.window(DevicePicker(devices))
        chosen = []
        picker.chosen.connect(chosen.append)
        picker.show()
        self.app.processEvents()
        self.assertNotEqual(picker.devices.item(0).data(Qt.UserRole)[3], picker.devices.item(1).data(Qt.UserRole)[3])
        picker.devices.setCurrentRow(1)
        picker.set_devices([devices[1], ("333333", "麦子", "复奏", "192.168.1.21")])
        selected = picker.devices.currentItem()
        self.assertEqual(selected.data(Qt.UserRole)[0], "222222")
        rect = picker.devices.visualItemRect(selected)
        QTest.mouseClick(picker.devices.viewport(), Qt.LeftButton, pos=rect.center())
        self.assertEqual(chosen, ["222222"])
        picker.set_devices([])
        picker.show()
        self.assertTrue(picker.empty.isVisible())

    def test_batch_native_copy_cancel_and_discard_are_distinct(self):
        """验证成批拖放的导出、取消和丢弃会产生可区分的结果。"""
        shelf = self.window(FileShelf())
        with TemporaryDirectory() as d:
            files = [Path(d) / s for s in ("作品一.txt", "海报.png")]
            for path in files:
                path.write_text(path.name, encoding="utf-8")
            shelf.set_content(files, "发送给小北")
            results = []
            shelf.exported.connect(lambda: results.append("exported"))
            shelf.discarded.connect(lambda: results.append("discarded"))

            for action, corner in [(Qt.IgnoreAction, False), (Qt.CopyAction, False),
                                   (Qt.LinkAction, False), (Qt.CopyAction, True)]:
                def native_drag(drag, actions, default):
                    """代替系统拖放执行，检查拖入内容和允许操作后返回模拟结果。"""
                    self.assertEqual(actions, Qt.CopyAction | Qt.LinkAction)
                    self.assertEqual(default, Qt.CopyAction)
                    mime = drag.mimeData()
                    self.assertEqual([Path(url.toLocalFile()) for url in mime.urls()], files)
                    self.assertTrue(mime.hasFormat(FILE_SHELF_MIME))
                    if corner:
                        target = next(w for w in self.app.topLevelWidgets()
                                      if isinstance(w, DiscardCorner) and w.isVisible())
                        def drop_event(data):
                            """根据指定数据构造测试中的拖放事件。"""
                            return QDropEvent(QPointF(target.width()-8., 6.), Qt.CopyAction, data,
                                              Qt.LeftButton, Qt.NoModifier)
                        unrelated = QMimeData()
                        unrelated.setUrls(mime.urls())
                        self.assertFalse(target.owns(drop_event(unrelated)))
                        event = drop_event(mime)
                        target.dropEvent(event)
                        self.assertTrue(event.isAccepted())
                    return action

                with patch.object(QDrag, "exec", native_drag):
                    shelf.start_drag()
                self.assertTrue(all(path.read_text(encoding="utf-8") == path.name for path in files))
                self.assertFalse(shelf.dragging)
            self.assertEqual(results, ["exported", "exported", "discarded"])

    def test_single_line_filename_and_extra_count_survive_elision(self):
        """验证长文件名省略时仍保持单行并显示额外文件数量。"""
        shelf = self.window(FileShelf())
        shelf.set_content(["duet.py"], "文件暂存")
        self.assertEqual(shelf.summary, "duet.py")
        self.assertEqual(shelf.toolTip(), "")
        metrics = QFontMetrics(font_px(shelf.font(), 12))
        text_box = shelf.rect().adjusted(33, 0, -10, 0)
        self.assertEqual(text_box.width(), metrics.horizontalAdvance("duet.py"))
        shelf.show()
        self.assertFalse(shelf.mask().contains(QPoint(0, 0)))
        self.assertTrue(shelf.mask().contains(shelf.rect().center()))
        long_name = "分镜与音乐编排" * 15 + ".flac"
        shelf.set_content([long_name, "notes.txt"], "发送给 A", .01, True)
        self.assertTrue(shelf.summary.endswith(" +1件"))
        shortened = shelf.summary.removesuffix(" +1件")
        self.assertRegex(shortened, r"…|\.{3}")
        self.assertTrue(shortened.startswith(long_name[0]) and shortened.endswith(long_name[-1]))
        self.assertLess(len(shortened), len(long_name))
        self.assertLessEqual(metrics.horizontalAdvance(shelf.summary), 164)
        self.assertEqual(shelf.accessibleName(), long_name + " +1件")
        size = shelf.size()
        shelf.set_content([long_name, "notes.txt"], "发送给 A", .99, True)
        self.assertEqual(shelf.size(), size)

    def test_head_placement_and_transfer_cancel(self):
        """验证文件浮条在角色上方显示，并允许取消活动传输。"""
        pet = self.window(QWidget())
        pet.mode = "held"
        pet.display = self.app.primaryScreen()
        area = pet.display.availableGeometry()
        pet.move(area.right()-25, area.top()+100)
        pet.body_region = QRegion(QRect(0, 0, 50, 115))
        pet.badge_rect = QRect(0, -15, 45, 15)
        pet.media_hover_bridge = QRect()
        shelf = self.window(FileShelf())
        shelf.set_content([], "正在接收", .25, True, offered_names=("分镜.png", "B", "C", "D", "E"))
        shelf.place(pet)
        self.assertTrue(area.contains(shelf.geometry()))
        self.assertLess(shelf.geometry().bottom(), pet.y()-15)
        self.assertEqual(shelf.summary, "分镜.png +4件")
        self.assertFalse(shelf.paths)
        shelf.show()
        cancelled = []
        shelf.cancelled.connect(lambda: cancelled.append(True))
        QTest.mouseClick(shelf.cancel_button, Qt.LeftButton)
        self.assertEqual(cancelled, [True])

    def test_send_hint_is_above_shelf_and_a_state_change_cannot_reverse_a_click(self):
        """验证操作提示位于浮条上方，按下后状态变化不会误触另一个操作。"""
        shelf = self.window(FileShelf())
        shelf.move(200, 200)
        with patch.object(shelf.send_hint, "adjustSize", wraps=shelf.send_hint.adjustSize) as adjust_size:
            shelf.set_content(["demo.txt"], action_hint="点击发送")
            adjust_size.assert_not_called()
            shelf.show()
            shelf.setAttribute(Qt.WA_UnderMouse, True)
            shelf.update_hint()
            adjust_size.assert_called_once()
        self.assertTrue(shelf.send_hint.isVisible())
        self.assertLess(shelf.send_hint.geometry().bottom(), shelf.geometry().top())
        clicked = []
        shelf.clicked.connect(lambda: clicked.append(True))
        QTest.mousePress(shelf, Qt.LeftButton)
        shelf.set_content(["demo.txt"], action_hint="点击取消发送")
        QTest.mouseRelease(shelf, Qt.LeftButton)
        self.assertFalse(clicked)
        shelf.set_content(["demo.txt"])
        self.assertFalse(shelf.send_hint.isVisible())

    def test_shelf_follows_travel_without_wobbling_with_pose(self):
        """验证浮条随角色移动但不会因骨骼姿态变化而上下摆动。"""
        from pet import Amiya

        pet = self.window(Amiya("阿米娅", 100))
        self.addCleanup(pet.rig.close)
        pet.timer.stop()
        pet.carry_files(True)
        shelf = self.window(FileShelf())
        shelf.set_content(["duet.py"])
        shelf.place(pet)
        first = shelf.pos()
        for frame in range(24):
            pet.facing = 1 if frame < 12 else -1
            pet.rig.step(.04, 0, 0., 0.)
            pet.root.setY(pet.display.availableGeometry().bottom()-6+pet.ground_offset())
            pet.redraw()
            shelf.place(pet)
            self.assertEqual(shelf.pos(), first)
        pet.root.setX(pet.root.x()+36)
        pet.redraw()
        shelf.place(pet, shelf.height()+4)
        self.assertEqual(shelf.pos(), first+QPoint(36, -shelf.height()-4))
