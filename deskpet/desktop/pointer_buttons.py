"""Read the left-button state during mouse-controlled flight without grabbing input."""
import ctypes as ct
from functools import lru_cache
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication


@lru_cache(maxsize=1)
def _mac_button_state():
    graphics = ct.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    state = graphics.CGEventSourceButtonState
    state.argtypes = [ct.c_int32, ct.c_uint32]
    state.restype = ct.c_bool
    return state


@lru_cache(maxsize=1)
def _x11_display():
    from Xlib.display import Display
    return Display()


def left_button_pressed():
    """Read a click even when the pointer is over another application's window."""
    platform = QGuiApplication.platformName()
    if platform == "cocoa":
        return _mac_button_state()(0, 0)  # Combined session state, left mouse button.
    if platform == "windows":
        return bool(ct.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
    if platform == "xcb" and sys.platform.startswith("linux"):
        from Xlib import X, error
        try:
            return bool(_x11_display().screen().root.query_pointer().mask & X.Button1Mask)
        except (OSError, error.DisplayError, error.ConnectionClosedError, error.XError):
            _x11_display.cache_clear()
    return bool(QGuiApplication.mouseButtons() & Qt.LeftButton)
