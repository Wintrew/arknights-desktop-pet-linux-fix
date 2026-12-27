"""Present desktop-pet frames in an input-transparent Qt Quick window."""

import os
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal, qInfo, qWarning
from PySide6.QtGui import QColor, QImage, QPainter, QRhiDriverInfo, QRegion
from PySide6.QtQuick import QQuickItem, QQuickWindow, QSGImageNode, QSGRendererInterface, QSGTexture
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop.frame_rate import log_render_error
from deskpet.desktop.mesh_display import MeshItem


_INPUT_OPACITY = 1 / 255
_INPUT_REFRESH = 1 / 20
_INPUT_MARGIN = 96


def enable_gpu_display(app, gpu_key=""):
    """在 Windows 桌面启用 Qt Quick 帧合成，保持 Python 场景图回调在 GUI 线程。"""
    # Compatibility launches should use the QWidget path from the first frame.
    if app.platformName() != "windows" or os.environ.get("QT_QUICK_BACKEND") == "software":
        return
    if gpu_key:
        from deskpet.desktop.windows_performance import render_adapters

        adapter = next((gpu for gpu in render_adapters() if gpu.key == gpu_key), None)
        if adapter is not None:
            os.environ["QT_D3D_ADAPTER_INDEX"] = str(adapter.index)
            QQuickWindow.setGraphicsApi(QSGRendererInterface.Direct3D11)
        else:
            qWarning("保存的桌宠 GPU 不可用，将使用默认适配器")
    os.environ["QSG_RENDER_LOOP"] = "basic"
    # All pet windows share one animation clock. Delaying each window's update
    # can coalesce the last pets' frames into the next tick on busy desktops.
    os.environ.setdefault("QT_QPA_UPDATE_IDLE_TIME", "0")
    QQuickWindow.setDefaultAlphaBuffer(True)
    app.setProperty("gpuPetDisplay", True)
    app.setProperty("gpuPetMesh", True)


class FrameImage(QQuickItem):
    """使用场景图纹理显示预乘透明度图像。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFlag(QQuickItem.Flag.ItemHasContents)
        self.frame = QImage()
        self.mirrored = False
        self._texture_key = None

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
            self._texture_key = None
        key = self.frame.cacheKey()
        if key != self._texture_key:
            node.setTexture(self.window().createTextureFromImage(self.frame))
            self._texture_key = key
        node.setRect(QRectF(0, 0, self.width(), self.height()))
        transform = QSGImageNode.TextureCoordinatesTransformFlag
        node.setTextureCoordinatesTransform(transform.MirrorHorizontally if self.mirrored else transform.NoTransform)
        return node


class PetFrameDisplay(QObject):
    """Keep one GPU surface per visible actor across pose and input changes."""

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
        self._corner = None
        self._badge = None
        self._badge_key = None
        self._mesh_failed = False
        self._input_dirty = QRect()
        self._input_deadline = 0.
        self._awaiting_swap = None
        self._last_submission = 0.
        self._controls = ()
        self._contact = None
        self._target_screen = None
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
        # Apply character opacity to the completed surface once, after
        # Spine attachments, badges and controls have been blended.
        self.window.setOpacity(opacity)
        content = self.window.contentItem()
        self.mesh_item = MeshItem(content, self._mesh_fallback)
        self.mesh_item.setVisible(False)
        self.badge_item = FrameImage(content)
        self.badge_item.setVisible(False)
        self.item = FrameImage(content)
        self.window.frameSwapped.connect(self._confirm_adapter)
        self.window.frameSwapped.connect(self.framePresented)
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
    def supports_mesh(self):
        return (self.available and not self._mesh_failed and self.backend == "D3D11"
                and QApplication.instance().property("gpuPetMesh"))

    @property
    def draws_mesh(self):
        return self._mesh is not None and self.supports_mesh

    def set_opacity(self, value):
        self.opacity = value
        if self.available:
            self.window.setOpacity(value)
        else:
            self.widget.setWindowOpacity(value)

    @staticmethod
    def _input_near(dirty, corner, pointer):
        return dirty.translated(corner).adjusted(-_INPUT_MARGIN, -_INPUT_MARGIN,
                                                _INPUT_MARGIN, _INPUT_MARGIN).contains(pointer)

    def can_reuse_input(self, bounds, corner, pointer):
        """Only a distant pet with a recently refreshed walking mask can reuse it."""
        return (self.draws_mesh and self.widget.mode == "walk" and not self.widget.menu_open
                and perf_counter() < self._input_deadline
                and (corner-self.widget.pos()).manhattanLength() <= 10
                and not self._input_near(self._input_dirty.united(bounds), corner, pointer))

    def update_input(self, dirty, corner, pointer, *, immediate=False):
        """Throttle distant input masks, never visible frames or nearby pointer updates."""
        self._input_dirty = self._input_dirty.united(dirty)
        now = perf_counter()
        moving = self.draws_mesh and (self.widget.mode in ("walk", "gesture")
                    or (self.widget.mode == "pair" and self.widget.desktop.pair_contact
                        and self.widget.desktop.pair_contact.action == "high_five"))
        seated = self.widget.mode == "rest" and self.widget.rest_progress == 1. and self.widget.bench is not None
        if (moving or seated) and not self.widget.menu_open and not immediate:
            nearby = self._input_near(self._input_dirty, corner, pointer)
            if not nearby and now < self._input_deadline:
                return
            self._input_deadline = now + _INPUT_REFRESH
        else:
            self._input_deadline = 0.
        self.widget.update(self._input_dirty)
        self._input_dirty = QRect()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Hide, QEvent.Close):
            self._input_deadline = 0.
            self._awaiting_swap = None
            self._sync_timer.stop()
            self.window.hide()
            self.mesh_item.release_resources()
            self.window.setTransientParent(None)
            self.window.destroy()
            self._target_screen = None
        elif self.available and kind in (QEvent.Show, QEvent.Move, QEvent.Resize, QEvent.WinIdChange,
                                         QEvent.WindowStateChange, QEvent.DevicePixelRatioChange):
            self._sync_timer.start(0)
        return False

    def present(self, frame, controls=(), *, mesh=None, pose=None, badge=None, corner=None, contact=None):
        if not self.available:
            return
        self._frame = frame
        self._mesh, self._pose = mesh, pose
        self._corner = corner
        self._badge = badge
        self._controls = controls
        self._contact = contact
        self._sync_timer.stop()
        self._sync()

    def _sync(self):
        # Seated sprites are already part of the same surface as their bench.
        if (not self.available or not self.widget.isVisible() or self.widget.isMinimized()
                or self._frame.isNull() or getattr(self.widget, "bench", None)):
            self._awaiting_swap = None
            self.window.hide()
            return
        if self._swap_stalled():
            self.use_software("可见窗口连续提交画面 2 秒未收到换帧信号")
            return
        owner = self.widget.windowHandle()
        if owner is None:
            return
        geometry = self.widget.geometry()
        if self._corner is not None:
            geometry.moveTopLeft(self._corner)
        window = self.window
        if window.transientParent() != owner:
            window.setTransientParent(owner)
        # PySide can tie the shared QScreen wrapper to the last QWindow that
        # called screen(). Destroying a visitor then invalidates every sitter's
        # screen. Use the application's screen and never borrow it from a window.
        screen = getattr(self.widget, "display", None) or QApplication.screenAt(geometry.center())
        if screen is not None and self._target_screen is not screen:
            window.setScreen(screen)
            self._target_screen = screen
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
            # A restored perch has a new native canvas. Match the host before
            # its first frame instead of waiting for the next geometry poll.
            layer = getattr(self.widget, "host_layer", None)
            if layer and layer.host:
                layer.sync(self.widget, layer.host)

    def _present_badge(self, bounds):
        if bounds is None or bounds.isEmpty():
            self.badge_item.setVisible(False)
            return
        size = bounds.size().toSize() if isinstance(bounds, QRectF) else bounds.size()
        ratio = self.window.devicePixelRatio()
        font = self.widget.font()
        key = (self.widget.owner, self.widget.badge_arrow, self.widget.show_head_labels,
               self.widget.badge_below, font, size, ratio)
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
            if self._contact is not None:
                # High-fives have no media buttons. Both bodies stay on the GPU,
                # and only the intersection of their sprites needs a texture.
                point, tile = self._contact
                self.item.setPosition(point)
                self.item.setSize(tile.deviceIndependentSize())
                self.item.submit(tile)
                self.item.setVisible(True)
                return
            if not buttons:
                self.item.setVisible(False)
                return
            bounds = QRect()
            for button in buttons:
                bounds = bounds.united(button.geometry())
            offset, size = bounds.topLeft(), bounds.size()
            ratio = self.window.devicePixelRatio()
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

    def _swap_stalled(self):
        """只统计窗口可见且持续收到新帧的时间，不计入休眠和暂停。"""
        if not self.window.isExposed():
            self._awaiting_swap = None
            return False
        now = perf_counter()
        if self._awaiting_swap is None or now-self._last_submission > .5:
            self._awaiting_swap = now
        self._last_submission = now
        return now-self._awaiting_swap >= 2.

    def _confirm_adapter(self):
        self._awaiting_swap = None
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
        log_render_error(getattr(self.widget, "pet", self.widget), "mesh", message)
        self._mesh_failed = True
        self.mesh_item.release_resources()
        qWarning(f"Spine GPU 网格已切换到帧纹理：{message}")
        self.widget.redraw()

    def _fallback(self, _error, message):
        self.use_software(message)

    def use_software(self, message):
        """这个窗口改用已有的 CPU 帧，不影响其他角色或全局 GPU 设置。"""
        if not self.available:
            return
        log_render_error(getattr(self.widget, "pet", self.widget), "gpu", message)
        self.available = False
        self._sync_timer.stop()
        self.window.hide()
        if self._corner is not None:
            # The last visible mesh may be ahead of the cached hit image.
            self._corner = None
            self.widget.redraw()
        self.widget.setWindowOpacity(self.opacity)
        self.widget.update()
        qWarning(f"桌宠显示已切换到 Qt Widgets：{message}")
