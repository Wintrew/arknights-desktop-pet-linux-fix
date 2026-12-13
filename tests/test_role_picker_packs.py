"""Check missing-role actions without downloading real GitHub assets."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QDialog

from deskpet.animation.roster import ROSTER
from deskpet.desktop.role_picker import CARD, PACK_ACTION, PackError, RolePicker


class RolePickerPacksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.installed = {"阿米娅"}
        self.copied = {}
        self.enterContext(patch("deskpet.desktop.role_picker.role_available", side_effect=self.installed.__contains__))
        self.enterContext(patch("deskpet.desktop.role_picker.copied_archive", side_effect=self.copied.get))
        absent = Path(self.enterContext(TemporaryDirectory())) / "portrait.png"
        self.enterContext(patch("deskpet.animation.role_assets.asset_path", return_value=absent))
        self.picker = RolePicker("阿米娅", QRect(0, 0, 1024, 680))
        self.addCleanup(self.picker.close)
        self.picker.show()
        self.item = self.picker.roles.findItems("万顷", Qt.MatchExactly)[0]

    def wait_for(self, condition):
        deadline = monotonic() + 2
        while not condition() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(condition())

    def test_role_grid_displays_six_columns_and_five_rows(self):
        self.app.processEvents()
        roles = self.picker.roles
        origin = roles.visualItemRect(roles.item(0)).top()
        self.assertEqual(roles.visualItemRect(roles.item(5)).top(), origin)
        self.assertEqual(roles.visualItemRect(roles.item(6)).top(), origin + CARD.height())
        self.assertEqual(roles.visualItemRect(roles.item(29)).top(), origin + 4 * CARD.height())

    def test_uninstalled_role_switches_only_after_background_download(self):
        release = Event()
        started = Event()

        def install(role, progress, cancelled):
            progress(2, 4)
            started.set()
            if release.wait(2) and not cancelled():
                self.installed.add(role)

        preview = self.item.data(Qt.DecorationRole)
        self.assertFalse(preview.isNull())
        self.assertEqual(preview.width(), 64)
        self.assertEqual(self.item.data(PACK_ACTION), "下载资源")
        with patch("deskpet.desktop.role_picker.download_role_pack", side_effect=install):
            self.picker.choose(self.item)
            try:
                self.wait_for(lambda: started.is_set() and self.picker.progress_bar.value() == 50)
                self.assertIsNone(self.picker.role)
            finally:
                release.set()
            self.wait_for(lambda: self.picker.result() == QDialog.Accepted)
        self.assertEqual(self.picker.role, "万顷")

    def test_download_all_installs_only_missing_roles_and_keeps_picker_open(self):
        pending = tuple(role for role in ROSTER if role in {"万顷", "塔露拉（友方）"})
        self.installed.update(set(ROSTER).difference(pending))
        self.picker.refresh.click()

        def install(role, **_):
            self.installed.add(role)

        with patch("deskpet.desktop.role_picker.download_role_pack", side_effect=install) as download:
            self.picker.download_all.click()
            self.wait_for(lambda: self.picker.task is None)
        self.assertEqual([call.args[0] for call in download.call_args_list], list(pending))
        self.assertTrue(self.picker.isVisible())
        self.assertIsNone(self.picker.role)
        self.assertFalse(self.picker.download_all.isEnabled())
        self.assertEqual(self.item.data(PACK_ACTION), "")
        self.assertIn("全部干员资源已安装", self.picker.message.text())

    def test_download_all_failure_keeps_completed_packs_and_retries_missing_roles(self):
        pending = tuple(role for role in ROSTER if role in {"万顷", "塔露拉（友方）", "复奏"})
        self.installed.update(set(ROSTER).difference(pending))
        self.picker.refresh.click()
        blocked = True

        def install(role, **_):
            if blocked and role == pending[1]:
                raise PackError("连接超时")
            self.installed.add(role)

        with patch("deskpet.desktop.role_picker.download_role_pack", side_effect=install) as download:
            self.picker.download_all.click()
            self.wait_for(lambda: self.picker.task is None)
            self.assertEqual([call.args[0] for call in download.call_args_list], list(pending[:2]))
            self.assertIn(pending[0], self.installed)
            self.assertNotIn(pending[1], self.installed)
            for text in (pending[1], "连接超时", "VPN", "978533157"):
                self.assertIn(text, self.picker.message.text())
            self.assertTrue(self.picker.download_all.isEnabled())
            blocked = False
            download.reset_mock()
            self.picker.download_all.click()
            self.wait_for(lambda: self.picker.task is None)
            self.assertEqual([call.args[0] for call in download.call_args_list], list(pending[1:]))
        self.assertEqual(self.installed, set(ROSTER))
        self.assertIsNone(self.picker.role)

    def test_manual_import_offers_download_after_bad_archive(self):
        self.copied["万顷"] = Path("pack.zip")
        self.picker.roles.setCurrentItem(self.item)
        self.assertEqual(self.picker.apply_button.text(), "导入资源")

        def install(role, **_):
            self.installed.add(role)

        with (patch("deskpet.desktop.role_picker.prepare_role", side_effect=PackError("ZIP 已损坏")) as local,
              patch("deskpet.desktop.role_picker.download_role_pack", side_effect=install) as online):
            self.picker.choose(self.item)
            self.wait_for(self.picker.retry.isVisible)
            self.assertIsNone(self.picker.role)
            self.assertIn("ZIP 已损坏", self.picker.message.text())
            online.assert_not_called()
            local.assert_called_once()
            self.assertEqual(local.call_args.args, ("万顷",))
            self.assertTrue(callable(local.call_args.kwargs["cancelled"]))
            self.picker.retry.click()
            self.wait_for(lambda: self.picker.result() == QDialog.Accepted)
            online.assert_called_once()
        self.assertEqual(self.picker.role, "万顷")

    def test_copied_zip_installs_without_network(self):
        self.copied["万顷"] = Path("pack.zip")

        def install(role, *, cancelled):
            self.installed.add(role)
            return True

        with (patch("deskpet.desktop.role_picker.prepare_role", side_effect=install),
              patch("deskpet.desktop.role_picker.download_role_pack") as online):
            self.picker.choose(self.item)
            self.wait_for(lambda: self.picker.result() == QDialog.Accepted)
            online.assert_not_called()
        self.assertEqual(self.picker.role, "万顷")

    def test_closing_picker_cancels_pending_download(self):
        started = Event()
        stopped = Event()

        def install(role, progress, cancelled):
            started.set()
            deadline = monotonic() + 2
            while not cancelled() and monotonic() < deadline:
                sleep(.01)
            if cancelled():
                stopped.set()
                raise PackError("已取消")

        with patch("deskpet.desktop.role_picker.download_role_pack", side_effect=install):
            self.picker.choose(self.item)
            self.wait_for(started.is_set)
            self.picker.reject()
            self.wait_for(stopped.is_set)
        self.assertIsNone(self.picker.role)
        self.assertIsNone(self.picker.task)
