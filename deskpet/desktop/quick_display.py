"""Present desktop-pet frames in an input-transparent Qt Quick window."""

import os
from time import perf_counter
from weakref import WeakSet

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal, qInfo, qWarning
from PySide6.QtGui import QColor, QImage, QPainter, QRhiDriverInfo, QRegion
from PySide6.QtQuick import QQuickItem, QQuickWindow, QSGImageNode, QSGTexture
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop.mesh_display import MeshItem


_INPUT_OPACITY = 1 / 255
_INPUT_REFRESH = 1 / 20
_INPUT_MARGIN = 96


def enable_gpu_display(app):
    """在 Windows 桌面启用 Qt Quick 帧合成，保持 Python 场景图回调在 GUI 线程。"""
    if app.platformName() != "windows":
        return
    os.environ["QSG_RENDER_LOOP"] = "basic"
    QQuickWindow.setDefaultAlphaBuffer(True)
    app.setProperty("gpuPetDisplay", True)
    app.setProperty("gpuPetMesh", True)
    app.setProperty("gpuPetBatch", True)


class FrameImage(QQuickItem):
    """使用场景图纹理显示预乘透明度图像。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFlag(QQuickItem.Flag.ItemHasContents)
        self.frame = QImage()
        self.mirrored = False

    def submit(self, frame, mirrored=False):
        self.frame = frame
        self.mirrored = mirrored
        self.update()

    def updatePaintNode(self, node, data):
        if self.frame.isNull():
            return node
        if node is None:
            node = self.window().createImageNode()
            node.setOwnsTexture(True)
            node.setFiltering(QSGTexture.Filtering.Linear)
        node.setTexture(self.window().createTextureFromImage(self.frame))
        node.setRect(QRectF(0, 0, self.width(), self.height()))
        transform = QSGImageNode.TextureCoordinatesTransformFlag
        node.setTextureCoordinatesTransform(transform.MirrorHorizontally if self.mirrored else transform.NoTransform)
        return node


class WalkingCanvas(QObject):
    """Share one transparent swap chain for walking pets on the same screen."""

    def __init__(self, screen):
        super().__init__(QApplication.instance())
        self.pets = WeakSet()
        self.failed = False
        self.window = QQuickWindow()
        self.window.setFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                             | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint | Qt.WindowStaysOnTopHint)
        surface = self.window.requestedFormat()
        surface.setSwapInterval(0)
        self.window.setFormat(surface)
        self.window.setColor(QColor(0, 0, 0, 0))
        self.window.setTitle("桌宠 · GPU")
        self.window.setScreen(screen)
        self.window.setGeometry(screen.geometry())
        screen.geometryChanged.connect(self.window.setGeometry)
        screen.destroyed.connect(self._close)
        self.window.sceneGraphError.connect(self._fallback)
        self.window.frameSwapped.connect(self._presented)

    def _presented(self):
        for pet in self.pets:
            pet.framePresented.emit()

    def _fallback(self, _error, message):
        qWarning(f"桌宠 GPU 共享窗口已切换到独立窗口：{message}")
        self.failed = True
        for pet in tuple(self.pets):
            pet._set_canvas(None)
            pet._sync()

    def _close(self):
        self.failed = True
        for pet in tuple(self.pets):
            pet._set_canvas(None)
        self.window.deleteLater()
        self.deleteLater()


class PetFrameDisplay(QObject):
    """将实际桌宠帧交给 GPU，保留原窗体的输入命中、拖放和桌面层级。"""

    framePresented = Signal()

    @classmethod
    def create(cls, widget, opacity):
        if QApplication.instance().property("gpuPetDisplay"):
            return cls(widget, opacity)
        return None

    def __init__(self, widget, opacity):
        super().__init__(widget)
        self.opacity = opacity
        self.available = True
        self.backend = None
        self.adapter = None
        self._frame = QImage()
        self._mesh = None
        self._pose = None
        self._badge = None
        self._badge_key = None
        self._mesh_failed = False
        self._canvas = None
        self._input_dirty = QRect()
        self._input_deadline = 0.
        self._input_phase = 0.
        self._controls = ()
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self._sync)

        self.window = QQuickWindow()
        # The owner sets the stacking band, including when the pet sits on a host.
        self.window.setFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                             | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        surface = self.window.requestedFormat()
        surface.setSwapInterval(0)
        self.window.setFormat(surface)
        self.window.setColor(QColor(0, 0, 0, 0))
        self.content = QQuickItem(self.window.contentItem())
        self.mesh_item = MeshItem(self.content, self._mesh_fallback)
        self.mesh_item.setOpacity(opacity)
        self.mesh_item.setVisible(False)
        self.badge_item = FrameImage(self.content)
        self.badge_item.setOpacity(opacity)
        self.badge_item.setVisible(False)
        self.item = FrameImage(self.content)
        self.item.setOpacity(opacity)
        self.window.frameSwapped.connect(self._confirm_adapter)
        self.window.frameSwapped.connect(self._private_presented)
        self.window.sceneGraphError.connect(self._fallback)
        self.window.sceneGraphInvalidated.connect(self.mesh_item.release_resources)
        self.widget.destroyed.connect(self.window.deleteLater)
        self.widget.windowTitleChanged.connect(self._set_title)
        self.widget.installEventFilter(self)
        self._set_title()
        self.widget.setWindowOpacity(_INPUT_OPACITY)

    @property
    def widget(self):
        return self.parent()

    @property
    def view_window(self):
        return self._canvas.window if self._canvas else self.window

    @property
    def shared(self):
        return self._canvas is not None

    def _private_presented(self):
        if self._canvas is None:
            self.framePresented.emit()

    @property
    def supports_mesh(self):
        return (self.available and not self._mesh_failed and self.backend == "D3D11"
                and QApplication.instance().property("gpuPetMesh"))

    @property
    def draws_mesh(self):
        return self._mesh is not None and self.supports_mesh

    def set_opacity(self, value):
        self.opacity = value
        if self.available:
            self.item.setOpacity(value)
            self.mesh_item.setOpacity(value)
            self.badge_item.setOpacity(value)
        else:
            self.widget.setWindowOpacity(value)

    @staticmethod
    def _input_near(dirty, corner, pointer):
        return dirty.translated(corner).adjusted(-_INPUT_MARGIN, -_INPUT_MARGIN,
                                                _INPUT_MARGIN, _INPUT_MARGIN).contains(pointer)

    def can_reuse_input(self, bounds, corner, pointer):
        """Only a distant pet with a recently refreshed walking mask can reuse it."""
        return (self.shared and perf_counter() < self._input_deadline
                and not self._input_near(self._input_dirty.united(bounds), corner, pointer))

    def update_input(self, dirty, corner, pointer, *, immediate=False):
        """Pace distant walking masks and refresh them on every frame near the pointer."""
        self._input_dirty = self._input_dirty.united(dirty)
        now = perf_counter()
        if self._canvas and not immediate:
            nearby = self._input_near(self._input_dirty, corner, pointer)
            if not nearby and now < self._input_deadline:
                return
            if nearby or not self._input_deadline:
                self._input_deadline = now + _INPUT_REFRESH + self._input_phase
            else:
                # Keep neighboring pets' input repaints spread across frames.
                self._input_deadline = max(now, self._input_deadline) + _INPUT_REFRESH
        self.widget.update(self._input_dirty)
        self._input_dirty = QRect()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Hide, QEvent.Close):
            self._sync_timer.stop()
            self._set_canvas(None)
            self.window.hide()
            self.mesh_item.release_resources()
            self.window.setTransientParent(None)
            self.window.destroy()
        elif self.available and kind in (QEvent.Show, QEvent.Move, QEvent.Resize, QEvent.WinIdChange,
                                         QEvent.WindowStateChange, QEvent.DevicePixelRatioChange):
            self._sync_timer.start(0)
        return False

    def present(self, frame, controls=(), *, mesh=None, pose=None, badge=None):
        if not self.available:
            return
        self._frame = frame
        self._mesh, self._pose = mesh, pose
        self._badge = badge
        self._controls = controls
        self._sync_timer.stop()
        self._sync()

    def _sync(self):
        if not self.available or not self.widget.isVisible() or self.widget.isMinimized() or self._frame.isNull():
            self._set_canvas(None)
            self.window.hide()
            return
        owner = self.widget.windowHandle()
        if owner is None:
            return
        geometry = self.widget.geometry()
        self._set_canvas(self._walking_canvas(owner.screen()))
        window = self.view_window
        if self._canvas:
            self.content.setPosition(geometry.topLeft() - window.geometry().topLeft())
            self.content.setSize(geometry.size())
        else:
            if window.transientParent() != owner:
                window.setTransientParent(owner)
            if window.screen() != owner.screen():
                window.setScreen(owner.screen())
            if window.geometry() != geometry:
                window.setGeometry(geometry)
        buttons = [button for button in self._controls if button.isVisible()]
        mesh = self.draws_mesh
        if mesh:
            self.mesh_item.setVisible(True)
            self.mesh_item.setSize(geometry.size())
            self.mesh_item.submit(self._mesh, self._pose)
        elif self.mesh_item.mesh is not None:
            self.mesh_item.submit(None, None)
        self._present_badge(self._badge if mesh else None)
        self._present_image(geometry, buttons, mesh)
        if not window.isVisible():
            window.show()

    def _walking_canvas(self, screen):
        app = QApplication.instance()
        if (not app.property("gpuPetBatch") or not self.draws_mesh or screen is None
                or getattr(self.widget, "mode", None) != "walk" or self.widget.menu_open):
            return None
        canvases = getattr(app, "_pet_canvases", None)
        if canvases is None:
            app._pet_canvases = canvases = {}
        if screen not in canvases:
            count = sum(w.isVisible() and w.screen() == screen and getattr(w, "mode", None) == "walk"
                        and getattr(w, "gpu_display", None) is not None for w in app.topLevelWidgets())
            if count < 2:
                return None
            canvases[screen] = WalkingCanvas(screen)
            screen.destroyed.connect(lambda: canvases.pop(screen, None))
        canvas = canvases[screen]
        return None if canvas.failed else canvas

    def _set_canvas(self, canvas):
        previous = self._canvas
        if previous is canvas:
            return
        old_window = self.view_window
        old_window.sceneGraphInvalidated.disconnect(self.mesh_item.release_resources)
        self.mesh_item.release_resources()
        self._canvas = canvas
        self._input_deadline = 0.
        window = self.view_window
        self.content.setParentItem(window.contentItem())
        self.content.setClip(canvas is not None)
        window.sceneGraphInvalidated.connect(self.mesh_item.release_resources)
        if previous:
            previous.pets.discard(self)
            if not previous.pets:
                previous.window.hide()
                previous.window.releaseResources()
                previous.window.destroy()
        else:
            old_window.hide()
        if canvas:
            self._input_phase = (len(canvas.pets) % 3) * _INPUT_REFRESH / 3
            canvas.pets.add(self)
        else:
            self.content.setPosition(QPoint())

    def _present_badge(self, bounds):
        if bounds is None or bounds.isEmpty():
            self.badge_item.setVisible(False)
            return
        size = bounds.size()
        ratio = self.view_window.devicePixelRatio()
        font = self.widget.font()
        key = (self.widget.owner, font, size, ratio)
        if key != self._badge_key:
            image = QImage(size * ratio, QImage.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(ratio)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            painter.setFont(font)
            self.widget.paint_badge(painter, QRect(QPoint(), size))
            painter.end()
            self.badge_item.submit(image)
            self._badge_key = key
        self.badge_item.setSize(size)
        self.badge_item.setPosition(bounds.topLeft())
        self.badge_item.setVisible(True)

    def _present_image(self, geometry, buttons, mesh):
        offset = QPoint()
        size = geometry.size()
        if mesh:
            if not buttons:
                self.item.setVisible(False)
                return
            bounds = QRect()
            for button in buttons:
                bounds = bounds.united(button.geometry())
            offset, size = bounds.topLeft(), bounds.size()
            ratio = self.view_window.devicePixelRatio()
            frame = QImage(size * ratio, QImage.Format_ARGB32_Premultiplied)
            frame.setDevicePixelRatio(ratio)
            frame.fill(Qt.transparent)
        else:
            frame = self._frame.copy() if buttons else self._frame
        if buttons:
            painter = QPainter(frame)
            for button in buttons:
                button.render(painter, button.pos() - offset, QRegion(), QWidget.RenderFlag.DrawChildren)
            painter.end()
        self.item.setPosition(offset)
        self.item.setSize(size)
        self.item.submit(frame)
        self.item.setVisible(True)

    def _set_title(self):
        self.window.setTitle(f"{self.widget.windowTitle()} · {self.backend or 'Qt Quick'}")

    def _confirm_adapter(self):
        if self.backend is not None or not self.available:
            return
        rhi = self.window.rhi()
        if rhi is None:
            self._fallback(None, "未找到 QRhi 图形后端")
            return
        driver = rhi.driverInfo()
        if driver.deviceType == QRhiDriverInfo.DeviceType.CpuDevice:
            self._fallback(None, "系统提供的是软件图形适配器")
            return
        self.backend = rhi.backendName()
        self.adapter = bytes(driver.deviceName).decode("utf-8", errors="replace")
        self._set_title()
        qInfo(f"桌宠 GPU 显示 {self.backend} ({self.adapter})")

    def _mesh_fallback(self, message):
        if self._mesh_failed:
            return
        self._mesh_failed = True
        self.mesh_item.release_resources()
        qWarning(f"Spine GPU 网格已切换到帧纹理：{message}")
        self.widget.redraw()

    def _fallback(self, _error, message):
        if not self.available:
            return
        self.available = False
        self._sync_timer.stop()
        self._set_canvas(None)
        self.window.hide()
        self.widget.setWindowOpacity(self.opacity)
        self.widget.update()
        qWarning(f"桌宠显示已切换到 Qt Widgets：{message}")
