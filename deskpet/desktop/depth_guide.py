"""Two mouse-transparent perspective lines on the desktop floor."""
import math
import os
import sys

from PySide6.QtCore import QLineF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGradient, QLinearGradient, QPainter, QPen, QRadialGradient, QRegion
from PySide6.QtWidgets import QApplication, QWidget


FAR_SCALE = .60


def _x11_unmanaged():
    """XWayland 下让房间浮层像 Windows 分层窗口一样由程序自己摆放。"""
    return (sys.platform.startswith("linux") and QApplication.platformName() == "xcb"
            and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("WAYLAND_SOCKET")
                 or os.environ.get("XDG_SESSION_TYPE") == "wayland"))


class DepthGuide(QWidget):
    """仅为脚下可走动的区域分配窗口，蓝点标出当前深度。"""

    def __init__(self):
        flags = (Qt.Window | Qt.X11BypassWindowManagerHint if _x11_unmanaged() else Qt.Tool) \
            | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput \
            | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.lines = self.marks = ()
        self._shadow = None
        self.room = None
        self._room_rect = QRectF()
        self._mask_key = None
        self._mask_shape = QRegion()
        self._mask_region = QRegion()

    def _room_mask(self):
        """房间帧的可见像素，按当前窗口本地坐标返回。"""
        frame = getattr(self.room, "frame", None) if self.room else None
        if frame is None or frame.image.isNull():
            return QRegion()
        rect = self.room.rect.translated(-self.pos()).toAlignedRect()
        if rect.isEmpty():
            return QRegion()
        key = (id(frame.image), rect.width(), rect.height())
        if key != self._mask_key:
            from deskpet.rooms import scene
            self._mask_shape = scene.opaque_region(frame.image, rect.size())
            self._mask_key = key
        return self._mask_shape.translated(rect.topLeft())

    def _apply_room_mask(self):
        """把浮层裁到房间实体，透明边距不再被合成器画成黑块。"""
        region = self._room_mask() if self.room else QRegion()
        if region == self._mask_region:
            return
        self._mask_region = region
        if region.isEmpty():
            self.clearMask()
        else:
            self.setMask(region)
        self._ignore_pointer()

    def _ignore_pointer(self):
        """X11 下强制空输入区域，保证房间上方的干员仍可点击。"""
        if QApplication.platformName() != "xcb":
            return
        from deskpet.desktop.window_edges import ignore_x11_pointer
        ignore_x11_pointer(int(self.winId()))

    def present(self, area: QRect, top_y: float, bottom_y: float, foot_y: float):
        """所有参数均为桌面逻辑坐标，移动时只重绘新旧标记附近。"""
        top_y = max(top_y, area.top())
        bottom_y = min(bottom_y, area.bottom())
        if area.isEmpty() or top_y >= bottom_y:
            self.hide()
            return
        top = max(area.top(), math.floor(top_y)-6)
        changed = False
        center, half = area.width()/2, area.width()*.465
        far_scale = FAR_SCALE
        if self.room:
            self.room.position(bottom_y)
            rect = self.room.rect
            changed = rect != self._room_rect
            self._room_rect = rect
            top = max(area.top(), math.floor(rect.top()))
            center, half = rect.center().x()-area.x(), rect.width()*.465
            far_scale = self.room.camera.far_scale
        bottom = min(area.bottom(), math.ceil(bottom_y)+6)
        band = QRect(area.left(), top, area.width(), bottom-top+1)
        # The width between the lines contracts in proportion to the sprite.
        lines = tuple(QLineF(center+dx*far_scale, top_y-top, center+dx, bottom_y-top)
                      for dx in (-half, half))
        t = max(0., min(1., (foot_y-top_y)/(bottom_y-top_y)))
        marks = tuple(line.pointAt(t) for line in lines)
        if changed or self.geometry() != band or self.lines != lines:
            self.setGeometry(band)
            self.lines, self.marks = lines, marks
            self.update()
        elif self.marks != marks:
            dirty = QRegion(self._shadow_rect().toAlignedRect())
            for point in self.marks + marks:
                dirty |= QRectF(point.x()-6, point.y()-6, 12, 12).toAlignedRect()
            self.marks = marks
            dirty |= self._shadow_rect().toAlignedRect()
            self.update(dirty)
        self._apply_room_mask()
        if not self.isVisible():
            self.show()
            self._ignore_pointer()

    def set_shadow(self, x: float | None, width: float = 0., progress: float = 0., elevation: float = 0.):
        """按地面或家具表面的屏幕高度投影，落地后传 None 清除。"""
        shadow = (x, width, min(1., max(0., progress)), elevation) if x is not None and width > 0 else None
        if shadow == self._shadow:
            return
        dirty = QRegion(self._shadow_rect().toAlignedRect())
        self._shadow = shadow
        dirty |= self._shadow_rect().toAlignedRect()
        if not dirty.isEmpty():
            self.update(dirty)

    def _shadow_rect(self):
        if self._shadow is None or not self.marks:
            return QRectF()
        x, width, progress, elevation = self._shadow
        scale = 1.-.28*progress
        height = min(12., width*.20, self.height())*scale
        width *= scale
        y = min(self.height()-height, max(0., self.marks[0].y()-elevation-height/2))
        return QRectF(x-self.x()-width/2, y, width, height)

    def hideEvent(self, event):
        self._shadow = None
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if self.room:
            self.room.paint(painter, self.pos())
        if self._shadow is not None:
            alpha = round(104-54*self._shadow[2])
            shade = QRadialGradient(.5, .5, .5)
            shade.setCoordinateMode(QGradient.ObjectBoundingMode)
            shade.setColorAt(0., QColor(9, 18, 32, alpha))
            shade.setColorAt(.35, QColor(9, 18, 32, round(alpha*.75)))
            shade.setColorAt(.75, QColor(9, 18, 32, round(alpha*.16)))
            shade.setColorAt(1., Qt.transparent)
            painter.setPen(Qt.NoPen)
            painter.setBrush(shade)
            painter.drawEllipse(self._shadow_rect())
        for line in self.lines:
            # A narrow dark edge keeps the pale line visible on bright wallpapers.
            for width, color in ((3.5, QColor(13, 43, 64, 78)), (1.5, QColor(181, 230, 255, 194))):
                fade = QLinearGradient(line.p1(), line.p2())
                fade.setColorAt(0., Qt.transparent)
                fade.setColorAt(.12, color)
                fade.setColorAt(.88, color)
                fade.setColorAt(1., Qt.transparent)
                painter.setPen(QPen(fade, width))
                painter.drawLine(line)
        painter.setPen(QPen(QColor(10, 44, 68, 190), 1.5))
        painter.setBrush(QColor("#71d5ff"))
        for point in self.marks:
            painter.drawEllipse(point, 4., 4.)
        painter.end()
