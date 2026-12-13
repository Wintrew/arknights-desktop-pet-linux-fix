"""Find the displays covered by another application's fullscreen content."""
import ctypes as ct
import os

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QScreen

from deskpet.desktop.window_edges import _layer_display, visible_windows


def _covered_screens(rect, screens):
    # Qt scales screen sizes, but the origins stay in native coordinates.
    # Allow one physical pixel for rounding fractional scale factors.
    if rect is None or rect.isEmpty():
        return ()
    covered = []
    bounds = QRect()
    expanded = rect.adjusted(-1, -1, 1, 1)
    for screen in screens:
        geo = screen.geometry()
        ratio = screen.devicePixelRatio()
        native = QRect(geo.x(), geo.y(), round(geo.width()*ratio), round(geo.height()*ratio))
        if expanded.contains(native):
            covered.append(screen)
            bounds = bounds.united(native)
    # An oversized window dragged partway off the desktop is not fullscreen.
    return tuple(covered) if covered and bounds.adjusted(-1, -1, 1, 1).contains(rect) else ()


def _windows_foreground():
    """Measure the client area, excluding the title bar and resize borders."""
    from ctypes import wintypes as wt

    user = ct.windll.user32
    user.GetForegroundWindow.restype = wt.HWND
    user.IsWindowVisible.argtypes = user.IsIconic.argtypes = [wt.HWND]
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
    user.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    user.ClientToScreen.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
    hwnd = user.GetForegroundWindow()
    if not hwnd or not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
        return None
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
    if pid.value in (0, os.getpid()):
        return None
    name = ct.create_unicode_buffer(256)
    if not user.GetClassNameW(hwnd, name, len(name)) or name.value in (
            "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "#32768", "MultitaskingViewFrame"):
        return None
    # A maximized app with a custom title bar can fill an auto-hidden taskbar's screen.
    maximize_caption = 0x01000000 | 0x00C00000  # WS_MAXIMIZE | WS_CAPTION
    if user.GetWindowLongW(hwnd, -16) & maximize_caption == maximize_caption:
        return None
    dwm = ct.windll.dwmapi.DwmGetWindowAttribute
    dwm.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
    cloaked = wt.DWORD()
    if dwm(hwnd, 14, ct.byref(cloaked), ct.sizeof(cloaked)) == 0 and cloaked.value:
        return None
    client, origin = wt.RECT(), wt.POINT()
    if not user.GetClientRect(hwnd, ct.byref(client)) or not user.ClientToScreen(hwnd, ct.byref(origin)):
        return None
    return QRect(origin.x, origin.y, client.right, client.bottom)


def _x11_foreground():
    """Use the window manager's explicit fullscreen flag on X11/XWayland."""
    from Xlib import X, error

    try:
        display = _layer_display()
        root = display.screen().root

        def prop(window, name):
            item = window.get_full_property(display.intern_atom(name), X.AnyPropertyType)
            return item.value if item and item.format == 32 else ()

        active = prop(root, "_NET_ACTIVE_WINDOW")
        if not active or not active[0]:
            return None
        window = display.create_resource_object("window", active[0])
        state = prop(window, "_NET_WM_STATE")
        if (display.intern_atom("_NET_WM_STATE_FULLSCREEN") not in state
                or display.intern_atom("_NET_WM_STATE_HIDDEN") in state):
            return None
        owner = prop(window, "_NET_WM_PID")
        if (owner and owner[0] == os.getpid()) or window.get_attributes().map_state != X.IsViewable:
            return None
        geo = window.get_geometry()
        origin = root.translate_coords(window, 0, 0)
        return QRect(origin.x, origin.y, geo.width, geo.height)
    except error.XError:
        return None  # The active window closed between queries.
    except (error.DisplayError, error.ConnectionClosedError, OSError):
        _layer_display.cache_clear()
        return None


def fullscreen_screens() -> tuple[QScreen, ...]:
    """Return only the affected screens. Unsupported backends leave pets visible."""
    app = QGuiApplication.instance()
    if not app:
        return ()
    try:
        platform = app.platformName()
        screens = app.screens()
        if platform == "windows":
            return _covered_screens(_windows_foreground(), screens)
        if platform == "xcb":
            return _covered_screens(_x11_foreground(), screens)
        if platform == "cocoa":
            # Core Graphics already uses points. The shared native reader excludes
            # the desktop and Dock, and delivers normal windows front to back.
            windows = visible_windows()
            covered = []
            for screen in screens:
                bounds = screen.geometry()
                front = next((w for w in windows if w.seatable and w.rect.intersects(bounds)), None)
                if front and front.rect == bounds:
                    covered.append(screen)
            return tuple(covered)
    except (OSError, ImportError, AttributeError, RuntimeError):
        return ()
    return ()
