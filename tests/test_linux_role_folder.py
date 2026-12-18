"""Check resource folder focus and launching without opening a real file manager."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt, QUrl
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop import role_picker
from deskpet.rooms import dialog as room_dialog


class RoleFolderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.system = SimpleNamespace(platform="linux")
        self.enterContext(patch.object(role_picker, "sys", self.system))
        self.open_url = self.enterContext(patch.object(role_picker.QDesktopServices, "openUrl", return_value=True))
        self.directory = Path(self.enterContext(TemporaryDirectory())) / "资源 包" / "role-packs"
        self.enterContext(patch.object(role_picker, "pack_directory", return_value=self.directory))
        self.enterContext(patch.object(role_picker, "copied_archive", return_value=None))
        self.enterContext(patch.object(role_picker, "role_available", return_value=False))
        self.launches = []
        self.results = []

        def start(command, *, env, start_new_session, **kwargs):
            self.assertTrue(start_new_session)
            self.launches.append((command[0], command[1:], env))
            code = self.results.pop(0)
            if code is None:
                raise FileNotFoundError(command[0])
            return SimpleNamespace(poll=lambda: code)

        self.enterContext(patch.object(role_picker.subprocess, "Popen", start))

    def dispatch(self):
        for _ in range(2):
            for opener in self.app.findChildren(role_picker.LinuxDirectoryOpener):
                if opener.isActive():
                    opener.check()
            self.app.processEvents()

    def picker(self, flags=Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus):
        self.owner = QWidget(None, flags)
        self.addCleanup(self.owner.close)
        picker = role_picker.RolePicker("阿米娅", QRect(0, 0, 1280, 800), self.owner)
        self.addCleanup(picker.close)
        picker.show()
        self.app.processEvents()
        return picker

    def room(self, flags=Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus):
        self.enterContext(patch.object(room_dialog, "sys", self.system))
        self.enterContext(patch.object(room_dialog.role_assets, "pack_directory", return_value=self.directory))
        self.enterContext(patch.object(room_dialog.store, "data_directory", return_value=self.directory.parent.parent))
        self.owner = QWidget(None, flags)
        self.addCleanup(self.owner.close)
        dialog = room_dialog.RoomDialog(self.owner)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_xwayland_room_does_not_cover_file_manager(self):
        flags = Qt.Window | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.X11BypassWindowManagerHint
        room = self.room(flags)
        self.assertIsNone(room.windowHandle().transientParent())
        self.assertFalse(room.windowFlags() & (Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus |
                                               Qt.X11BypassWindowManagerHint))
        self.assertTrue(room.isModal())
        self.assertEqual(room.focusWidget(), room.search)
        self.results = [0]
        with patch.object(QApplication, "platformName", return_value="xcb"), patch.object(room, "lower") as lower:
            room.folder.click()
            self.assertIn(str(self.directory), room.message.text())
            self.dispatch()
        lower.assert_called_once()
        self.open_url.assert_not_called()
        self.assertTrue(self.directory.is_dir())
        self.assertIn(str(self.directory), room.message.text())
        self.assertTrue(room.message.textInteractionFlags() & Qt.TextSelectableByMouse)

    def test_wayland_room_keeps_normal_owner_and_copyable_path_on_failure(self):
        room = self.room(Qt.Window)
        self.assertIs(room.parentWidget(), self.owner)
        self.results = [0, 4, 1]
        with patch.object(QApplication, "platformName", return_value="wayland"), patch.object(room, "lower") as lower:
            room.folder.click()
            self.dispatch()
            self.assertIn("自动安装", room.message.text())
            room.folder.click()
            self.dispatch()
        lower.assert_not_called()
        self.assertIn("无法打开", room.message.text())
        self.assertIn(str(self.directory), room.message.text())
        self.assertTrue(room.message.textInteractionFlags() & Qt.TextSelectableByMouse)

    def test_room_ignores_late_launches_and_preserves_install_progress(self):
        room = self.room()
        self.results = [0, 0]
        with patch.object(QApplication, "platformName", return_value="xcb"), patch.object(room, "lower") as lower:
            with (patch.object(role_picker, "monotonic", return_value=1),
                  patch.object(room_dialog, "monotonic", return_value=20)):
                room.folder.click()
                self.dispatch()
            room.folder.click()
            room.offline_progress(2, 8)
            self.dispatch()
        lower.assert_not_called()
        self.assertIn("2/8", room.message.text())

    def test_windows_room_keeps_owner_and_native_opener(self):
        self.system.platform = "win32"
        room = self.room()
        self.assertIs(room.parentWidget(), self.owner)
        room.folder.click()
        self.open_url.assert_called_once_with(QUrl.fromLocalFile(str(self.directory)))
        self.assertEqual(self.launches, [])
        self.assertIn("自动安装", room.message.text())

    def test_xwayland_picker_does_not_inherit_the_unmanaged_pet(self):
        flags = Qt.Window | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.X11BypassWindowManagerHint
        picker = self.picker(flags)
        self.assertIsNone(picker.windowHandle().transientParent())
        self.assertFalse(picker.windowFlags() & (Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus |
                                                 Qt.X11BypassWindowManagerHint))
        self.assertTrue(picker.isModal())
        self.assertTrue(self.owner.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertEqual(picker.focusWidget(), picker.roles)
        self.results = [0]
        with patch.object(QApplication, "platformName", return_value="xcb"), patch.object(picker, "lower") as lower:
            picker.folder.click()
            self.dispatch()
        self.open_url.assert_not_called()
        self.assertTrue(self.directory.is_dir())
        self.assertIn(str(self.directory), picker.message.text())
        self.assertTrue(picker.message.textInteractionFlags() & Qt.TextSelectableByMouse)
        lower.assert_called_once()
        self.assertTrue(picker.isVisible())
        self.assertEqual(len(self.launches), 1)

    def test_wayland_keeps_normal_owner_and_avoids_unsupported_lower(self):
        picker = self.picker(Qt.Window)
        self.assertIs(picker.parentWidget(), self.owner)
        self.assertFalse(picker.windowFlags() & Qt.WindowStaysOnTopHint)
        self.results = [None, None]
        with patch.object(QApplication, "platformName", return_value="wayland"), patch.object(picker, "lower") as lower:
            picker.folder.click()
            self.dispatch()
        lower.assert_not_called()
        self.open_url.assert_called_once_with(QUrl.fromLocalFile(str(self.directory)))

    def test_frozen_launcher_restores_only_the_child_environment(self):
        self.system.frozen = True
        for original in ("/lib/system", None):
            with self.subTest(original=original):
                env = {"LD_LIBRARY_PATH": "/pet/_internal", "QT_PLUGIN_PATH": "/pet/_internal/plugins",
                       "QML2_IMPORT_PATH": "/pet/_internal/qml", "WAYLAND_DISPLAY": "wayland-0",
                       "DISPLAY": ":2", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/session"}
                if original:
                    env["LD_LIBRARY_PATH_ORIG"] = original
                self.results = [0]
                with patch.dict(os.environ, env, clear=True):
                    role_picker.LinuxDirectoryOpener(self.directory).launch()
                    self.dispatch()
                    self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/pet/_internal")
                program, args, child = self.launches.pop()
                self.assertEqual((program, args), ("xdg-open", [str(self.directory)]))
                self.assertEqual(child.get("LD_LIBRARY_PATH"), original)
                for key in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
                    self.assertNotIn(key, child)
                for key in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"):
                    self.assertEqual(child[key], env[key])
        self.open_url.assert_not_called()

    def test_gio_recovers_when_xdg_starts_but_exits_with_an_error(self):
        self.results = [4, 0]
        picker = self.picker()
        picker.folder.click()
        self.assertIn(str(self.directory), picker.message.text())
        self.dispatch()
        self.assertEqual([(name, args) for name, args, _ in self.launches],
                         [("xdg-open", [str(self.directory)]), ("gio", ["open", str(self.directory)])])
        self.assertIn("刷新资源", picker.message.text())
        self.open_url.assert_not_called()

    def test_nonzero_exit_keeps_the_path_without_repeating_the_failed_command_through_qt(self):
        self.results = [4, 1]
        picker = self.picker()
        picker.folder.click()
        self.dispatch()
        self.open_url.assert_not_called()
        self.assertIn("无法打开", picker.message.text())
        self.assertIn(str(self.directory), picker.message.text())

    def test_delayed_opener_does_not_lower_the_picker_after_return_or_replace_new_messages(self):
        self.results = [0, 0]
        picker = self.picker()
        with patch.object(QApplication, "platformName", return_value="xcb"), patch.object(picker, "lower") as lower:
            with patch.object(role_picker, "monotonic", side_effect=[1, 20]):
                picker.folder.click()
                self.dispatch()
            picker.folder.click()
            picker.show_message("正在准备资源包…")
            self.dispatch()
        lower.assert_not_called()
        self.assertEqual(picker.message.text(), "正在准备资源包…")

    def test_no_launcher_keeps_picker_in_front_with_copyable_path(self):
        self.system.frozen = True
        self.open_url.return_value = False
        self.results = [None, None]
        picker = self.picker()
        with patch.object(QApplication, "platformName", return_value="xcb"), patch.object(picker, "lower") as lower:
            picker.folder.click()
            self.dispatch()
        lower.assert_not_called()
        self.open_url.assert_called_once()
        self.assertEqual([name for name, _, _ in self.launches], ["xdg-open", "gio"])
        self.assertIn("无法打开", picker.message.text())
        self.assertIn(str(self.directory), picker.message.text())

    def test_directory_creation_failure_does_not_launch_anything(self):
        self.directory.parent.write_text("not a directory")
        picker = self.picker()
        picker.folder.click()
        self.open_url.assert_not_called()
        self.assertEqual(self.launches, [])
        self.assertIn("无法创建", picker.message.text())

    def test_windows_keeps_its_existing_owner_and_native_opener(self):
        self.system.platform = "win32"
        self.system.frozen = True
        picker = self.picker()
        self.assertIs(picker.parentWidget(), self.owner)
        self.assertTrue(picker.windowFlags() & Qt.WindowStaysOnTopHint)
        picker.folder.click()
        self.open_url.assert_called_once()
        self.assertEqual(self.launches, [])
