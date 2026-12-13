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

from deskpet.desktop.updates import CHECK_INTERVAL_MS, LATEST_RELEASE_API, ReleaseChecker, version_key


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
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "packaging").mkdir()
        (root / "packaging/VERSION").write_text("2.4.0\n", encoding="ascii")
        self.settings = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        with patch("deskpet.desktop.updates.ROOT", root):
            self.checker = ReleaseChecker(self.settings, self.app)
        self.addCleanup(self.checker.deleteLater)
        self.addCleanup(self.checker.stop)

    def respond(self, tag, *, error=QNetworkReply.NetworkError.NoError, prerelease=False):
        # Only the version tag should affect the destination, even if other URLs are present.
        reply = Reply(dict(tag_name=tag, draft=False, prerelease=prerelease,
                           html_url="https://example.invalid/asset.zip"), error)
        with patch.object(self.checker._network, "get", return_value=reply) as request:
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
            with patch.object(self.checker._network, "get", return_value=reply):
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
        with patch.object(self.checker._network, "get", return_value=reply):
            self.checker.check()
            self.checker.stop()
        self.assertTrue(reply.aborted)
        self.assertFalse(self.checker.checking)
