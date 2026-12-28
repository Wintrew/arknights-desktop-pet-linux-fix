"""Exercise release checks without contacting GitHub or opening a browser."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QByteArray, QObject, QSettings, Signal
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication

from deskpet.desktop.updates import CHECK_INTERVAL_MS, LATEST_RELEASE_API, ReleaseChecker, launcher_managed, version_key


class Reply(QObject):
    finished = Signal()

    def __init__(self, payload, error=QNetworkReply.NetworkError.NoError):
        super().__init__()
        self.payload, self.network_error = payload, error
        self.aborted = False

    def error(self):
        return self.network_error

    def readAll(self):
        return QByteArray(json.dumps(self.payload).encode())

    def abort(self):
        self.aborted = True


class ReleaseCheckerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DESKPET_LAUNCHER": ""}))
        self.network = self.enterContext(patch("deskpet.desktop.updates.QNetworkAccessManager"))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "packaging").mkdir()
        (root / "packaging/VERSION").write_text("2.4.0\n", encoding="ascii")
        self.settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        self.enterContext(patch("deskpet.desktop.updates.ROOT", root))
        self.checker = ReleaseChecker(self.settings, self.app)
        self.addCleanup(self.checker.deleteLater)
        self.addCleanup(self.checker.stop)

    def respond(self, tag, *, error=QNetworkReply.NetworkError.NoError, prerelease=False):
        # Only the version tag should affect the destination, even if other URLs are present.
        reply = Reply(dict(tag_name=tag, draft=False, prerelease=prerelease,
                           html_url="https://example.invalid/asset.zip"), error)
        with patch.object(self.network.return_value, "get", return_value=reply) as request:
            self.checker.check()
            self.checker.check()
            request.assert_called_once()
            self.assertEqual(request.call_args.args[0].url().toString(), LATEST_RELEASE_API)
            self.assertTrue(self.checker.checking)
            reply.finished.emit()
            self.assertFalse(self.checker.checking)

    def test_numeric_order_and_stable_release_over_preview(self):
        self.assertGreater(version_key("v2.10.0"), version_key("2.9.0"))
        self.assertGreater(version_key("2.4.0"), version_key("v2.4.0-preview.4"))
        self.assertIsNone(version_key("v2.4.0/asset.zip"))

    def test_launcher_install_skips_autocheck_without_changing_standalone_settings(self):
        with patch("sys.platform", "win32"), patch.dict(os.environ, DESKPET_LAUNCHER="1"):
            self.checker = ReleaseChecker(self.settings, self.app)
        self.addCleanup(self.checker.deleteLater)
        self.addCleanup(self.checker.stop)
        self.checker.start()
        self.checker.set_automatic(True)
        self.assertFalse(self.checker.automatic)
        self.assertFalse(self.checker._timer.isActive())
        self.assertFalse(self.settings.contains("updates/automatic"))
        self.network.assert_not_called()
        self.respond("v2.5.0")
        self.assertEqual(self.checker.release_tag, "v2.5.0")
        self.assertFalse(self.checker._timer.isActive())

    def test_old_launcher_requires_a_frozen_windows_app_in_a_marked_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "apps/pet-1234-5678/ArknightsDesktopPet/ArknightsDesktopPet.exe"
            with patch("sys.executable", str(exe)), patch("sys.platform", "win32"):
                with patch("sys.frozen", True, create=True):
                    self.assertFalse(launcher_managed())
                    (root / ".deskpet-library").touch()
                    self.assertTrue(launcher_managed())
                    with patch("sys.executable", str(root / "ArknightsDesktopPet/ArknightsDesktopPet.exe")):
                        self.assertFalse(launcher_managed())
                self.assertFalse(launcher_managed())
        with patch("sys.platform", "darwin"), patch.dict(os.environ, DESKPET_LAUNCHER="1"):
            self.assertFalse(launcher_managed())

    def test_manual_check_only_opens_the_release_on_request(self):
        with patch("deskpet.desktop.updates.QDesktopServices.openUrl") as open_url:
            self.respond("v2.4.0")
            self.assertEqual(self.checker.status, "暂无更新")
            self.respond("v2.10.0")
            self.assertEqual(self.checker.release_tag, "v2.10.0")
            open_url.assert_not_called()
            self.checker.open_release()
        self.assertEqual(open_url.call_args.args[0].toString(),
                         "https://github.com/tangjiewei0336/arknights-desktop-pet/releases/tag/v2.10.0")

    def test_automatic_checks_reschedule_and_notify_once_per_release(self):
        notifications = []
        self.checker.new_release.connect(notifications.append)
        self.checker.start()
        self.assertTrue(self.checker._timer.isActive())
        for tag in ("v2.5.0", "v2.5.0", "v2.6.0"):
            reply = Reply(dict(tag_name=tag))
            with patch.object(self.network.return_value, "get", return_value=reply):
                self.checker._timer.timeout.emit()
                reply.finished.emit()
            self.assertEqual(self.checker._timer.interval(), CHECK_INTERVAL_MS)
        self.assertEqual(notifications, ["v2.5.0", "v2.6.0"])
        self.assertEqual(self.settings.value("updates/lastNotice"), "v2.6.0")

        self.checker.set_automatic(False)
        self.assertFalse(self.checker._timer.isActive())
        self.respond("v2.6.0")
        self.assertFalse(self.checker._timer.isActive())
        self.assertFalse(self.settings.value("updates/automatic", type=bool))

    def test_offline_and_prerelease_responses_do_not_signal_a_stable_update(self):
        self.respond("v2.5.0", error=QNetworkReply.NetworkError.HostNotFoundError)
        self.assertIsNone(self.checker.release_tag)
        self.assertIn("重试", self.checker.status)
        self.respond("v2.5.0-preview.1", prerelease=True)
        self.assertIsNone(self.checker.release_tag)

    def test_stop_aborts_the_pending_request(self):
        reply = Reply({})
        with patch.object(self.network.return_value, "get", return_value=reply):
            self.checker.check()
            self.checker.stop()
        self.assertTrue(reply.aborted)
        self.assertFalse(self.checker.checking)
