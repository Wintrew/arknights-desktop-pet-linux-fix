import threading
import time
import unittest
import ctypes as ct
import os
import sys
from unittest.mock import Mock, patch

from PySide6.QtCore import QRect, Qt

from deskpet.desktop.window_edges import HostLayer, WindowEdge, _win_order, _on_screen, _WindowCache, _windows_windows


class WindowEdgesTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "macOS window APIs")
    def test_window_apis_reuse_loaded_rig_without_checking_build_inputs(self):
        """首次靠近窗沿和落座不应重新检查或编译已载入的原生库。"""
        from deskpet.animation.rig import load_library
        from deskpet.desktop.window_edges import _mac_layer_api, _mac_reader
        api = load_library()
        _mac_reader.cache_clear()
        _mac_layer_api.cache_clear()
        with patch("deskpet.animation.rig.library_path", side_effect=AssertionError("rebuild")):
            self.assertIs(_mac_reader(), api.pet_visible_windows)
            self.assertIs(_mac_layer_api(), api)

    def test_win32_omits_hidden_shell_and_own_windows_but_keeps_tool_occluders(self):
        """验证 Windows 窗口枚举过滤隐藏窗体、桌面外壳和自身窗体，并保留可遮挡的工具窗。"""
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
            """为模拟的 Win32 句柄填充窗口类名。"""
            buffer.value = "WorkerW" if h == shell else "AppWindow"
            return len(buffer.value)
        user.GetClassNameW.side_effect = name
        user.GetWindowLongW.side_effect = lambda h, style: 0x80 if h == tool else 0
        user.GetWindow.return_value = 0
        def dwm(h, attr, out, size):
            """为模拟的 DWM 查询返回遮蔽状态或完整窗口矩形。"""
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
        """验证桌宠可置于遮挡宿主的窗口后面且不抢焦点。"""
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

    def test_win32_perch_orders_visible_canvas_even_if_input_is_already_in_place(self):
        """输入窗已贴住宿主时，也要将置顶的 GPU 窗口移到遮挡窗后面。"""
        api = Mock()
        host, owner, canvas, cover = range(2**32+1, 2**32+5)
        widget = Mock()
        widget.winId.return_value = owner
        widget.gpu_display.window.winId.return_value = canvas
        api.user32.GetWindowLongW.side_effect = lambda h, unused: 8 if h == canvas else 0
        api.user32.GetWindow.side_effect = lambda h, unused: {host: owner, owner: cover}[h]
        layer = HostLayer()
        with (patch("deskpet.desktop.window_edges.QGuiApplication.platformName", return_value="windows"),
              patch.object(ct, "windll", api, create=True)):
            layer.sync(widget, host)
            layer.sync(widget, 0)
        moves = [call.args for call in api.user32.SetWindowPos.call_args_list]
        self.assertEqual([args[:2] for args in moves],
                         [(canvas, -2), (canvas, cover), (owner, -1), (canvas, -1)])
        self.assertTrue(all(args[-1] & 0x10 for args in moves))  # SWP_NOACTIVATE

    def test_win32_perch_skips_hidden_and_inactive_canvases_and_uses_recreated_handle(self):
        layer = HostLayer()
        widget = Mock()
        widget.winId.return_value = 12
        display = widget.gpu_display
        with (patch("deskpet.desktop.window_edges.QGuiApplication.platformName", return_value="windows"),
              patch("deskpet.desktop.window_edges._win_order") as order):
            display.window.isVisible.return_value = False
            layer.sync(widget, 11)
            display.window.isVisible.return_value = True
            display.available = False
            layer.sync(widget, 11)
            display.window.winId.assert_not_called()
            display.available = True
            display.window.winId.side_effect = (13, 14)
            layer.sync(widget, 11)
            layer.sync(widget, 11)
            widget.gpu_display = None
            layer.sync(widget, 0)
        self.assertEqual([call.args for call in order.call_args_list],
                         [(12, 11), (12, 11), (12, 11), (13, 12), (12, 11), (14, 12), (12, 0)])

    def test_x11_uses_an_unmanaged_sibling_only_while_attached(self):
        """验证 X11 桌宠只在附着宿主时临时切换到同层的非托管窗口。"""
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
        """验证混合缩放转换保留窗口完整坐标，不在下方屏幕产生虚假窗沿。"""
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
        """验证并发窗口读取共享查询，慢查询不会卡住交互释放。"""
        cache = _WindowCache()
        started, ready = threading.Event(), threading.Event()
        expected = [WindowEdge(73, QRect(10, 45, 200, 100))]
        def reader():
            """等待测试放行后返回模拟的窗口列表。"""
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
