"""Frames of other apps, front to back, in the pet's Qt desktop coordinates."""
import ctypes as ct
from functools import lru_cache
import os
import sys
from threading import Condition, Thread
import time
from typing import NamedTuple

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QGuiApplication


class WindowEdge(NamedTuple):
    id: int
    rect: QRect
    seatable: bool = True


def linux_session(env=None):
    """返回当前 Linux 图形会话类型：x11、wayland 或空字符串。"""
    env = os.environ if env is None else env
    kind = (env.get("XDG_SESSION_TYPE") or "").lower()
    if kind in ("x11", "wayland"):
        return kind
    if env.get("WAYLAND_DISPLAY") or env.get("WAYLAND_SOCKET"):
        return "wayland"
    if env.get("DISPLAY"):
        return "x11"
    return ""


def x11_bypasses_window_manager():
    """XWayland 下需要精确位置和层级的浮层改为非托管窗口。"""
    return (sys.platform.startswith("linux") and QGuiApplication.platformName() == "xcb"
            and linux_session() == "wayland")


class _MacWindow(ct.Structure):
    _fields_ = [("id", ct.c_uint32), ("x", ct.c_int), ("y", ct.c_int),
                ("width", ct.c_int), ("height", ct.c_int), ("seatable", ct.c_int)]


@lru_cache(maxsize=1)
def _mac_reader():
    """绑定原生的 macOS 窗口列表读取接口。"""
    from deskpet.animation.rig import load_library
    read = load_library().pet_visible_windows
    read.argtypes = [ct.POINTER(_MacWindow), ct.c_int]
    read.restype = ct.c_int
    return read


def _mac_windows():
    """读取 macOS 的原生可见窗口及其可坐判定。"""
    read = _mac_reader()
    buffer = (_MacWindow * 128)()
    count = read(buffer, len(buffer))
    if count > len(buffer):
        buffer = (_MacWindow * count)()
        count = read(buffer, len(buffer))
    return [WindowEdge(w.id, QRect(w.x, w.y, w.width, w.height), bool(w.seatable))
            for w in buffer[:count]]


def _windows_windows():
    """枚举 Windows 上可以作为窗沿候选的窗口。"""
    from ctypes import wintypes as wt
    user = ct.windll.user32
    dwm = ct.windll.dwmapi
    proc = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user.EnumWindows.argtypes = [proc, wt.LPARAM]
    user.IsWindowVisible.argtypes = user.IsIconic.argtypes = [wt.HWND]
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
    user.GetWindow.argtypes = [wt.HWND, wt.UINT]
    user.GetWindow.restype = wt.HWND
    user.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    dwm.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
    pid = wt.DWORD()
    name = ct.create_unicode_buffer(256)
    result = []

    @proc
    def visit(handle, unused):
        """收集符合可见性、窗口样式和进程过滤条件的 Win32 窗口。"""
        if not user.IsWindowVisible(handle) or user.IsIconic(handle):
            return True
        user.GetWindowThreadProcessId(handle, ct.byref(pid))
        if pid.value == os.getpid():
            return True
        cloak = wt.DWORD()
        if dwm.DwmGetWindowAttribute(handle, 14, ct.byref(cloak), ct.sizeof(cloak)) == 0 and cloak.value:
            return True  # DWMWA_CLOAKED also covers inactive virtual desktops.
        frame = wt.RECT()
        if dwm.DwmGetWindowAttribute(handle, 9, ct.byref(frame), ct.sizeof(frame)) != 0:
            if not user.GetWindowRect(handle, ct.byref(frame)):
                return True
        if not user.GetClassNameW(handle, name, len(name)) or name.value in ("WorkerW", "Progman"):
            return True
        style = user.GetWindowLongW(handle, -20)  # GWL_EXSTYLE
        # Shell surfaces, owned popups, tool windows and no-activate windows
        # still occlude normal windows that appear below them in Z order.
        normal = (not style & (0x80 | 0x08000000) and not user.GetWindow(handle, 4)
                  and name.value not in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "#32768"))
        rect = QRect(frame.left, frame.top, frame.right - frame.left, frame.bottom - frame.top)
        if not rect.isEmpty():
            result.append(WindowEdge(handle, rect, normal))
        return True

    user.EnumWindows(visit, 0)
    return result


@lru_cache(maxsize=1)
def _x11_connection():
    """打开 X11 连接并准备枚举窗口所需的 EWMH 属性。"""
    from Xlib.display import Display
    display = Display()
    names = ("_NET_CLIENT_LIST_STACKING", "_NET_CURRENT_DESKTOP", "_NET_WM_DESKTOP",
             "_NET_WM_PID", "_NET_FRAME_EXTENTS", "_GTK_FRAME_EXTENTS", "_NET_WM_STATE",
             "_NET_WM_STATE_HIDDEN", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_NORMAL",
             "_NET_WM_WINDOW_TYPE_DESKTOP")
    return display, {name: display.intern_atom(name) for name in names}


def _x11_windows():
    """按堆叠顺序读取 X11 或 XWayland 暴露的应用窗体。"""
    from Xlib import X, error
    try:
        display, atoms = _x11_connection()
        root = display.screen().root

        def prop(window, name):
            """读取窗口的 32 位 X11 属性，缺失时返回空序列。"""
            item = window.get_full_property(atoms[name], X.AnyPropertyType)
            return item.value if item and item.format == 32 else ()

        result = []
        current = prop(root, "_NET_CURRENT_DESKTOP")
        for wid in reversed(prop(root, "_NET_CLIENT_LIST_STACKING")):
            window = display.create_resource_object("window", wid)
            # Clients can exit between the stacking query and any geometry query.
            try:
                owner = prop(window, "_NET_WM_PID")
                if owner and owner[0] == os.getpid():
                    continue
                if window.get_attributes().map_state != X.IsViewable:
                    continue
                if atoms["_NET_WM_STATE_HIDDEN"] in prop(window, "_NET_WM_STATE"):
                    continue
                workspace = prop(window, "_NET_WM_DESKTOP")
                if current and workspace and workspace[0] not in (current[0], 0xffffffff):
                    continue
                kinds = prop(window, "_NET_WM_WINDOW_TYPE")
                kind = kinds[0] if len(kinds) else atoms["_NET_WM_WINDOW_TYPE_NORMAL"]
                if kind == atoms["_NET_WM_WINDOW_TYPE_DESKTOP"]:
                    continue
                normal = kind == atoms["_NET_WM_WINDOW_TYPE_NORMAL"]
                if normal and not len(kinds):
                    normal = window.get_wm_transient_for() is None
                geometry = window.get_geometry()
                position = root.translate_coords(window, 0, 0)
                rect = QRect(position.x, position.y, geometry.width, geometry.height)
                extents = prop(window, "_NET_FRAME_EXTENTS")
                if len(extents) == 4:
                    left, right, top, bottom = extents
                    rect.adjust(-left, -top, right, bottom)
                # GTK client-side decorations include transparent shadows in
                # the client geometry, even on an otherwise borderless frame.
                shadow = prop(window, "_GTK_FRAME_EXTENTS")
                if len(shadow) == 4:
                    left, right, top, bottom = shadow
                    rect.adjust(left, top, -right, -bottom)
                if not rect.isEmpty():
                    result.append(WindowEdge(wid, rect, normal))
            except error.XError:
                continue
        return result
    except (error.DisplayError, error.ConnectionClosedError, OSError):
        _x11_connection.cache_clear()
        return []


class _WindowCache:
    """Share background queries while dragging; recheck the desktop on release."""
    def __init__(self):
        """初始化窗口列表缓存、刷新时钟和线程同步状态。"""
        self.condition = Condition()
        self.busy = False
        self.at = -float("inf")
        self.windows = []

    def get(self, reader, wait):
        """返回缓存的窗口列表，并按调用方要求后台刷新或限时等待。"""
        with self.condition:
            if not self.busy and (wait or time.monotonic() - self.at >= .075):
                self.busy = True
                Thread(target=self._refresh, args=(reader,), daemon=True).start()
            if wait:
                self.condition.wait_for(lambda: not self.busy, timeout=.075)
            return self.windows if time.monotonic() - self.at < .6 else []

    def _refresh(self, reader):
        """在工作线程读取窗口列表，更新共享缓存并唤醒等待读取的调用方。"""
        windows = []
        try:
            windows = reader()
        except (OSError, ImportError):
            pass
        finally:
            with self.condition:
                self.windows, self.at, self.busy = windows, time.monotonic(), False
                self.condition.notify_all()


_cache = _WindowCache()


def _on_screen(windows, displays, target):
    """依据显示屏原点和 Qt 缩放比例把原生窗口矩形转换为逻辑坐标。"""
    result = []
    for window in windows:
        rect = window.rect
        if target is not None:
            chosen = next((native for screen, native in displays if screen == target and native.intersects(rect)), None)
            if chosen is None:
                continue
            screen, native = target, chosen
        else:
            # Prefer the screen showing most of the real top edge. A window
            # crossing a stacked display keeps its original (unclipped) top.
            def overlap(item):
                """按窗沿所在屏幕的覆盖宽度与交叠面积为候选显示屏评分。"""
                bounds = item[1]
                common = bounds.intersected(rect)
                return (int(bounds.top() <= rect.top() <= bounds.bottom()) * common.width(),
                        common.width() * common.height())
            screen, native = max(displays, key=overlap)
            if not native.intersects(rect):
                continue
        geometry = screen.geometry()
        sx = geometry.width() / native.width()
        sy = geometry.height() / native.height()
        x = geometry.x() + round((rect.x() - native.x()) * sx)
        y = geometry.y() + round((rect.y() - native.y()) * sy)
        result.append(WindowEdge(window.id, QRect(x, y, round(rect.width() * sx),
                                                  round(rect.height() * sy)), window.seatable))
    return result


def visible_windows(wait=False, screen=None):
    """按从前到后的顺序读取可见窗口，并保留完整的真实窗沿。

    混合缩放环境下可传入目标 QScreen 对齐逻辑坐标。初次异步读取可能为空，
    显式交互可用 wait 请求限时等待。XWayland 的列表只包含它能看到的窗口。
    """
    app = QGuiApplication.instance()
    if not app or app.platformName() in ("offscreen", "minimal"):
        return []
    if sys.platform == "darwin":
        # Core Graphics window bounds are already in desktop points on Retina.
        windows = _cache.get(_mac_windows, wait)
        return [w for w in windows if screen is None or screen.geometry().intersects(w.rect)]
    if sys.platform == "win32":
        reader = _windows_windows
    elif sys.platform.startswith("linux") and app.platformName() == "xcb":
        reader = _x11_windows
    else:
        return []
    windows = _cache.get(reader, wait)
    displays = []
    for s in app.screens():
        g = s.geometry()
        ratio = s.devicePixelRatio()
        native = QRect(g.x(), g.y(), round(g.width() * ratio), round(g.height() * ratio))
        if not native.isEmpty():
            displays.append((s, native))
    return _on_screen(windows, displays, screen) if displays else []


@lru_cache(maxsize=1)
def _mac_layer_api():
    """绑定 macOS 桌宠与宿主窗口同步层级所需的原生接口。"""
    from deskpet.animation.rig import load_library
    lib = load_library()
    lib.pet_raise_overlay.argtypes = [ct.c_void_p]
    lib.pet_raise_overlay.restype = None
    lib.pet_host_layer.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_int]
    lib.pet_host_layer.restype = ct.c_int
    lib.pet_window_exists.argtypes = [ct.c_uint32]
    lib.pet_window_exists.restype = ct.c_int
    return lib


def raise_overlay(window):
    """只调整浮层的前后顺序，避免 Cocoa 的 Qt raise 同时激活应用。"""
    # Before a GUI application exists, platformName() reports the compiled
    # default even when running pose calculations without native windows.
    if QGuiApplication.instance() is not None and QGuiApplication.platformName() == "cocoa":
        _mac_layer_api().pet_raise_overlay(int(window.winId()))
    else:
        window.raise_()


@lru_cache(maxsize=1)
def _layer_display():
    """获取用于设置 X11 窗口层级的连接。"""
    # The enumeration worker uses a separate connection.
    from Xlib.display import Display
    return Display()


def ignore_x11_pointer(wid):
    """让控制提示窗只穿透鼠标，保留 Qt 对按键事件的订阅。"""
    from Xlib import X, error
    from Xlib.ext import shape
    try:
        display = _layer_display()
        if display.has_extension("SHAPE"):
            window = display.create_resource_object("window", wid)
            window.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
            display.flush()
    except (error.DisplayError, error.ConnectionClosedError, OSError):
        _layer_display.cache_clear()


def window_exists(host):
    """判断宿主窗口是否仍然存在，以区分被销毁和暂时离屏。"""
    platform = QGuiApplication.platformName()
    if platform == "cocoa":
        return bool(_mac_layer_api().pet_window_exists(host))
    if platform == "windows":
        from ctypes import wintypes as wt
        user = ct.windll.user32
        user.IsWindow.argtypes = [wt.HWND]
        return bool(user.IsWindow(host))
    if platform == "xcb":
        from Xlib import error
        try:
            _layer_display().create_resource_object("window", host).get_attributes()
            return True
        except error.BadWindow:
            return False
        except (error.DisplayError, error.ConnectionClosedError, OSError):
            _layer_display.cache_clear()
            return True  # An unavailable connection cannot confirm destruction.
    return False


def _win_order(wid, host):
    """用 Win32 接口把桌宠放到宿主层级，或恢复自己的置顶层级。"""
    from ctypes import wintypes as wt
    api = ct.windll.user32
    api.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT]
    flags = 0x0213  # NOOWNERZORDER | NOACTIVATE | NOMOVE | NOSIZE
    if not host:
        api.SetWindowPos(wid, -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
        return
    api.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
    api.GetWindow.argtypes = [wt.HWND, wt.UINT]
    api.GetWindow.restype = wt.HWND
    topmost = api.GetWindowLongW(host, -20) & 8  # WS_EX_TOPMOST
    if (api.GetWindowLongW(wid, -20) & 8) != topmost:
        api.SetWindowPos(wid, -1 if topmost else -2, 0, 0, 0, 0, flags)
    before = api.GetWindow(host, 3)  # GW_HWNDPREV
    if before == wid:
        return
    if before and (api.GetWindowLongW(before, -20) & 8) and not topmost:
        before = 0  # Top of the normal band, beneath the topmost band.
    api.SetWindowPos(wid, before, 0, 0, 0, 0, flags)


def reveal_windows_overlay(wid):
    """重新显示 Windows 桌宠的分层窗口并恢复置顶顺序。"""
    from ctypes import wintypes as wt
    api = ct.windll.user32
    api.ShowWindow.argtypes = [wt.HWND, ct.c_int]
    api.ShowWindow(wid, 4)  # SW_SHOWNOACTIVATE restores the normal size and position.
    _win_order(wid, 0)


def _x11_order(wid, host):
    """使用 X11 堆叠请求调整桌宠相对于宿主窗体的位置。"""
    from Xlib import X, error
    display = _layer_display()
    window = display.create_resource_object("window", wid)
    try:
        if host:
            # The pet bypasses the WM while seated. Its stacking sibling is
            # the WM frame on the root, not the client inside that frame.
            root = display.screen().root
            sibling = display.create_resource_object("window", host)
            tree = sibling.query_tree()
            while tree.parent and tree.parent != root:
                sibling = tree.parent
                tree = sibling.query_tree()
            window.configure(sibling=sibling, stack_mode=X.Above, onerror=lambda *_: True)
        else:
            window.configure(stack_mode=X.Above, onerror=lambda *_: True)
        display.flush()
    except error.XError:
        pass  # Either window can disappear between enumeration and restacking.


class HostLayer:
    """Order a visible desktop overlay above its host, or restore its floating level."""
    def __init__(self):
        """保存当前宿主及恢复平台窗体层级所需的初始状态。"""
        self.host = 0
        self.original_level = 0
        self.added_bypass = False

    def sync(self, widget, host):
        """将桌宠同步到宿主窗体的层级，在离开宿主时恢复正常层级。"""
        if not host and not self.host:
            return
        if host and not widget.isVisible():
            return
        platform = QGuiApplication.platformName()
        if platform == "cocoa":
            previous = _mac_layer_api().pet_host_layer(int(widget.winId()), host, self.original_level)
            if not self.host:
                self.original_level = previous
        elif platform == "windows":
            owner = int(widget.winId())
            _win_order(owner, host)
            # Windows can leave the owned Qt Quick surface topmost after
            # demoting the transparent input widget. Keep both above the host
            # and below any window covering it, in display/input order.
            display = getattr(widget, "gpu_display", None)
            if display and display.available and display.window.isVisible():
                _win_order(int(display.window.winId()), owner if host else 0)
        elif platform == "xcb":
            # Managed utility windows can float above ordinary windows even
            # when the WM acknowledges _NET_RESTACK_WINDOW. Exact sibling
            # order requires an override-redirect surface on the root.
            if host and not self.host:
                self.added_bypass = not bool(widget.windowFlags() & Qt.X11BypassWindowManagerHint)
            if self.added_bypass and bool(self.host) != bool(host):
                visible = widget.isVisible()
                widget.setWindowFlag(Qt.X11BypassWindowManagerHint, bool(host))
                if visible:
                    widget.show()
            if host or not self.added_bypass:
                _x11_order(int(widget.winId()), host)
            if not host:
                self.added_bypass = False
        self.host = host
