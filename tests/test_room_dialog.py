"""Exercise the real Qt editor, geometry and user storage without the network or the native renderer."""
import os
from pathlib import Path
import tempfile
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from deskpet.rooms import scene, store
from deskpet.rooms.dialog import RoomDialog


def preset(theme):
    return {"theme": theme, "items": [
        dict(pack=theme, id="seat", x=4, y=2, dir=0),
        dict(pack=theme, id="floor", x=0, y=0, dir=0),
    ]}


def frame(layout, *, width, foreground=-1, **kwargs):
    """Seat with a recessed right edge inside its bounding rectangle."""
    height = round(width*.35)
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(Qt.black)
    ids = bytearray(width*height*2)
    if layout.get("items") and layout["items"][0]["id"] == "seat":
        for y in range(height//3, 2*height//3):
            left = y*width + width//2 - width//8
            length = width//8 + (width//20 if y < 7*height//12 else width//8)
            ids[left*2:(left+length)*2] = b"\x01\x00"*length
    return scene.Frame(image, bytearray([255])*(width*height), ids, width*.32, foreground)


class RoomDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.installed = {"white", "meeting"}
        catalog = {tid: dict(id=tid, name=name, count=2, width=width, depth=10, size=125698)
                   for tid, name, width in (("white", "纯色简约", 34), ("orange", "橘色简约", 34),
                                            ("meeting", "会客室", 46))}
        furniture = {
            "seat": dict(width=4, height=2, depth=2, name="沙发", location="FLOOR", rotate=True, type="SEATING"),
            "floor": dict(width=34, height=1, depth=10, name="地板", location="NONE", rotate=False, type="FLOOR"),
        }
        preview = self.folder / "thumb.jpg"
        self.assertTrue(frame({}, width=900).image.save(str(preview)))
        self.enterContext(patch.object(store, "data_directory", return_value=self.folder))
        self.enterContext(patch.object(store, "catalog", return_value=catalog))
        self.enterContext(patch.object(store, "installed", side_effect=self.installed.__contains__))
        self.enterContext(patch.object(store, "preview_path", return_value=preview))
        self.enterContext(patch.object(scene, "default_layout", side_effect=preset))
        self.enterContext(patch.object(scene, "furniture", return_value=furniture))
        self.enterContext(patch.object(scene, "render", side_effect=frame))

    def dialog(self):
        dlg = RoomDialog()
        self.addCleanup(self.app.sendPostedEvents, dlg, QEvent.DeferredDelete)
        self.addCleanup(dlg.deleteLater)
        self.addCleanup(dlg.hide)
        dlg.show()
        self.app.processEvents()
        return dlg

    def wait_for(self, predicate):
        limit = monotonic() + 3
        while not predicate() and monotonic() < limit:
            # qWait also flushes unrelated deferred deletes from earlier suites.
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(predicate())

    def test_preview_before_install_and_filter(self):
        dlg = self.dialog()
        dlg.search.setText("橘色")
        self.assertEqual(dlg.entries.count(), 1)
        self.assertEqual(dlg.theme, "orange")
        self.assertIn("下载资源", dlg.apply_button.text())
        self.assertFalse(dlg.view.image.isNull())
        self.assertFalse(dlg.tools.isVisible())
        dlg.search.setText("不存在")
        self.assertTrue(dlg.empty.isVisible())
        self.assertFalse(dlg.apply_button.isEnabled())
        dlg.search.clear()
        dlg.tabs.button(1).click()
        self.assertEqual(dlg.entries.count(), 2)
        self.assertTrue(dlg.tools.isVisible())
        self.assertIsNone(store.selected())

    def test_desktop_edit_is_only_offered_for_a_ready_draft(self):
        dlg = self.dialog()
        self.assertTrue(dlg.desktop_button.isVisible())
        dlg.search.setText("不存在")
        self.assertFalse(dlg.desktop_button.isVisible())
        dlg.search.setText("橘色")
        self.assertFalse(dlg.desktop_button.isVisible())
        dlg.search.setText("纯色")
        dlg.desktop_button.click()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertTrue(dlg.edit_on_desktop)
        self.assertIsNone(store.selected())
        self.assertEqual(dlg.draft, preset("white"))

    def test_yellow_outline_follows_recessed_edge_and_clears_on_blank_click(self):
        dlg = self.dialog()
        self.wait_for(lambda: not dlg.resize_timer.isActive())
        view = dlg.view
        target = view.image_rect()
        center = target.center().toPoint()
        notch = center + QPoint(round(target.width()/20), 0)
        sample = QRect(notch-QPoint(7, 7), notch+QPoint(7, 7))

        def highlighted():
            pixels = view.grab(sample).toImage()
            return any(c.red() > 105 and c.green() > 85 and c.blue()+20 < min(c.red(), c.green())
                       for y in range(pixels.height()) for x in range(pixels.width())
                       for c in (pixels.pixelColor(x, y),))

        self.assertFalse(highlighted())
        QTest.mouseClick(view, Qt.LeftButton, pos=center)
        self.assertEqual(view.index, 0)
        self.assertTrue(highlighted())
        QTest.mouseClick(view, Qt.LeftButton, pos=target.topLeft().toPoint()+QPoint(8, 8))
        self.assertEqual(view.index, -1)
        self.assertFalse(highlighted())

    def test_drag_uses_letterboxed_coordinates_and_one_undo_step(self):
        dlg = self.dialog()
        dlg.resize(470, 750)
        self.app.processEvents()
        view = dlg.view
        self.wait_for(lambda: not dlg.resize_timer.isActive())
        width = view.image.width()
        self.assertEqual(width, min(1200, max(640, round(view.width()*view.devicePixelRatioF()))))
        self.assertEqual(view.hit(QPoint(10, 3)), -1)
        center = view.image_rect().center().toPoint()
        self.assertEqual(view.hit(center), 0)
        QTest.mousePress(view, Qt.LeftButton, pos=center)
        for n in (10, 25, 50):
            QTest.mouseMove(view, center + QPoint(n, 0))
        QTest.mouseRelease(view, Qt.LeftButton, pos=center + QPoint(50, 0))
        self.assertEqual(dlg.draft, scene.move(preset("white"), 0, 50*width/view.image_rect().width(), 0, width))
        self.assertTrue(dlg.dirty)
        self.assertEqual(len(dlg.undo_stack), 1)
        dlg.undo_button.click()
        self.assertEqual(dlg.draft, preset("white"))
        self.assertFalse(dlg.dirty)
        dlg.turn.click()
        self.assertEqual(dlg.draft["items"][0]["dir"], 1)
        dlg.remove.click()
        self.assertEqual(len(dlg.draft["items"]), 1)
        dlg.reset.click()
        self.assertEqual(dlg.draft, preset("white"))

    def test_drag_keeps_last_free_cell_and_records_only_one_undo(self):
        dlg = self.dialog()
        dlg.add_button.click()
        base = dlg.draft
        dlg.pick(0)
        width = dlg.view.image.width()

        def move_to(x, y, finished=False):
            old, new = scene._scale(3, 10), scene._scale(y+1, 10)
            dx = width*scene.NEAR/34 * ((x+2-17)*new - (4+2-17)*old)
            dy = width*scene.SPAN * (scene._distance(old)-scene._distance(new))
            dlg.drag(dx, dy, finished)

        move_to(15, 4)
        self.assertIn("重叠", dlg.message.text())
        self.assertEqual(dlg.draft, base)
        self.assertEqual(dlg.view.frame.blocked_index, 0)
        self.assertEqual(dlg.drag_preview.blocked["items"][0]["x"], 15)
        move_to(11, 4)
        self.assertFalse(dlg.message.text())
        self.assertEqual(dlg.view.frame.blocked_index, -1)
        valid_frame = dlg.view.frame
        last_free = dlg.draft
        self.assertEqual(last_free["items"][0]["x"], 11)
        move_to(12, 4)
        self.assertEqual(dlg.view.frame.blocked_index, 0)
        move_to(12, 4, True)
        self.assertIs(dlg.view.frame, valid_frame)
        self.assertIsNone(dlg.drag_preview)
        self.assertIn("重叠", dlg.message.text())
        self.assertEqual(dlg.draft, last_free)
        self.assertEqual(len(dlg.undo_stack), 2)
        dlg.undo()
        self.assertEqual(dlg.draft, base)

    def test_old_overlaps_remain_editable_but_cannot_be_saved_or_applied(self):
        dlg = self.dialog()
        old = preset("white")
        old["items"].append(dict(old["items"][0]))
        dlg.draw(old)
        dlg.controls(2)
        with patch.object(QInputDialog, "getText") as prompt:
            self.assertFalse(dlg.save())
            prompt.assert_not_called()
        dlg.apply()
        self.assertIn("重叠", dlg.message.text())
        self.assertIsNone(store.selected())
        self.assertFalse(store.layouts())
        dlg.take_out()
        dlg.apply()
        self.assertEqual(store.selected(), preset("white"))

    def test_narrow_blocked_drag_keeps_the_same_cell_during_reflow(self):
        dlg = self.dialog()
        dlg.add_button.click()
        before = dlg.draft
        dlg.resize(550, 540)
        self.app.processEvents()
        dlg.resize(360, 540)
        self.wait_for(lambda: not dlg.resize_timer.isActive())
        view = dlg.view
        rect = view.image_rect()
        start = rect.center().toPoint()
        end = start + QPoint(round(rect.width()*.278), round(rect.width()*.019))
        pointer = view.mapToGlobal(end)
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        QTest.mouseMove(view, end)
        self.app.processEvents()
        self.assertIn("重叠", dlg.message.text())
        self.assertEqual(view.image_rect(), rect)
        self.assertEqual(view.frame.blocked_index, 0)
        blocked = dlg.drag_preview.blocked

        # A window resize under a stationary cursor must not move the furniture.
        view.setFixedWidth(round(rect.width()*.8))
        self.app.processEvents()
        self.assertLess(view.image_rect().width(), rect.width())
        QTest.mouseMove(view, view.mapFromGlobal(pointer))
        self.assertEqual(dlg.drag_preview.blocked, blocked)
        QTest.mouseRelease(view, Qt.LeftButton, pos=view.mapFromGlobal(pointer))
        self.assertEqual(dlg.draft, before)
        self.assertEqual(len(dlg.undo_stack), 1)
        self.assertIsNone(dlg.drag_preview)

    def test_changing_selection_mid_drag_cannot_leave_the_editor_locked(self):
        dlg = self.dialog()
        dlg.add_button.click()
        before = dlg.draft
        view = dlg.view
        start = view.image_rect().center().toPoint()
        end = start + QPoint(20, 0)
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        QTest.mouseMove(view, end)
        dlg.placed.setFocus()
        QTest.keyClick(dlg.placed, Qt.Key_Down)  # Next item is the immovable flooring.
        self.assertEqual((dlg.placed.currentIndex(), view.index), (0, 0))
        QTest.mouseRelease(view, Qt.LeftButton, pos=end)
        self.assertIsNone(dlg.drag_preview)
        self.assertNotEqual(dlg.draft, before)
        dlg.undo_button.click()
        self.assertEqual(dlg.draft, before)
        dlg.placed.setCurrentIndex(1)
        self.assertEqual(view.index, 1)

    def test_mix_save_reopen_apply_and_remove_independently(self):
        self.installed.add("orange")
        dlg = self.dialog()
        self.assertEqual(dlg.sources.findData("meeting"), -1)
        dlg.sources.setCurrentIndex(dlg.sources.findData("orange"))
        dlg.add_button.click()
        self.assertEqual(dlg.draft["items"][-1]["pack"], "orange")
        dlg.available.setCurrentIndex(dlg.available.findData("floor"))
        dlg.add_button.click()
        self.assertEqual(len(dlg.draft["items"]), 3)
        self.assertEqual(dlg.draft["items"][-1]["id"], "floor")
        expected = dlg.draft
        with patch.object(QInputDialog, "getText", return_value=(" 阅读角 ", True)):
            dlg.save_button.click()
        self.assertEqual(store.layouts(), {"阅读角": expected})
        self.assertIsNone(store.selected())
        dlg.entries.setCurrentRow(-1)
        dlg.tabs.button(0).click()
        self.assertEqual(dlg.draft, preset("white"))
        dlg.tabs.button(2).click()
        self.assertEqual(dlg.draft, expected)
        dlg.apply_button.click()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(store.selected(), expected)
        reopened = self.dialog()
        self.assertEqual(reopened.name, "阅读角")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            reopened.delete_button.click()
        self.assertEqual(store.layouts(), {})
        self.assertEqual(store.selected(), expected)
        reopened.off.click()
        self.assertIsNone(store.selected())

    def test_unsaved_changes_survive_cancelled_switch_and_close(self):
        dlg = self.dialog()
        dlg.add_button.click()
        edited = dlg.draft
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            dlg.entries.setCurrentRow(1)
            dlg.reject()
        self.assertTrue(dlg.isVisible())
        self.assertEqual(dlg.draft, edited)
        self.assertEqual(dlg.entries.currentRow(), 0)
        with (patch.object(QMessageBox, "question", return_value=QMessageBox.Save),
              patch.object(QInputDialog, "getText", return_value=("双沙发", True))):
            dlg.entries.setCurrentRow(1)
        self.assertEqual(dlg.theme, "orange")
        self.assertEqual(store.layouts(), {"双沙发": edited})
        self.assertIsNone(store.selected())

    def test_download_is_nonblocking_and_does_not_replace_other_selection(self):
        started, proceed = Event(), Event()

        def install(theme, source, *, cancelled, progress):
            started.set()
            proceed.wait(3)
            progress(1, 1)
            self.installed.add(theme)

        dlg = self.dialog()
        dlg.entries.setCurrentRow(1)
        with patch.object(store, "install", side_effect=install):
            dlg.apply_button.click()
            try:
                self.wait_for(started.is_set)
                self.assertTrue(dlg.cancel.isVisible())
                dlg.entries.setCurrentRow(0)
                dlg.add_button.click()
            finally:
                proceed.set()
            self.wait_for(lambda: dlg.task is None)
        self.assertEqual(dlg.theme, "white")
        self.assertTrue(dlg.dirty)
        self.assertGreaterEqual(dlg.sources.findData("orange"), 0)
        self.assertIsNone(store.selected())

    def test_local_zip_and_missing_theme_in_active_mixed_layout(self):
        mixed = preset("white")
        mixed["items"][0]["pack"] = "orange"
        store.select(mixed)
        dlg = self.dialog()
        self.assertEqual(dlg.missing, ["orange"])
        with (patch.object(store, "identify", return_value="orange"),
              patch.object(store, "install", side_effect=lambda tid, *_a, **_k: self.installed.add(tid)),
              patch.object(QFileDialog, "getOpenFileName", return_value=("test.zip", ""))):
            dlg.load_zip.click()
            self.wait_for(lambda: dlg.task is None)
        self.assertEqual(dlg.draft, mixed)
        self.assertTrue(dlg.tools.isVisible())

    def test_failed_and_cancelled_installs_restore_the_download_button(self):
        dlg = self.dialog()
        dlg.entries.setCurrentRow(1)
        with patch.object(store, "install", side_effect=store.RoomError("校验失败")):
            dlg.apply_button.click()
            self.wait_for(lambda: dlg.task is None)
        self.assertEqual(dlg.message.text(), "校验失败")
        self.assertTrue(dlg.apply_button.isEnabled())
        with patch.object(store, "install"):
            dlg.apply_button.click()
            dlg.cancel.click()
            self.wait_for(lambda: dlg.task is None)
        self.assertIn("取消", dlg.message.text())
        self.assertTrue(dlg.apply_button.isEnabled())
        self.assertFalse(dlg.cancel.isVisible())
        self.assertFalse(dlg.tools.isVisible())
        self.assertIsNone(store.selected())

    def test_redo_survives_a_refused_drop_and_clears_on_a_new_edit(self):
        dlg = self.dialog()
        view = dlg.view
        view.setFocus()
        self.assertFalse(dlg.redo_button.isEnabled())
        dlg.add_button.click()
        added = dlg.draft
        dlg.turn.click()
        turned = dlg.draft
        self.assertNotEqual(turned, added)
        QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(dlg.draft, added)
        dlg.pick(0)
        # Move the original seat onto the second one at (15, 4).
        width = view.image.width()
        old, new = scene._scale(3, 10), scene._scale(5, 10)
        dlg.drag(11*old*width*scene.NEAR/34,
                 width*scene.SPAN*(scene._distance(old)-scene._distance(new)), True)
        self.assertIn("重叠", dlg.message.text())
        self.assertEqual(dlg.draft, added)
        self.assertTrue(dlg.redo_button.isEnabled())
        dlg.redo_button.click()
        self.assertEqual(dlg.draft, turned)
        self.assertFalse(dlg.redo_button.isEnabled())

        dlg.undo_button.click()
        QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(dlg.draft, preset("white"))
        QTest.keyClick(view, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(dlg.draft, added)
        QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(dlg.draft, turned)
        QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
        dlg.reset.click()
        self.assertEqual(dlg.draft, preset("white"))
        self.assertFalse(dlg.redo_button.isEnabled())
        QTest.keyClick(view, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(dlg.draft, preset("white"))
        self.assertIsNone(store.selected())

    def test_history_shortcuts_wait_for_release_and_drag_is_one_edit(self):
        dlg = self.dialog()
        dlg.add_button.click()
        before = dlg.draft
        dlg.turn.click()
        dlg.undo_button.click()
        self.assertTrue(dlg.redo_button.isEnabled())
        view = dlg.view
        self.wait_for(lambda: not dlg.resize_timer.isActive())
        target = view.image_rect()
        start = target.center().toPoint()
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        for n, modifiers in enumerate((Qt.ControlModifier, Qt.ShiftModifier,
                                       Qt.ControlModifier | Qt.ShiftModifier), 1):
            end = start+QPoint(round(n*target.width()*.025), 0)
            QTest.mouseMove(view, end)
            preview = dlg.draft
            QTest.keyClick(view, Qt.Key_Z, modifiers)
            self.assertEqual(dlg.draft, preview)
            self.assertEqual(len(dlg.undo_stack), 1)
        QTest.mouseRelease(view, Qt.LeftButton, pos=end)
        after = dlg.draft
        self.assertNotEqual(after, before)
        self.assertEqual(len(dlg.undo_stack), 2)
        self.assertFalse(dlg.redo_button.isEnabled())
        QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(dlg.draft, before)
        QTest.keyClick(view, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(dlg.draft, after)

    def test_shortcuts_work_from_inventory_and_leave_search_editing_alone(self):
        dlg = self.dialog()
        dlg.add_button.click()
        added = dlg.draft
        dlg.placed.setFocus()
        QTest.keyClick(dlg.placed, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(dlg.draft, preset("white"))
        dlg.available.setFocus()
        QTest.keyClick(dlg.available, Qt.Key_Z, Qt.ShiftModifier)
        self.assertEqual(dlg.draft, added)
        dlg.search.setFocus()
        QTest.keyClicks(dlg.search, "z")
        QTest.keyClick(dlg.search, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(dlg.search.text(), "")
        self.assertEqual(dlg.draft, added)
