"""Verify the offline installer's cleanup prompt with isolated download and cache paths."""
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QFileSystemWatcher, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from deskpet import resource_bundles as bundles
from deskpet.animation import role_assets
from deskpet.desktop.resource_import import ResourceImport
from deskpet.resource_bundles import Archive, BundleResult
from deskpet.rooms import store


class ResourceImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(role_assets, "pack_directory", return_value=root/"inbox"))
        self.enterContext(patch.object(store, "data_directory", return_value=root/"rooms"))
        self.warning = self.enterContext(patch.object(QMessageBox, "warning"))
        self.ui = ResourceImport(self.app)
        self.ui.watch = QFileSystemWatcher(self.ui)  # no real directories or timers
        self.addCleanup(self.dispose)
        self.source = role_assets.pack_directory()/"Arknights-Rooms-2.9.0.zip"
        self.source.parent.mkdir()
        inner = root/"example.zip"
        with ZipFile(inner, "w") as room:
            room.writestr("room.json", "{}")
        self.contents = inner.read_bytes()
        row = dict(id="example", size=len(self.contents), sha256=sha256(self.contents).hexdigest())
        self.enterContext(patch.object(store, "catalog", return_value={"example": row}))
        with ZipFile(self.source, "w") as archive:
            archive.write(inner, inner.name)
        self.installed = store.install("example", source=inner)
        self.result = BundleResult(rooms=1, removable=[Archive.capture(self.source)])

    def dispose(self):
        if self.ui.prompt:
            self.ui.prompt.close()
        self.drain()
        self.app.aboutToQuit.disconnect(self.ui.cancelled.set)
        self.ui.deleteLater()
        self.app.sendPostedEvents(self.ui, QEvent.DeferredDelete)

    def drain(self):
        deadline = monotonic()+5.
        while self.ui.busy or self.ui.cleaning:
            self.assertLess(monotonic(), deadline, "background cleanup did not finish")
            self.app.sendPostedEvents(self.ui, QEvent.MetaCall)
            sleep(.005)

    def prompt(self):
        self.ui.offer_cleanup(self.result)
        box = self.ui.prompt
        self.assertIsNotNone(box)
        self.assertIn(str(self.source), box.detailedText())
        self.assertNotIn(str(self.installed), box.detailedText())
        self.assertTrue(self.source.exists())
        self.addCleanup(self.app.sendPostedEvents, box, QEvent.DeferredDelete)
        return box

    def confirm(self, box):
        delete, = [b for b in box.buttons() if box.buttonRole(b) == QMessageBox.DestructiveRole]
        delete.click()
        self.drain()
        self.assertIsNone(self.ui.prompt)

    def test_broken_link_or_missing_entry_does_not_hide_a_real_download(self):
        broken = self.source.with_name("00-broken.zip")
        try:
            broken.symlink_to(self.source.with_name("missing"))
        except OSError:
            pass  # A concurrently removed file is also skipped without symlink privileges.
        stat = Path.stat

        def no_follow(path, *args, **kwargs):
            if path == broken and kwargs.get("follow_symlinks", True):
                raise AssertionError("attempted to follow a broken link")
            return stat(path, *args, **kwargs)

        with patch.object(bundles, "_sources", side_effect=lambda root: iter((broken, self.source))), \
                patch.object(Path, "stat", no_follow):
            self.assertEqual(set(self.ui._snapshot()), {self.source})
            self.assertTrue(bundles.has_bundles())
            self.assertTrue(self.ui.scan())
            self.drain()
            self.assertIsNone(self.ui.prompt)

    def test_default_and_escape_keep_download(self):
        box = self.prompt()
        self.assertEqual(box.buttonRole(box.defaultButton()), QMessageBox.RejectRole)
        self.assertIs(box.defaultButton(), box.escapeButton())
        QTest.keyClick(box, Qt.Key_Return)
        self.drain()
        self.assertIsNone(self.ui.prompt)
        self.assertTrue(self.source.is_file())
        QTest.keyClick(self.prompt(), Qt.Key_Escape)
        self.drain()
        self.assertIsNone(self.ui.prompt)
        self.assertTrue(self.source.is_file())

    def test_close_keeps_download_and_skipped_install_does_not_ask_again(self):
        self.prompt().close()
        self.drain()
        self.assertIsNone(self.ui.prompt)
        self.ui._finish(BundleResult(skipped=1))
        self.assertIsNone(self.ui.prompt)
        self.assertTrue(self.source.is_file())

    def test_explicit_delete_only_removes_listed_source(self):
        neighbor = self.source.with_name("other.zip")
        neighbor.write_bytes(b"unrelated")
        self.confirm(self.prompt())
        self.assertFalse(self.source.exists())
        self.assertEqual(self.installed.read_bytes(), self.contents)
        self.assertEqual(neighbor.read_bytes(), b"unrelated")
        self.warning.assert_not_called()

    def test_changed_install_preserves_download_after_confirmation(self):
        box = self.prompt()
        self.installed.write_bytes(b"x"*len(self.contents))
        self.confirm(box)
        self.assertTrue(self.source.exists())
        self.warning.assert_called_once()
        self.assertIn(self.source.name, self.warning.call_args.args[2])

    def test_shutdown_during_cleanup_cancels_before_removing_the_source(self):
        copy = bundles._copy

        def stop(*args, **kwargs):
            self.ui.cancelled.set()
            return copy(*args, **kwargs)

        with patch.object(bundles, "_copy", side_effect=stop):
            self.confirm(self.prompt())
        self.assertTrue(self.ui.cancelled.is_set())
        self.assertTrue(self.source.exists())
        self.warning.assert_not_called()

    def test_replaced_file_is_preserved_after_confirmation(self):
        box = self.prompt()
        replacement = self.source.with_suffix(".new")
        replacement.write_bytes(b"updated")
        replacement.replace(self.source)
        self.confirm(box)
        self.assertEqual(self.source.read_bytes(), b"updated")
        self.warning.assert_called_once()
        self.assertIn(self.source.name, self.warning.call_args.args[2])

    def test_failed_install_has_no_delete_action(self):
        self.ui._finish(BundleResult(failures=["包校验失败"]))
        box = self.ui.prompt
        self.assertIsNotNone(box)
        self.assertIn("校验失败", box.text())
        self.assertFalse(any(box.buttonRole(b) == QMessageBox.DestructiveRole for b in box.buttons()))
        box.close()
        self.app.sendPostedEvents(box, QEvent.DeferredDelete)
        self.assertTrue(self.source.is_file())

    def test_cancelled_import_never_offers_deletion(self):
        self.result.cancelled = True
        self.ui._finish(self.result)
        self.assertIsNone(self.ui.prompt)
        self.assertTrue(self.source.is_file())
