"""Click-through contact tile for a shoulder carry or a hug."""
import ctypes as ct
from functools import lru_cache
import sys

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop.window_edges import raise_overlay


@lru_cache(maxsize=1)
def _cocoa_window_api():
    """绑定附加及移除原生子窗口所需的 Cocoa 消息接口。"""
    objc = ct.CDLL("/usr/lib/libobjc.A.dylib")
    pointer = ct.c_void_p
    objc.sel_registerName.argtypes = [ct.c_char_p]
    objc.sel_registerName.restype = pointer
    selectors = {name: objc.sel_registerName(name) for name in
                 (b"window", b"parentWindow", b"addChildWindow:ordered:", b"removeChildWindow:")}
    message = ("objc_msgSend", objc)
    return (selectors, ct.CFUNCTYPE(pointer, pointer, pointer)(message),
            ct.CFUNCTYPE(None, pointer, pointer, pointer, ct.c_long)(message),
            ct.CFUNCTYPE(None, pointer, pointer, pointer)(message))


def _set_cocoa_parent(overlay, passenger=None):
    """将手臂覆盖层挂到乘员的 Cocoa 窗口上，省略乘员时解除挂接。"""
    # Cocoa's native child relation keeps a non-key tool panel above its owner
    # when the window server changes the ordering of newly registered windows.
    selectors, get, add, remove = _cocoa_window_api()
    child = get(int(overlay.winId()), selectors[b"window"])
    parent = get(int(passenger.winId()), selectors[b"window"]) if passenger is not None else None
    previous = get(child, selectors[b"parentWindow"])
    if previous == parent:
        return
    if previous:
        remove(previous, selectors[b"removeChildWindow:"], child)
    if parent:
        add(parent, selectors[b"addChildWindow:ordered:"], child, 1)  # NSWindowAbove


class ContactOverlay(QWidget):
    def __init__(self):
        """创建透明且允许鼠标穿透的双人接触覆盖层。"""
        super().__init__(None)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.frame = QImage()
        self.target_screen = None
        self.layers = None

    def refresh(self, carrier, passenger, side):
        """在双方完成重绘后按最新位置绘制载体手臂，使其遮挡前景乘员。"""
        if not carrier.isVisible() or not passenger.isVisible():
            self.hide()
            return
        basis = carrier.basis()
        if self.layers is not None:
            from deskpet.animation.contact_layers import overlap_rect
            overlap = overlap_rect(carrier, passenger)
        else:
            arm = basis.mapRect(carrier.rig.arm_bounds(side)).translated(carrier.root)
            overlap = arm.toAlignedRect().adjusted(-1, -1, 1, 1) if not arm.isEmpty() else arm.toRect()
        overlap = overlap.intersected(passenger._body_bounds.translated(passenger.pos()))
        if overlap.isEmpty():
            self.hide()
            return

        if self.windowHandle() is None:
            self.setWindowFlags(passenger.windowFlags() | Qt.WindowTransparentForInput
                                | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        # PySide can invalidate the shared QScreen when a widget that called
        # QWidget.screen() is deleted. Track the screen supplied by QApplication.
        screen = QApplication.screenAt(overlap.center()) or passenger.display
        screen_changed = self.target_screen is not screen
        if screen_changed:
            self.setScreen(screen)
            self.target_screen = screen
        if not self.isVisible() or not self.geometry().contains(overlap):
            # A margin keeps small arm movements within the same native window.
            self.setGeometry(overlap.adjusted(-6, -6, 6, 6))
        self.winId()
        window = self.windowHandle()
        owner_changed = window.transientParent() != passenger.windowHandle()
        if owner_changed:
            window.setTransientParent(passenger.windowHandle())

        ratio = self.devicePixelRatioF()
        physical_size = self.size() * ratio
        if self.frame.size() != physical_size or self.frame.devicePixelRatio() != ratio:
            self.frame = QImage(physical_size, QImage.Format_ARGB32_Premultiplied)
            self.frame.setDevicePixelRatio(ratio)
        self.frame.fill(Qt.transparent)
        painter = QPainter(self.frame)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setClipRect(overlap.translated(-self.pos()))
        try:
            if self.layers is not None:
                from deskpet.animation.contact_layers import paint_layers
                painter.translate(-QPointF(self.pos()))
                paint_layers(painter, carrier, passenger, self.layers)
            else:
                painter.save()
                painter.translate(carrier.root-QPointF(self.pos()))
                painter.setTransform(basis, True)
                carrier.rig.paint_arm(painter, side)
                painter.restore()
                painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                painter.drawImage(passenger.pos()-self.pos(), passenger.frame)
        finally:
            painter.end()

        opening = not self.isVisible()
        if opening:
            self.show()
            raise_overlay(self)
        if (opening or owner_changed or screen_changed) and QApplication.platformName() == "cocoa":
            _set_cocoa_parent(self, passenger)
        self.update()

    def hideEvent(self, event):
        """隐藏覆盖层时解除 Cocoa 窗口的父子关系。"""
        if self.windowHandle() is not None and QApplication.platformName() == "cocoa":
            _set_cocoa_parent(self)
        super().hideEvent(event)

    def paintEvent(self, event):
        """用已合成的手臂画面替换覆盖层当前像素。"""
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.drawImage(0, 0, self.frame)
        painter.end()
