import threading
import time
import unittest
import ctypes as ct
import os
from unittest.mock import Mock, patch

from PySide6.QtCore import QRect, Qt

from deskpet.desktop.window_edges import HostLayer, WindowEdge, _win_order, _on_screen, _WindowCache, _windows_windows


class WindowEdgesTest(unittest.TestCase):
    def test_win32_omits_hidden_shell_and_own_windows_but_keeps_tool_occluders(self):
        api = Mock()
        user = api.user32
        # 64-bit HWND values must survive EnumWindows and the DWM APIs.
        handles = list(range(2**32 + 1, 2**32 + 8))
        normal, tool, own, cloaked, minimized, hidden, shell = handles
        user.EnumWindows.side_effect = lambda visit, unused: all(visit(h, 0) for h in handles)
        user.IsWindowVisible.side_effect = lambda h: h != hidden
        user.IsIconic.side_effect = lambda h: h == minimized
        user.GetWindowThreadProcessId.side_effect = lambda h, out: setattr(out._obj, "value", os.getpid() if h == own else 1)
        def name(h, buffer, size):
            buffer.value = "WorkerW" if h == shell else "AppWindow"
            return len(buffer.value)
        user.GetClassNameW.side_effect = name
        user.GetWindowLongW.side_effect = lambda h, style: 0x80 if h == tool else 0
        user.GetWindow.return_value = 0
        def dwm(h, attr, out, size):
            if attr == 14:
                out._obj.value = int(h == cloaked)
            else:
                rect = out._obj
                rect.left, rect.top, rect.right, rect.bottom = 16, 24, 416, 284
            return 0
        api.dwmapi.DwmGetWindowAttribute.side_effect = dwm
        with (patch.object(ct, "windll", api, create=True),
              patch.object(ct, "WINFUNCTYPE", return_value=lambda fn: fn, create=True)):
            self.assertEqual(_windows_windows(), [WindowEdge(normal, QRect(16, 24, 400, 260)),
                                                  WindowEdge(tool, QRect(16, 24, 400, 260), False)])

    def test_win32_orders_below_the_window_covering_the_host_without_focus(self):
        api = Mock()
        user = api.user32
        pet, host, foreground = range(2**32 + 3, 2**32 + 6)
        user.GetWindowLongW.side_effect = lambda h, unused: 8 if h == pet else 0
        user.GetWindow.return_value = foreground
        with patch.object(ct, "windll", api, create=True):
            _win_order(pet, host)
            self.assertEqual([args.args[1] for args in user.SetWindowPos.call_args_list],
                             [-2, foreground])
            self.assertTrue(all(args.args[-1] & 0x10 for args in user.SetWindowPos.call_args_list))
            _win_order(pet, 0)
            self.assertEqual(user.SetWindowPos.call_args.args[1], -1)

    def test_x11_uses_an_unmanaged_sibling_only_while_attached(self):
        for already_bypass in (False, True):
            with self.subTest(bypass=already_bypass):
                widget = Mock()
                widget.windowFlags.return_value = Qt.X11BypassWindowManagerHint if already_bypass else Qt.Tool
                widget.isVisible.return_value = True
                widget.winId.return_value = 72
                layer = HostLayer()
                with (patch("deskpet.desktop.window_edges.QGuiApplication.platformName", return_value="xcb"),
                      patch("deskpet.desktop.window_edges._x11_order") as order):
                    layer.sync(widget, 18)
                    layer.sync(widget, 18)
                    layer.sync(widget, 0)
                self.assertEqual([c.args[1] for c in widget.setWindowFlag.call_args_list],
                                 [] if already_bypass else [True, False])
                self.assertEqual([c.args for c in order.call_args_list],
                                 [(72, 18), (72, 18)] + ([(72, 0)] if already_bypass else []))

    def test_mixed_dpi_keeps_full_coordinates_and_no_false_top_on_lower_screen(self):
        upper, lower = Mock(), Mock()
        upper.geometry.return_value = QRect(0, -900, 1600, 900)
        lower.geometry.return_value = QRect(0, 0, 1280, 720)
        displays = [(upper, QRect(0, -900, 1600, 900)), (lower, QRect(0, 0, 2560, 1440))]
        windows = [WindowEdge(21, QRect(210, -200, 800, 650), False),
                   WindowEdge(48, QRect(500, 600, 1000, 400))]
        self.assertEqual(_on_screen(windows, displays, lower),
                         [WindowEdge(21, QRect(105, -100, 400, 325), False),
                          WindowEdge(48, QRect(250, 300, 500, 200))])
        self.assertEqual(_on_screen(windows, displays, upper), windows[:1])
        self.assertEqual(_on_screen(windows, displays, None)[0], windows[0])

    def test_pending_request_is_shared_and_a_slow_query_does_not_hold_release(self):
        cache = _WindowCache()
        started, ready = threading.Event(), threading.Event()
        expected = [WindowEdge(73, QRect(10, 45, 200, 100))]
        def reader():
            started.set()
            ready.wait(5)
            return expected
        try:
            self.assertEqual(cache.get(reader, False), [])
            self.assertTrue(started.wait(1))
            start = time.monotonic()
            self.assertEqual(cache.get(lambda: self.fail("duplicate lookup"), True), [])
            self.assertLess(time.monotonic()-start, .5)
        finally:
            ready.set()
        self.assertEqual(cache.get(reader, True), expected)
        self.assertEqual(cache.get(None, False), expected)
        # A window can close between the last drag frame and mouse-up.
        self.assertEqual(cache.get(lambda: [], True), [])
