"""Frames of other apps, front to back, in the pet's Qt desktop coordinates."""
import ctypes as ct
from functools import lru_cache
import os
import sys
from threading import Condition, Thread
import time
from typing import NamedTuple

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication


class WindowEdge(NamedTuple):
    id: int
    rect: QRect
    seatable: bool = True


class _MacWindow(ct.Structure):
    _fields_ = [("id", ct.c_uint32), ("x", ct.c_int), ("y", ct.c_int),
                ("width", ct.c_int), ("height", ct.c_int), ("seatable", ct.c_int)]


@lru_cache(maxsize=1)
def _mac_reader():
    from rig import library_path
    read = ct.CDLL(str(library_path())).pet_visible_windows
    read.argtypes = [ct.POINTER(_MacWindow), ct.c_int]
    read.restype = ct.c_int
    return read


def _mac_windows():
    read = _mac_reader()
    buffer = (_MacWindow * 128)()
    count = read(buffer, len(buffer))
    if count > len(buffer):
        buffer = (_MacWindow * count)()
        count = read(buffer, len(buffer))
    return [WindowEdge(w.id, QRect(w.x, w.y, w.width, w.height), bool(w.seatable))
            for w in buffer[:count]]


def _windows_windows():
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
    from Xlib.display import Display
    display = Display()
    names = ("_NET_CLIENT_LIST_STACKING", "_NET_CURRENT_DESKTOP", "_NET_WM_DESKTOP",
             "_NET_WM_PID", "_NET_FRAME_EXTENTS", "_GTK_FRAME_EXTENTS", "_NET_WM_STATE",
             "_NET_WM_STATE_HIDDEN", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_NORMAL",
             "_NET_WM_WINDOW_TYPE_DESKTOP")
    return display, {name: display.intern_atom(name) for name in names}


def _x11_windows():
    from Xlib import X, error
    try:
        display, atoms = _x11_connection()
        root = display.screen().root

        def prop(window, name):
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
    """One shared background query for all pets; menus can wait briefly on a miss."""
    def __init__(self):
        self.condition = Condition()
        self.busy = False
        self.at = -float("inf")
        self.windows = []

    def get(self, reader, wait):
        with self.condition:
            if not self.busy and time.monotonic() - self.at >= .075:
                self.busy = True
                Thread(target=self._refresh, args=(reader,), daemon=True).start()
            if wait and self.busy:
                self.condition.wait_for(lambda: not self.busy, timeout=.075)
            return self.windows if time.monotonic() - self.at < .6 else []

    def _refresh(self, reader):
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
    """Qt scales sizes around each display's native origin on Windows and X11."""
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
    """Read front-to-back window frames, keeping their full, real top edge.

    Pass the seat's QScreen for consistent coordinates on mixed-scale monitors.
    The first asynchronous call may be empty. Explicit interactions can request
    a bounded wait. Pure Wayland clients are not exposed through XWayland.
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
