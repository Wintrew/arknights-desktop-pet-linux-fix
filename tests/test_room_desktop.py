"""Desktop editing with real Qt windows, mouse events and isolated user data."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QImage, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog

from deskpet.rooms import scene, store
from deskpet.rooms.desktop import DesktopEditor
from pet import Amiya


THEME = "furni_set_s1_01"


def frame(layout, width, **projection):
    """A small selectable seat, with the wall furniture hidden behind it."""
    height = round(width*.37)
    image = QImage(width, height, QImage.Format_RGBA8888)
    image.fill(Qt.white)
    ids = bytearray(width*height*2)
    for y in range(height//2, height//2+height//6):
        line = y*width + width//2 - width//12
        # The upper half of this seat is narrower than its base.
        length = width//8 if y < height//2+height//12 else width//6
        ids[line*2:(line+length)*2] = b"\x01\x00"*length
    return scene.Frame(image, bytearray([255])*(width*height), ids, width*.34, projection.get("foreground", -1))


class DesktopRoomTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prefs = QSettings(str(folder/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=prefs))
        self.enterContext(patch.object(store, "data_directory", return_value=folder))
        self.layout = dict(theme=THEME, items=[
            dict(pack=THEME, id="seat", x=12, y=2, dir=0),
            dict(pack=THEME, id="lamp", x=8, y=6, dir=0)])
        self.enterContext(patch.object(scene, "default_layout", return_value=self.layout))
        self.enterContext(patch.object(scene, "render", side_effect=frame))
        self.enterContext(patch.object(scene, "furniture", return_value={
            "seat": dict(name="沙发", location="FLOOR", type="SEAT", width=4, depth=2, height=2, rotate=True),
            "lamp": dict(name="壁灯", location="WALL", type="LIGHT", width=1, depth=1, height=1, rotate=False)}))
        store.select(self.layout)
        self.pet = Amiya("阿米娅", size=60)
        self.addCleanup(self.pet.close)
        self.pet.timer.stop()
        self.pet.show()
        self.app.processEvents()
        self.control = self.pet.control
        self.addCleanup(self.control.stop)
        self.assertTrue(self.control.start())
        self.app.processEvents()

    def enter(self):
        QTest.keyClick(self.control.hint, Qt.Key_E)
        self.app.processEvents()
        editor = self.control.editor
        self.assertTrue(editor.isVisible())
        self.assertFalse(self.control.hint.isVisible())
        self.assertFalse(self.control.edit_button.isVisible())
        self.assertIs(self.control.guide.room, editor.view)
        return editor

    def test_switch_to_hidden_furniture_clears_the_visible_yellow_outline(self):
        ed = self.enter()
        center = ed.target.center().toPoint()
        notch = center + QPoint(round(ed.target.width()/24), round(ed.target.height()/24))
        sample = QRect(notch-QPoint(6, 6), notch+QPoint(6, 6))

        def highlighted():
            pixels = ed.grab(sample).toImage()
            return any(c.alpha() > 40 and c.red() > 105 and c.green() > 85
                       and c.blue()+20 < min(c.red(), c.green())
                       for y in range(pixels.height()) for x in range(pixels.width())
                       for c in (pixels.pixelColor(x, y),))

        QTest.mouseClick(ed, Qt.LeftButton, pos=center+QPoint(0, 3))
        self.assertEqual(ed.index, 0)
        self.assertTrue(highlighted())
        ed.bar.placed.setCurrentIndex(1)
        self.assertEqual(ed.index, 1)
        self.assertFalse(highlighted())

    def test_button_drag_cancel_and_focus_restore(self):
        c = self.control
        QTest.keyPress(c.hint, Qt.Key_W)
        c.advance(.04)
        before, fraction = c.room, c.depth/c.span
        saved_x = before.camera.u
        QTest.mouseClick(c.edit_button, Qt.LeftButton)
        self.app.processEvents()
        ed = c.editor
        self.assertFalse(c.keys)
        start = ed.target.center().toPoint()+QPoint(0, 3)
        QTest.mousePress(ed, Qt.LeftButton, pos=start)
        for dx in (20, 40, 70):
            QTest.mouseMove(ed, start+QPoint(dx, 0))
            c.advance(.04)
        QTest.mouseRelease(ed, Qt.LeftButton, pos=start+QPoint(70, 0))
        self.assertEqual(ed.index, 0)
        self.assertEqual(len(ed.history), 1)
        self.assertNotEqual(ed.view.layout, before.layout)
        self.assertEqual(store.selected(), self.layout)
        QTest.keyClick(ed, Qt.Key_Escape)
        self.app.processEvents()
        self.assertIsNone(c.editor)
        self.assertIs(c.room, before)
        self.assertEqual(c.room.layout, self.layout)
        self.assertAlmostEqual(c.depth/c.span, fraction)
        self.assertAlmostEqual(c.room.camera.u, saved_x)
        self.assertTrue(c.edit_button.isVisible())
        self.assertIs(self.app.focusWidget(), c.hint)
        QTest.keyClick(c.hint, Qt.Key_Escape)
        self.assertFalse(c.active)
        self.assertIsNone(c.edit_button)

    def test_direct_arrange_keeps_the_draft_until_finished(self):
        """直接布置先按草稿显示，取消不落盘，完成才写入选中的宿舍。"""
        from deskpet.rooms import store
        draft = self.layout
        self.control.stop()
        store.select(None)
        self.assertTrue(self.control.start(layout=draft))
        self.assertIsNone(store.selected())
        self.control.edit_room()
        self.app.processEvents()
        QTest.keyClick(self.control.editor, Qt.Key_Escape)
        self.app.processEvents()
        self.assertIsNone(store.selected())
        self.assertTrue(self.control.start(layout=draft))
        self.control.edit_room()
        self.app.processEvents()
        self.control.editor.action("done")
        self.app.processEvents()
        self.assertEqual(store.selected(), draft)

    def test_xwayland_editor_is_an_unmanaged_focused_overlay(self):
        """布置层与桌宠同为非托管窗口，压在桌宠上方并保留键盘焦点。"""
        with patch("deskpet.rooms.desktop.x11_bypasses_window_manager", return_value=True):
            editor = DesktopEditor(self.control.room, .5)
        self.addCleanup(editor.deleteLater)
        flags = editor.windowFlags()
        self.assertTrue(flags & Qt.X11BypassWindowManagerHint)
        self.assertTrue(flags & Qt.WindowStaysOnTopHint)
        self.assertFalse(flags & Qt.WindowDoesNotAcceptFocus)

    def test_blocked_step_and_drag_do_not_change_history_or_selection(self):
        ed = self.enter()
        ed.bar.added.emit(THEME, "seat")
        just_added = ed.view.layout
        self.assertEqual(ed.index, 2)
        self.assertEqual(len(ed.history), 1)
        QTest.keyClick(ed, Qt.Key_Up)
        self.assertIn("重叠", ed.hint.text())
        self.assertEqual(ed.view.layout, just_added)
        self.assertEqual(ed.index, 2)
        self.assertEqual(len(ed.history), 1)
        QTest.keyClick(ed, Qt.Key_Down)
        self.assertNotIn("重叠", ed.hint.text())
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)

        start = ed.target.center().toPoint()+QPoint(0, 3)
        end = start+QPoint(0, round(.023*ed.target.width()))
        valid_frame = ed.view.frame
        QTest.mousePress(ed, Qt.LeftButton, pos=start)
        QTest.mouseMove(ed, end)
        self.assertEqual(ed.view.frame.blocked_index, 0)
        self.assertEqual(ed.view.layout, just_added)
        self.assertNotEqual(ed.drag.blocked, just_added)
        ed.bar.placed.setFocus()
        QTest.keyClick(ed.bar.placed, Qt.Key_Down)
        self.assertEqual((ed.index, ed.bar.placed.currentIndex()), (0, 0))
        self.assertEqual(ed.view.frame.blocked_index, ed.index)
        QTest.mouseRelease(ed, Qt.LeftButton, pos=end)
        self.assertIs(ed.view.frame, valid_frame)
        self.assertIsNone(ed.drag)
        self.assertEqual(ed.index, 0)
        self.assertIn("重叠", ed.hint.text())
        self.assertEqual(ed.view.layout, just_added)
        self.assertEqual(len(ed.history), 1)
        self.assertEqual(store.selected(), self.layout)

    def test_zoom_pan_pick_on_negative_origin_and_restore(self):
        ed = self.enter()
        area = QRect(-440, 0, 390, 750)
        ed.arrange(area, 743)
        self.assertTrue(area.contains(ed.geometry()))
        self.assertLessEqual(ed.target.width(), area.width())
        self.assertTrue(ed.rect().contains(ed.bar.geometry()))
        center = ed.target.center()
        event = QWheelEvent(center, QPointF(ed.mapToGlobal(center.toPoint())), QPoint(),
                            QPoint(0, 240), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        self.app.sendEvent(ed, event)
        self.assertGreater(ed.target.width(), area.width())
        old = ed.view.camera.left
        pt = ed.target.center().toPoint()
        QTest.mousePress(ed, Qt.MiddleButton, pos=pt)
        QTest.mouseRelease(ed, Qt.MiddleButton, pos=pt+QPoint(42, 0))
        self.assertAlmostEqual(ed.view.camera.left-old, 42)
        QTest.mouseClick(ed, Qt.LeftButton, pos=ed.target.center().toPoint()+QPoint(0, 3))
        self.assertEqual(ed.index, 0)
        QTest.keyClick(ed, Qt.Key_F)
        self.assertAlmostEqual(ed.target.width(), 390)
        self.control.stop()
        self.assertFalse(ed.isVisible())
        self.assertIsNone(self.control.editor)

    def test_hidden_item_keys_save_undo_and_commit(self):
        ed = self.enter()
        ed.bar.placed.setCurrentIndex(1)
        QTest.keyClick(ed, Qt.Key_Up)
        self.assertEqual(ed.view.layout["items"][1]["y"], 7)
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(ed.view.layout, self.layout)
        ed.bar.added.emit(THEME, "seat")
        self.assertEqual(ed.index, 2)
        QTest.keyClick(ed, Qt.Key_R)
        self.assertEqual(ed.view.layout["items"][2]["dir"], 1)
        QTest.keyClick(ed, Qt.Key_Delete)
        self.assertEqual(len(ed.view.layout["items"]), 2)
        ed.bar.buttons["undo"].click()
        with patch.object(QInputDialog, "getText", return_value=("我的房间", True)):
            QTest.keyClick(ed, Qt.Key_S, Qt.ControlModifier)
        self.assertEqual(store.layouts()["我的房间"], ed.view.layout)
        self.assertEqual(store.selected(), self.layout)
        with patch.object(store, "select", side_effect=store.RoomError("写入失败")):
            ed.bar.buttons["done"].click()
        self.assertTrue(ed.isVisible())
        self.assertEqual(ed.original.layout, self.layout)
        self.assertIn("写入失败", ed.hint.text())
        ed.bar.buttons["done"].click()
        self.assertIsNone(self.control.editor)
        self.assertEqual(self.control.room.layout, store.layouts()["我的房间"])
        self.assertEqual(store.selected(), self.control.room.layout)
        self.assertTrue(self.control.active)
        self.assertIs(self.control.guide.room, self.control.room)

    def test_redo_survives_a_blocked_step_and_clears_on_a_new_edit(self):
        ed = self.enter()
        redo = ed.bar.buttons["redo"]
        self.assertFalse(redo.isEnabled())
        ed.bar.added.emit(THEME, "seat")
        added = ed.view.layout
        QTest.keyClick(ed, Qt.Key_Down)
        moved = ed.view.layout
        self.assertNotEqual(moved, added)
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(ed.view.layout, added)
        self.assertEqual(ed.index, 2)
        QTest.keyClick(ed, Qt.Key_Up)
        self.assertIn("重叠", ed.hint.text())
        self.assertEqual(ed.view.layout, added)
        self.assertTrue(redo.isEnabled())
        redo.click()
        self.assertEqual(ed.view.layout, moved)
        self.assertFalse(redo.isEnabled())

        ed.bar.buttons["undo"].click()
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(ed.view.layout, self.layout)
        QTest.keyClick(ed, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(ed.view.layout, added)
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(ed.view.layout, moved)
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)
        QTest.keyClick(ed, Qt.Key_Right)
        branch = ed.view.layout
        self.assertNotIn(branch, (added, moved))
        self.assertFalse(redo.isEnabled())
        QTest.keyClick(ed, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(ed.view.layout, branch)
        self.assertEqual(store.selected(), self.layout)

    def test_history_shortcuts_wait_for_release_and_drag_is_one_edit(self):
        ed = self.enter()
        ed.bar.added.emit(THEME, "seat")
        before = ed.view.layout
        QTest.keyClick(ed, Qt.Key_Down)
        ed.bar.buttons["undo"].click()
        self.assertTrue(ed.bar.buttons["redo"].isEnabled())
        start = ed.target.center().toPoint()+QPoint(0, 3)
        QTest.mousePress(ed, Qt.LeftButton, pos=start)
        for n, modifiers in enumerate((Qt.ControlModifier, Qt.ShiftModifier,
                                       Qt.ControlModifier | Qt.ShiftModifier), 1):
            end = start-QPoint(round(n*ed.target.width()*.025), 0)
            QTest.mouseMove(ed, end)
            preview = ed.view.layout
            QTest.keyClick(ed, Qt.Key_Z, modifiers)
            self.assertEqual(ed.view.layout, preview)
            self.assertEqual(len(ed.history), 1)
        QTest.mouseRelease(ed, Qt.LeftButton, pos=end)
        after = ed.view.layout
        self.assertNotEqual(after, before)
        self.assertEqual(len(ed.history), 2)
        self.assertFalse(ed.bar.buttons["redo"].isEnabled())
        QTest.keyClick(ed, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(ed.view.layout, before)
        QTest.keyClick(ed, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(ed.view.layout, after)
