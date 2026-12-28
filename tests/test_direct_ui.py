"""Exercise the IPv6 dialog without opening a socket or using the real clipboard."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import QApplication

from deskpet.desktop.settings import SettingsDialog
from deskpet.network.direct_ui import DirectDialog


class FakeSession(QObject):
    notice = Signal(str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.create = Mock()
        self.join = Mock()
        self.send_text = Mock()
        self.send_file = Mock()
        self.answer = Mock()
        self.stop = Mock()


class DirectDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.factory = self.enterContext(patch("deskpet.network.direct_ui.DirectSession", side_effect=FakeSession))
        self.dialog = DirectDialog()
        self.addCleanup(self.dialog.close)
        self.dialog.show()

    def connect_peer(self):
        self.dialog.code.setText("  FRIEND  ")
        self.dialog.code.returnPressed.emit()
        session = self.dialog.session
        session.join.assert_called_once_with("FRIEND")
        session.notice.emit("connected", "desktop-1")
        return session

    def test_settings_can_close_and_reopen_with_lan_off(self):
        home = QObject()
        home.rendered_frame_count = 0
        home.display = self.app.primaryScreen()
        desk = home.desktop = SimpleNamespace(
            updates=Mock(), net=SimpleNamespace(identity=None, name="测试"), files=Mock())
        for method in ("general_page", "support_page", "refresh"):
            self.enterContext(patch.object(SettingsDialog, method))
        settings = SettingsDialog(home, {})
        settings.direct.click()
        direct = desk.direct_dialog
        self.addCleanup(lambda: desk.direct_dialog and desk.direct_dialog.close())
        self.factory.assert_not_called()
        self.assertFalse(direct.isModal())
        direct.create.click()
        session = direct.session
        settings.close()
        settings.deleteLater()
        self.assertTrue(direct.isVisible())
        reopened = SettingsDialog(home, {})
        self.addCleanup(reopened.deleteLater)
        reopened.direct.click()
        self.assertIs(desk.direct_dialog, direct)
        session.stop.assert_not_called()
        direct.reject()
        self.assertIsNone(desk.direct_dialog)
        session.stop.assert_called_once()
        reopened.direct.click()
        self.assertIsNot(desk.direct_dialog, direct)
        self.assertIsNone(desk.direct_dialog.session)

    def test_create_copy_and_disconnect(self):
        dialog = self.dialog
        self.assertFalse(dialog.send.isEnabled())
        self.assertFalse(dialog.join.isEnabled())
        self.factory.assert_not_called()
        dialog.create.click()
        session = dialog.session
        session.create.assert_called_once()
        session.notice.emit("code", "SAMPLE")
        self.assertIn("5 分钟", dialog.status.text())
        with patch("deskpet.network.direct_ui.QApplication.clipboard") as clipboard:
            dialog.copy.click()
            clipboard().setText.assert_called_once_with("SAMPLE")
        session.notice.emit("connected", "desk")
        self.assertFalse(dialog.copy.isVisible())
        self.assertEqual(dialog.code.text(), "")
        dialog.end.click()
        session.stop.assert_called_once()
        self.assertFalse(dialog.file.isEnabled())
        self.assertTrue(dialog.create.isVisible())
        self.connect_peer()
        session.notice.emit("closed", "过期事件")
        self.assertTrue(dialog.send.isEnabled())

    def test_invalid_code_can_be_corrected(self):
        def refuse(parent):
            session = FakeSession(parent)
            session.join.side_effect = ValueError("邀请码无效")
            return session

        self.factory.side_effect = refuse
        self.dialog.code.setText("typo")
        self.dialog.join.click()
        self.assertIsNone(self.dialog.session)
        self.assertEqual(self.dialog.status.text(), "邀请码无效")
        self.assertEqual(self.dialog.code.text(), "typo")
        self.assertTrue(self.dialog.join.isEnabled())
        self.assertTrue(self.dialog.create.isVisible())

    def test_text_is_plain_and_session_local(self):
        session = self.connect_peer()
        dialog = self.dialog
        session.notice.emit("status", "<b>hello</b>")
        self.assertEqual(dialog.status.textFormat(), Qt.PlainText)
        session.notice.emit("message", "<img src='abc'>")
        self.assertIn("<img src='abc'>", dialog.log.toPlainText())
        dialog.message.setText("你好")
        dialog.message.returnPressed.emit()
        session.send_text.assert_called_once_with("你好")
        self.assertEqual(dialog.message.text(), "")
        session.notice.emit("sent", "你好")
        self.assertIn("我　你好", dialog.log.toPlainText())
        session.send_text.side_effect = ValueError("消息过长")
        dialog.message.setText("草稿")
        dialog.send.click()
        self.assertEqual(dialog.status.text(), "消息过长")
        self.assertEqual(dialog.message.text(), "草稿")
        session.notice.emit("closed", "好友离线")
        self.assertEqual(dialog.status.text(), "好友离线")
        self.assertFalse(dialog.send.isEnabled())
        self.connect_peer()
        self.assertNotIn("你好", dialog.log.toPlainText())
        self.assertEqual(dialog.message.text(), "")

    def test_file_requires_explicit_consent_and_destination(self):
        session = self.connect_peer()
        dialog = self.dialog
        with patch("deskpet.network.direct_ui.QFileDialog.getOpenFileName", return_value=("demo.png", "")):
            dialog.file.click()
        session.send_file.assert_called_once_with("demo.png")
        session.notice.emit("busy", True)
        self.assertFalse(dialog.file.isEnabled())
        self.assertTrue(dialog.send.isEnabled())
        session.notice.emit("progress", (25, 50))
        self.assertEqual(dialog.progress.value(), 50)
        session.notice.emit("busy", False)
        self.assertFalse(dialog.progress.isVisible())
        session.notice.emit("offer", ("好友.txt", 125))
        self.assertTrue(dialog.offer.isVisible())
        self.assertEqual(dialog.filename.textFormat(), Qt.PlainText)
        self.assertIn("好友.txt", dialog.filename.text())
        self.assertIn("125", dialog.filename.text())
        session.answer.assert_not_called()
        with patch("deskpet.network.direct_ui.QFileDialog.getExistingDirectory") as choose:
            dialog.decline.click()
            choose.assert_not_called()
            session.answer.assert_called_once_with(False, "")
            for directory in ("", "/destination"):
                session.notice.emit("offer", ("好友.txt", 125))
                choose.return_value = directory
                dialog.accept_file.click()
                session.answer.assert_called_with(bool(directory), directory)
        session.notice.emit("received", "/destination/好友.txt")
        self.assertIn("/destination/好友.txt", dialog.log.toPlainText())

    def test_file_picker_cannot_accept_a_replacement_offer(self):
        session = self.connect_peer()
        session.notice.emit("offer", ("文件.txt", 3))

        def replace(*args):
            session.notice.emit("busy", False)
            session.notice.emit("offer", ("文件.txt", 3))
            return "/destination"

        with patch("deskpet.network.direct_ui.QFileDialog.getExistingDirectory", side_effect=replace):
            self.dialog.accept_file.click()
        session.answer.assert_not_called()
        self.dialog.close()
        session.stop.assert_called_once()

    def test_long_filename_keeps_consent_controls_in_view(self):
        session = self.connect_peer()
        name = "long" * 48 + ".txt"
        session.notice.emit("status", f"正在接收 {name}")
        session.notice.emit("offer", (name, 512))
        self.app.processEvents()
        self.assertLessEqual(self.dialog.width(), 600)
        self.assertTrue(self.dialog.accept_file.isVisible())
        self.assertTrue(self.dialog.filename.text().endswith(".txt"))
