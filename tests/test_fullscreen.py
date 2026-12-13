"""Fullscreen detection, without changing any windows on the user's desktop."""
import ctypes as ct
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QRect

from deskpet.desktop import fullscreen
from deskpet.desktop.window_edges import WindowEdge


def screen(geometry, ratio=1.):
    result = Mock()
    result.geometry.return_value = geometry
    result.devicePixelRatio.return_value = ratio
    return result


class FullscreenTest(unittest.TestCase):
    def setUp(self):
        self.left = screen(QRect(-1920, 0, 1280, 720), 1.5)
        self.right = screen(QRect(0, 0, 1920, 1080))
        app = self.enterContext(patch.object(fullscreen, "QGuiApplication"))
        self.app = app.instance.return_value
        self.app.screens.return_value = (self.left, self.right)
        self.app.platformName.return_value = "windows"

    def windows(self):
        api = Mock()
        self.enterContext(patch.object(ct, "windll", api, create=True))
        user = api.user32
        user.GetForegroundWindow.return_value = 2**32+7
        user.IsWindowVisible.return_value = True
        user.IsIconic.return_value = False
        user.GetWindowLongW.return_value = 0x80000000  # WS_POPUP
        self.owner, self.name, self.cloaked = os.getpid()+1, "App", False
        self.rect = QRect(-1920, 0, 1920, 1080)

        def name(hwnd, text, size):
            text.value = self.name
            return len(self.name)

        def cloak(hwnd, attr, value, size):
            value._obj.value = self.cloaked
            return 0

        def client(hwnd, rect):
            rect._obj.right, rect._obj.bottom = self.rect.width(), self.rect.height()
            return True

        def origin(hwnd, point):
            point._obj.x, point._obj.y = self.rect.x(), self.rect.y()
            return True

        user.GetClassNameW.side_effect = name
        user.GetWindowThreadProcessId.side_effect = lambda hwnd, pid: setattr(pid._obj, "value", self.owner)
        api.dwmapi.DwmGetWindowAttribute.side_effect = cloak
        user.GetClientRect.side_effect = client
        user.ClientToScreen.side_effect = origin
        return user

    def test_client_area_must_fill_a_display_even_with_mixed_dpi(self):
        user = self.windows()
        self.assertEqual(fullscreen.fullscreen_screens(), (self.left,))
        self.assertEqual(user.GetClientRect.call_args.args[0], 2**32+7)
        self.rect = QRect(0, 0, 1920, 1040)  # taskbar
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.rect = QRect(0, 35, 1920, 1045)  # title bar
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.rect = QRect(-100, -100, 2200, 1300)
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.rect = QRect(0, 0, 1920, 1080)
        self.assertEqual(fullscreen.fullscreen_screens(), (self.right,))
        user.GetWindowLongW.return_value = 0x01C00000  # captioned maximized window
        self.assertEqual(fullscreen.fullscreen_screens(), ())

    def test_shell_pets_and_inactive_windows_cannot_trigger_hiding(self):
        user = self.windows()
        for self.name in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "#32768"):
            self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.name = "App"
        self.cloaked = True
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.cloaked = False
        self.owner = os.getpid()
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.owner += 1
        user.IsIconic.return_value = True
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        user.IsIconic.return_value = False
        user.IsWindowVisible.return_value = False
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        user.GetClientRect.assert_not_called()

    def test_rounding_and_multi_display_fullscreen(self):
        self.left = screen(QRect(-1920, 0, 1536, 863), 1.25)
        self.app.screens.return_value = (self.left, self.right)
        with patch.object(fullscreen, "_windows_foreground", return_value=QRect(-1920, 0, 1920, 1080)):
            self.assertEqual(fullscreen.fullscreen_screens(), (self.left,))
        with patch.object(fullscreen, "_windows_foreground", return_value=QRect(-1920, 0, 3840, 1080)):
            self.assertEqual(fullscreen.fullscreen_screens(), (self.left, self.right))

    def test_mac_uses_points_and_checks_the_top_normal_window_on_each_screen(self):
        self.app.platformName.return_value = "cocoa"
        windows = [WindowEdge(1, QRect(0, 0, 1920, 24), False),
                   WindowEdge(2, QRect(10, 10, 300, 240)),
                   WindowEdge(3, self.left.geometry()), WindowEdge(4, self.right.geometry())]
        with patch.object(fullscreen, "visible_windows", return_value=windows):
            self.assertEqual(fullscreen.fullscreen_screens(), (self.left,))

    def test_x11_needs_the_active_clients_fullscreen_state(self):
        self.app.platformName.return_value = "xcb"
        xlib = SimpleNamespace(X=SimpleNamespace(AnyPropertyType=0, IsViewable=2), error=Mock())
        self.enterContext(patch.dict(sys.modules, Xlib=xlib))
        display = self.enterContext(patch.object(fullscreen, "_layer_display")).return_value
        display.intern_atom.side_effect = lambda name: name
        root = display.screen().root
        root.get_full_property.return_value = SimpleNamespace(format=32, value=[94])
        root.translate_coords.return_value = SimpleNamespace(x=0, y=0)
        window = display.create_resource_object.return_value
        window.get_geometry.return_value = SimpleNamespace(width=1920, height=1080)
        window.get_attributes.return_value.map_state = 2
        states = ["_NET_WM_STATE_MAXIMIZED_VERT"]
        window.get_full_property.side_effect = lambda key, unused: SimpleNamespace(
            format=32, value=states if key == "_NET_WM_STATE" else [os.getpid()+1])
        self.assertEqual(fullscreen.fullscreen_screens(), ())
        states.append("_NET_WM_STATE_FULLSCREEN")
        self.assertEqual(fullscreen.fullscreen_screens(), (self.right,))
        states.append("_NET_WM_STATE_HIDDEN")
        self.assertEqual(fullscreen.fullscreen_screens(), ())

    def test_unavailable_backend_and_read_failure_leave_the_pet_alone(self):
        with patch.object(fullscreen, "_windows_foreground", side_effect=OSError):
            self.assertEqual(fullscreen.fullscreen_screens(), ())
        self.app.platformName.return_value = "offscreen"
        self.assertEqual(fullscreen.fullscreen_screens(), ())
