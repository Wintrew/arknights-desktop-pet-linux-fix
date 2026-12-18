"""Exercise the settings cleanup dialog against a disposable, fully offline installation."""
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from shiboken6 import isValid

from deskpet import resource_bundles as bundles
from deskpet.animation import role_assets as roles
from deskpet.desktop import archive_cleanup, resource_import
from deskpet.desktop.settings import SettingsDialog
from deskpet.rooms import store


class ArchiveCleanupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.inbox, self.external = root/"packs", root/"downloads"
        self.inbox.mkdir()
        self.external.mkdir()
        self.enterContext(patch.object(roles, "pack_directory", return_value=self.inbox))
        self.enterContext(patch.object(archive_cleanup, "pack_directory", return_value=self.inbox))
        self.enterContext(patch.object(roles, "ASSET_ROOT", root/"builtin"))
        self.enterContext(patch.object(store, "data_directory", return_value=root/"rooms"))
        self.enterContext(patch.object(store, "urlopen", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("deskpet.desktop.settings.autostart.is_enabled", return_value=False))
        self.question = self.enterContext(patch.object(QMessageBox, "question", return_value=QMessageBox.No))
        self.info = self.enterContext(patch.object(QMessageBox, "information"))
        self.choose = self.enterContext(patch.object(QFileDialog, "getExistingDirectory",
                                                     return_value=str(self.external)))

        # Keep the original downloads after installing them, just as a user who
        # declined the first cleanup offer on the previous release would do.
        self.theme = "furni_one"
        self.room = self.inbox/(self.theme+".zip")
        with ZipFile(self.room, "w") as archive:
            archive.writestr("room.json", "{}")
        row = dict(id=self.theme, size=self.room.stat().st_size, sha256=sha256(self.room.read_bytes()).hexdigest())
        self.enterContext(patch.object(store, "catalog", return_value={self.theme: row}))
        self.role = "缪尔赛思"
        models = root/"models"
        models.mkdir()
        for name in roles.required_role_files(self.role):
            (models/name).write_bytes(name.encode())
        self.operator = roles.build_role_pack(self.role, self.inbox, assets=models)
        self.assertEqual(bundles.install_bundles().installed, 2)
        self.copy = self.external/"my room.zip"
        self.copy.write_bytes(self.room.read_bytes())
        self.other = self.external/"unrelated.zip"
        self.other.write_bytes(b"private")
        self.queue = resource_import.ResourceImport(self.app)
        self.enterContext(patch.object(resource_import, "imports", return_value=self.queue))
        home = SimpleNamespace(
            settings=QSettings(str(root/"settings.ini"), QSettings.IniFormat), desktop=None,
            display=self.app.primaryScreen(), rendered_frame_count=0, isVisible=lambda: False,
            size_percent=100, face_override=None, dance_choice="自动编舞", opacity_percent=100,
            show_head_labels=True, mouse_passthrough=False, frame_rate=60, window_seating_enabled=True,
            gravity_direction=2, orbit_enabled=False, rig=SimpleNamespace(name="阿米娅"),
            can_switch_role=True, pointer_locked=lambda: False, descent=None, gpu_display=None,
        )
        self.settings = SettingsDialog(home, {"普通": 100})
        self.settings.timer.stop()
        self.settings.show()
        self.addCleanup(self.dispose)

    def dispose(self):
        dialog = getattr(self.settings, "archive_dialog", None)
        if dialog is not None and isValid(dialog):
            if dialog.working:
                dialog.reject()
                self.wait(dialog)
            if dialog.isVisible():
                dialog.close()
            self.app.sendPostedEvents(dialog, QEvent.DeferredDelete)
        self.settings.close()
        self.settings.deleteLater()
        self.app.sendPostedEvents(self.settings, QEvent.DeferredDelete)
        self.app.aboutToQuit.disconnect(self.queue.cancelled.set)
        self.queue.deleteLater()
        self.app.sendPostedEvents(self.queue, QEvent.DeferredDelete)

    def wait(self, widget):
        deadline = monotonic()+6.
        while widget.busy if widget is self.queue else widget.working:
            self.assertLess(monotonic(), deadline, "worker did not finish")
            self.app.sendPostedEvents(widget, QEvent.MetaCall)
            sleep(.005)

    def open_dialog(self, wait=True):
        self.assertEqual(self.settings.cleanup.text(), "清理已安装压缩包")
        QTest.mouseClick(self.settings.cleanup, Qt.LeftButton)
        dialog = self.settings.archive_dialog
        self.assertTrue(dialog.isVisible())
        self.assertTrue(self.queue.cleaning)
        if wait:
            self.wait(dialog)
        return dialog

    def test_settings_review_never_runs_installer_and_unlocks_after_close(self):
        with patch.object(bundles, "install_bundles", wraps=bundles.install_bundles) as install:
            dialog = self.open_dialog()
            self.assertEqual({a.path for a in dialog.selected()}, {self.operator, self.room})
            self.assertTrue(dialog.remove.isEnabled())
            self.assertFalse(self.queue.scan())
            dialog.default.click()
            self.wait(dialog)
            install.assert_not_called()
            dialog.close()
            self.assertFalse(self.queue.cleaning)
            self.assertTrue(self.queue.scan())
            self.wait(self.queue)
            install.assert_called_once()
        self.assertIsNone(self.queue.prompt)
        self.assertTrue(self.room.exists() and self.operator.exists())

    def test_external_folder_and_remembered_copies_start_unchecked(self):
        bundles.remember_external_archives([bundles.Archive.capture(self.copy)])
        dialog = self.open_dialog()
        self.assertEqual(dialog.list.topLevelItemCount(), 3)
        self.assertEqual({a.path for a in dialog.selected()}, {self.operator, self.room})
        dialog.other.click()
        self.wait(dialog)
        self.choose.assert_called_once()
        self.assertIn(str(self.external), dialog.location.text())
        self.assertEqual(dialog.list.topLevelItemCount(), 1)
        self.assertFalse(dialog.selected())
        self.assertFalse(dialog.remove.isEnabled())
        dialog.toggle.click()
        self.assertEqual([i.path for i in dialog.selected()], [self.copy])
        self.assertTrue(dialog.remove.isEnabled())
        dialog.toggle.click()
        self.assertFalse(dialog.remove.isEnabled())
        dialog.close_button.click()
        self.assertTrue(self.copy.exists() and self.other.exists())
        self.assertFalse(self.queue.cleaning)

    def test_decline_then_confirm_removes_only_the_selected_zip(self):
        dialog = self.open_dialog()
        dialog.toggle.click()
        self.assertFalse(dialog.remove.isEnabled())
        for index in range(dialog.list.topLevelItemCount()):
            row = dialog.list.topLevelItem(index)
            if row.text(0) == self.room.name:
                row.setCheckState(0, Qt.Checked)
        self.assertEqual([a.path for a in dialog.selected()], [self.room])
        dialog.remove.click()
        self.assertEqual(self.question.call_args.args[-1], QMessageBox.No)
        self.assertTrue(self.room.exists())
        self.question.return_value = QMessageBox.Yes
        dialog.remove.click()
        self.assertFalse(dialog.close_button.isEnabled())
        self.assertFalse(self.queue.scan())
        self.wait(dialog)
        self.assertFalse(self.room.exists())
        self.assertTrue(self.operator.exists() and self.copy.exists() and self.other.exists())
        self.assertTrue(store.installed(self.theme))
        self.assertTrue(roles.role_available(self.role))
        self.assertEqual(dialog.list.topLevelItemCount(), 1)
        self.assertFalse(dialog.remove.isEnabled())
        self.assertTrue(self.queue.cleaning)
        dialog.close_button.click()
        self.assertFalse(self.queue.cleaning)

    def test_replacement_between_review_and_confirmation_is_preserved(self):
        dialog = self.open_dialog()
        dialog.other.click()
        self.wait(dialog)
        dialog.toggle.click()
        self.copy.write_bytes(b"new download")
        self.question.return_value = QMessageBox.Yes
        dialog.remove.click()
        self.wait(dialog)
        self.assertEqual(self.copy.read_bytes(), b"new download")
        self.assertTrue(dialog.details.isVisible())
        self.assertIn(self.copy.name, dialog.failures[0])
        self.assertTrue(store.installed(self.theme))
        dialog.default.click()
        self.wait(dialog)
        self.assertEqual(len(dialog.selected()), 2)
        self.assertFalse(dialog.details.isVisible())

    def test_cancel_check_holds_queue_until_worker_returns_then_allows_reopening(self):
        gate = Event()
        find = bundles.find_installed_archives

        def delayed(*args, **kwargs):
            gate.wait(3)
            return find(*args, **kwargs)

        with patch.object(bundles, "find_installed_archives", side_effect=delayed):
            dialog = self.open_dialog(wait=False)
            self.assertTrue(dialog.working)
            dialog.close_button.click()
            self.assertTrue(dialog.cancel.is_set())
            self.assertTrue(self.queue.cleaning)
            self.assertFalse(self.queue.scan())
            gate.set()
            self.wait(dialog)
        self.assertFalse(self.queue.cleaning)
        self.assertFalse(dialog.isVisible())
        self.assertTrue(self.operator.exists() and self.room.exists())
        self.app.sendPostedEvents(dialog, QEvent.DeferredDelete)
        self.assertEqual(len(self.open_dialog().selected()), 2)

    def test_settings_does_not_open_a_second_queue(self):
        for field, value in (("busy", True), ("cleaning", True), ("prompt", object())):
            with patch.object(self.queue, field, value):
                self.settings.cleanup.click()
                self.assertIsNone(getattr(self.settings, "archive_dialog", None))
        self.assertEqual(self.info.call_count, 3)
