"""Edit a live dormitory in the desktop guide without moving the operator's camera."""
from copy import copy

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QRegion
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from deskpet.desktop.window_edges import x11_bypasses_window_manager

from . import scene, store
from .toolbar import EditBar


_TOOL = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
_STEPS = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}


class EditButton(QPushButton):
    """The guide stays click-through. Only this small button accepts clicks."""

    def __init__(self):
        super().__init__("布置家具   E")
        self.setWindowFlags(_TOOL | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(112, 34)
        self.setStyleSheet("""
            QPushButton {background: #1b303a; color: #a0efe6; border: 1px solid #548c90;
                         border-radius: 8px; font-size: 14px; font-weight: bold;}
            QPushButton:hover {background: #274950; border-color: #8ae5dc;}
            QPushButton:pressed {background: #345961;}
        """)

    def present(self, area, room):
        # Use the stationary height so the button doesn't follow a walking zoom.
        height = room.frame.near * room.camera.rest_width / room.frame.image.width()
        x = max(area.left(), round(area.center().x() - room.camera.rest_width/2)) + 14
        y = max(area.top(), round(area.bottom()-height)-self.height()-14)
        self.move(x, y)
        if not self.isVisible():
            self.show()


class DesktopEditor(QWidget):
    """A hit layer over the real guide. The pet stays visible at the same room coordinates."""

    changed = Signal()
    finished = Signal(bool)

    def __init__(self, room, fraction):
        # XWayland 下桌宠是非托管窗口，编辑层也必须非托管并压在桌宠之上，
        # 才能像 Windows 的分层窗口一样既透出干员又接收家具上的点击。
        flags = (Qt.Window | Qt.X11BypassWindowManagerHint
                 if x11_bypasses_window_manager() else Qt.Tool) \
            | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        super().__init__(None, flags)
        self.setWindowTitle("桌面布置")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.original = room
        self.view = copy(room)
        self.view.camera = copy(room.camera)
        self.fraction = fraction
        self.history = []
        self.redo_stack = []
        self.index = -1
        self.drag = self.pan = None
        self.target = QRectF()
        self._mask_key = None
        self._mask_shape = QRegion()
        self.name = next((n for n, saved in store.layouts().items() if saved == room.layout), "")
        self.bar = EditBar(self, room.layout)
        self.bar.picked.connect(self.pick)
        self.bar.placed.activated.connect(lambda: self.setFocus(Qt.OtherFocusReason))
        self.bar.action.connect(self.action)
        self.bar.added.connect(self.add)
        self.hint = QLabel(self)
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint.setStyleSheet("color:#d2e4ea;background:#1a2b35;border-radius:6px;font-size:13px;")
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(self.message)
        self.pick(-1)

    def arrange(self, area, base):
        """Fit even a portrait screen. The live camera remains untouched until Done."""
        if self.drag:
            self._end_drag()
        self.drag = self.pan = None
        self.unsetCursor()
        self.area, self.base = area, base
        camera = self.view.camera
        camera.resize(area)
        self.bar.fit(max(1, area.width()-12))
        ratio = self.view.frame.near / self.view.frame.image.width()
        available = max(1, base-area.top()-self.bar.height()-58)
        self.minimum = min(area.width(), camera.rest_width, available/ratio)
        self.maximum = max(self.minimum, min(available/ratio, max(self.minimum*1.6, camera.rest_width)))
        self._place(self.minimum, area.left())
        self.message()

    def _room_mask(self):
        """房间图片的可见像素，避免透明边距在 Linux 上发黑。"""
        rect = self.view.rect.translated(-self.pos()).toAlignedRect()
        image = self.view.frame.image
        if rect.isEmpty() or image.isNull():
            return QRegion()
        key = (id(image), rect.width(), rect.height())
        if key != self._mask_key:
            self._mask_shape = scene.opaque_region(image, rect.size())
            self._mask_key = key
        return self._mask_shape.translated(rect.topLeft())

    def _place(self, width, left):
        cam = self.view.camera
        cam.zoom = width / cam.rest_width
        area = self.area
        if width <= area.width():
            cam.left = area.x()+(area.width()-width)/2
        else:
            cam.left = min(area.left(), max(left, area.right()+1-width))
        self.view.position(self.base)
        room = self.view.rect.toAlignedRect().intersected(area)
        y = max(area.top(), room.y()-self.bar.height()-44)
        self.setGeometry(area.left(), y, area.width(), area.bottom()-y+1)
        self.bar.move((area.width()-self.bar.width())//2, 0)
        self.hint.setGeometry((self.width()-min(500, self.width()-12))//2, self.bar.height()+5,
                              min(500, self.width()-12), 27)
        self.target = self.view.rect.translated(-self.pos())
        # Nonzero alpha is needed for hit testing on layered Windows windows.
        # Keep the rest of the desktop, including the side gutters, accessible.
        region = self._room_mask() | self.bar.geometry() | self.hint.geometry()
        if self.mask() != region:
            self.setMask(region)
        self.changed.emit()
        self.update()

    def message(self, text=""):
        if text:
            self.timeout.start(3000)
        else:
            self.timeout.stop()
            text = ("拖动家具 · 滚轮缩放 · 拖空地平移 · Esc 取消" if self.width() < 520 else
                    "拖动家具或用方向键微调   ·   右键旋转   ·   滚轮缩放   ·   拖空地平移   ·   Esc 取消")
        self.hint.setToolTip(text)
        self.hint.setText(self.hint.fontMetrics().elidedText(text, Qt.ElideRight, self.hint.width()-12))

    def pick(self, index):
        if self.drag is not None:
            index = self.drag.index
        self.index = index
        self.bar.refresh(self.view.layout, index, bool(self.history), bool(self.redo_stack))
        self.update()
        if index >= 0 and self.view.frame.bounds(index).isEmpty():
            self.message("“已摆放”选中的家具不可见，可用方向键微调或移开遮挡物")

    def _hit(self, point):
        if not self.target.contains(point):
            return -1
        ratio = self.view.frame.image.width() / self.target.width()
        local = (point-self.target.topLeft())*ratio
        return self.view.frame.pick(local.x(), local.y())

    def _draw(self, draft):
        if draft != self.view.layout:
            # Bound the interactive raster cost, then redraw at full density on commit.
            frame = (self.original.frame if draft == self.original.layout else
                     scene.render(draft, min(1280, self.original.frame.image.width()), frame=False,
                                  **self.view.camera.projection))
            self._display(draft, frame)

    def _display(self, layout, frame):
        if frame is self.view.frame and layout is self.view.layout:
            return
        self.view.layout, self.view.frame = layout, frame
        self.view.position(self.base)
        self.target = self.view.rect.translated(-self.pos())
        self.changed.emit()
        self.update()

    def _end_drag(self):
        drag, self.drag = self.drag, None
        drag.finish()
        self._display(drag.layout, drag.frame)
        self._remember(drag.origin, drag.index)

    def _remember(self, before, index):
        if before != self.view.layout:
            self.history = self.history[-39:] + [(before, self.index)]
            self.redo_stack.clear()
            self.pick(index)

    def edit(self, operation, *args, index=None):
        if self.drag or self.pan:
            return
        before = self.view.layout
        try:
            self._draw(operation(before, *args))
            self.message()
            self._remember(before, self.index if index is None else index)
        except store.RoomError as error:
            self.message(str(error))

    def add(self, theme, fid):
        try:
            surface = scene.furniture(theme)[fid]["location"] == "NONE"
            self.edit(scene.add, theme, fid, index=-1 if surface else len(self.view.layout["items"]))
        except store.RoomError as error:
            self.message(str(error))

    def action(self, key):
        if key == "cancel":
            self.finished.emit(False)
            return
        if self.drag or self.pan:
            return
        layout, i = self.view.layout, self.index
        try:
            if key == "done":
                if layout != self.original.layout:
                    scene.validate_placement(layout)
                    width = self.original.frame.image.width()
                    frame = self.view.frame
                    if frame.image.width() != width:
                        frame = scene.render(layout, width, frame=False, **self.view.camera.projection)
                    store.select(layout)
                    self.original.layout, self.original.frame = layout, frame
                self.finished.emit(True)
            elif key == "save":
                from .dialog import save_named
                name = save_named(self, layout, self.name or store.catalog()[layout["theme"]]["name"])
                if name:
                    self.name = name
                    self.message(f"已保存到「我的方案」 · {name}")
            elif key in ("undo", "redo"):
                source, target = self.history, self.redo_stack
                if key == "redo":
                    source, target = target, source
                if source:
                    previous, index = source[-1]
                    self._draw(previous)
                    target.append((layout, self.index))
                    source.pop()
                    self.message()
                    self.pick(index)
            elif key == "reset":
                self.edit(lambda current: scene.default_layout(current["theme"]), index=-1)
            elif i >= 0:
                if key == "rotate":
                    self.edit(scene.rotate, i)
                elif key == "remove":
                    items = layout["items"]
                    obj = items[i]
                    if scene.furniture(obj["pack"])[obj["id"]]["location"] != "NONE":
                        self.edit(lambda d: dict(d, items=items[:i]+items[i+1:]), index=-1)
        except store.RoomError as error:
            self.message(str(error))
        self.setFocus(Qt.OtherFocusReason)

    def mousePressEvent(self, event):
        if not self.target.contains(event.position()):
            return
        self.setFocus(Qt.MouseFocusReason)
        button = event.button()
        if self.drag or self.pan:
            return
        i = self._hit(event.position())
        if button != Qt.MiddleButton:
            self.pick(i)
        if button == Qt.RightButton:
            self.action("rotate")
        elif button == Qt.LeftButton and i >= 0:
            self.drag = scene.Drag(self.view.layout, self.view.frame, i)
            self.drag_start = event.globalPosition()
            self.drag_width = self.target.width()
            self.setCursor(Qt.ClosedHandCursor)
        elif button in (Qt.LeftButton, Qt.MiddleButton) and self.target.width() > self.area.width():
            self.pan = (event.globalPosition().x(), self.view.camera.left, button)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag:
            delta = event.globalPosition()-self.drag_start
            try:
                feedback = self.drag.update(delta.x(), delta.y(), self.drag_width,
                                            min(1280, self.original.frame.image.width()),
                                            **self.view.camera.projection)
                self._display(self.drag.layout, self.drag.frame)
                if feedback or self.timeout.isActive():
                    self.message(feedback)
            except store.RoomError as error:
                self.message(str(error))
        elif self.pan:
            x, left, _ = self.pan
            self._place(self.target.width(), left+event.globalPosition().x()-x)
        else:
            grab = self._hit(event.position()) >= 0 or self.target.width() > self.area.width()
            self.setCursor(Qt.OpenHandCursor if grab else Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.LeftButton:
            self.mouseMoveEvent(event)
            self._end_drag()
        elif self.pan and event.button() == self.pan[2]:
            self.mouseMoveEvent(event)
            self.pan = None
        self.unsetCursor()

    def wheelEvent(self, event):
        if self.drag or self.pan or not self.target.contains(event.position()):
            return
        delta = event.angleDelta().y() or event.pixelDelta().y()
        scale = 1.16**max(-4, min(4, delta/120))
        width = max(self.minimum, min(self.maximum, self.target.width()*scale))
        x = event.globalPosition().x()
        self._place(width, x-(x-self.view.camera.left)*width/self.target.width())

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.action("cancel")
        elif event.modifiers() & Qt.ControlModifier:
            if key == Qt.Key_S and not event.isAutoRepeat():
                self.action("save")
        elif key in _STEPS and self.index >= 0:
            self.edit(scene.nudge, self.index, *_STEPS[key])
        elif key in (Qt.Key_Enter, Qt.Key_Return) and not event.isAutoRepeat():
            self.action("done")
        elif key == Qt.Key_Delete:
            self.action("remove")
        elif key == Qt.Key_R and not event.isAutoRepeat():
            self.action("rotate")
        elif key == Qt.Key_F and not (self.pan or self.drag):
            self._place(self.minimum, self.area.left())
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.finished.emit(False)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.fillRect(self.target, QColor(0, 0, 0, 1))
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        scene.paint_selection(painter, self.view.frame, self.index, self.target)
        painter.end()
