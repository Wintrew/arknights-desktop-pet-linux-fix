import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from pet import Amiya, configure_linux_display, pet_window_flags, visible_region
from deskpet.network.roaming_ui import RoamingDesktop


class LinuxDesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_display_backend_selection(self):
        for original, expected in (
            ({"DISPLAY": ":0"}, "xcb"),
            ({"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0"}, "xcb"),
            ({"DISPLAY": ":1", "QT_QPA_PLATFORM": "wayland"}, "wayland"),
            ({"QT_QPA_PLATFORM": "offscreen"}, "offscreen"),
            ({"WAYLAND_DISPLAY": "wayland-1"}, "wayland"),
            ({"WAYLAND_SOCKET": "5"}, "wayland"),
        ):
            with self.subTest(original=original):
                env = original.copy()
                configure_linux_display(env)
                self.assertEqual(env.get("QT_QPA_PLATFORM"), expected)
        env = {}
        configure_linux_display(env, check_assets=True)
        self.assertEqual(env["QT_QPA_PLATFORM"], "offscreen")
        with self.assertRaisesRegex(SystemExit, "图形桌面"):
            configure_linux_display({})

    def test_mask_keeps_antialiasing_and_passes_through_clear_pixels(self):
        image = QImage(5, 1, QImage.Format_ARGB32_Premultiplied)
        for x, alpha in enumerate((0, 1, 33, 127, 255)):
            image.setPixel(x, 0, alpha << 24)
        mask = visible_region(image)
        self.assertEqual([mask.contains(QPoint(x, 0)) for x in range(5)], [False, True, True, True, True])

    def test_xwayland_uses_a_positionable_unmanaged_window(self):
        with (patch("pet.sys", SimpleNamespace(platform="linux")),
              patch("pet.QApplication.platformName", return_value="xcb"),
              patch.dict(os.environ, {"DISPLAY": ":1"}, clear=True)):
            self.assertEqual(pet_window_flags() & Qt.WindowType_Mask, Qt.Tool)
            os.environ["WAYLAND_DISPLAY"] = "wayland-0"
            flags = pet_window_flags()
            self.assertEqual(flags & Qt.WindowType_Mask, Qt.Window)
            self.assertTrue(flags & Qt.X11BypassWindowManagerHint)
            self.assertTrue(flags & Qt.WindowStaysOnTopHint)

    def test_crossing_mask_moves_with_the_pet_at_the_edge(self):
        pet = Amiya()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.native_shape = True
        pet.mode, pet.facing = "enter", 1
        pet.root.setX(pet.display.availableGeometry().left() + 30)
        pet.draw_crossing()
        first = pet.mask()
        self.assertFalse(first.isEmpty())
        pet.root.setX(pet.root.x() + 60)
        pet.draw_crossing()
        # Extra parts of the sprite become visible as it enters the viewport.
        # Qt can split identical coverage into different rectangle runs.
        overlap = pet.mask().translated(-60, 0).intersected(pet.rect())
        self.assertTrue(overlap.xored(first).isEmpty())
        self.assertEqual(pet.mask(), visible_region(pet.frame, pet.size()))
        pet.root.setX(pet.display.availableGeometry().left() - pet.width())
        pet.draw_crossing()
        self.assertFalse(pet.mask().isEmpty())
        self.assertTrue(pet.mask().intersected(pet.rect()).isEmpty())

    def test_recall_without_tray_and_when_tray_disappears(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "test.ini"), QSettings.IniFormat)
            with patch("pet.QSettings", return_value=settings):
                home = Amiya()
            with patch("deskpet.network.roaming_ui.sys", SimpleNamespace(platform="linux")):
                desktop = RoamingDesktop(home)
            self.addCleanup(desktop.close)
            self.addCleanup(home.hide)
            with patch("deskpet.network.roaming_ui.QSystemTrayIcon.isSystemTrayAvailable") as tray:
                for close in (True, False):
                    visiting = Mock(offer={"direction": 1})
                    visiting.close.side_effect = lambda: desktop.net.ended(visiting)
                    desktop.net.active = visiting
                    tray.return_value = True
                    desktop.away_changed(True)
                    self.assertTrue(desktop.tray_watch.isActive())
                    self.assertTrue(desktop.recall_button.isHidden())
                    tray.return_value = False
                    desktop.sync_recall_button()
                    self.assertTrue(desktop.recall_button.isVisible())
                    self.assertEqual(desktop.recall_button.windowType(), Qt.Window)
                    tray.return_value = True
                    desktop.sync_recall_button()
                    self.assertTrue(desktop.recall_button.isHidden())
                    tray.return_value = False
                    desktop.sync_recall_button()
                    if close:
                        desktop.recall_button.close()
                    else:
                        desktop.recall_button.click()
                    visiting.close.assert_called_once()
                    self.assertIsNone(desktop.net.active)
                    self.assertTrue(desktop.recall_button.isHidden())
                    self.assertFalse(desktop.tray_watch.isActive())
                    self.assertTrue(home.isVisible())
