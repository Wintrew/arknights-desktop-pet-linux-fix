"""Qt controls for handing off a desktop pet's batch of files."""
from html import escape
import os
from pathlib import Path
import sys
import uuid

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (QColor, QDrag, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygon, QRegion)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from roster import ROSTER


FILE_SHELF_MIME = "application/x-ark-desktop-pet-file-shelf"
PORTRAITS = Path(__file__).resolve().parent / "assets" / "portraits"
INK = QColor("#eff6f8")
MUTED = QColor("#acc3c8")
ACCENT = QColor("#81e1dc")
DIALOG_STYLE = """
QDialog {background: #19262d; color: #eff6f8;}
QLabel {color: #eff6f8; background: transparent;}
QListWidget {background: #19262d; border: none; outline: none; color: #eff6f8;}
QScrollBar:vertical {background: transparent; width: 6px;}
QScrollBar::handle:vertical {background: #4d646b; border-radius: 3px; min-height: 22px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height: 0;}
QPushButton {background: #2a3c43; color: #dae8eb; padding: 7px 16px; border: 1px solid #465b62; border-radius: 7px;}
QPushButton:hover {background: #344c54;}
QPushButton:focus {border: 1px solid #81e1dc;}
QPushButton#accept {background: #81e1dc; color: #112b2e; font-weight: bold; border: none;}
QPushButton#accept:hover {background: #a1f1e9;}
"""


def font_px(base, size, bold=False):
    font = QFont(base)
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def portrait(role):
    profile = ROSTER.get(role)
    return QPixmap(str(PORTRAITS / (profile.asset + ".png"))) if profile else QPixmap()


def draw_avatar(painter, box, image, fallback):
    path = QPainterPath()
    path.addRoundedRect(box, box.width()*.23, box.width()*.23)
    painter.save()
    painter.setClipPath(path)
    painter.fillRect(box, QColor("#42575c"))
    if not image.isNull():
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(box.toRect(), image)
    else:
        painter.setPen(INK)
        painter.drawText(box, Qt.AlignCenter, fallback[:1])
    painter.restore()


class DeviceRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(240, 70)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = option.rect.adjusted(1, 2, -3, -2)
        active = bool(option.state & (QStyle.State_Selected | QStyle.State_MouseOver))
        painter.setPen(QPen(ACCENT if active else QColor("#35464c"), 1))
        painter.setBrush(QColor("#294147" if active else "#233239"))
        painter.drawRoundedRect(QRectF(rect), 11, 11)
        _, name, role, detail = index.data(Qt.UserRole)
        avatar = QRectF(rect.left()+9, rect.top()+7, 52, 52)
        draw_avatar(painter, avatar, index.data(Qt.DecorationRole), name)
        text = rect.adjusted(74, 9, -30, -8)
        painter.setPen(INK)
        painter.setFont(font_px(option.font, 16, True))
        painter.drawText(text, Qt.AlignTop, painter.fontMetrics().elidedText(name, Qt.ElideRight, text.width()))
        painter.setPen(MUTED)
        painter.setFont(font_px(option.font, 12))
        caption = "  ·  ".join(x for x in (detail, role) if x)
        painter.drawText(text, Qt.AlignBottom, painter.fontMetrics().elidedText(caption, Qt.ElideRight, text.width()))
        y = rect.center().y()
        x = rect.right()-17
        painter.setPen(QPen(ACCENT if active else MUTED, 1.6, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x-2, y-4), QPointF(x+2, y))
        painter.drawLine(QPointF(x+2, y), QPointF(x-2, y+4))
        painter.restore()


def dialog_layout(dialog):
    dialog.setWindowTitle("桌宠文件投递")
    dialog.setWindowFlag(Qt.WindowStaysOnTopHint)
    dialog.setStyleSheet(DIALOG_STYLE)
    dialog.setMinimumWidth(350)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(18, 16, 18, 15)
    layout.setSpacing(9)
    return layout


def label(text, parent, size, bold=False):
    widget = QLabel(text, parent)
    widget.setTextFormat(Qt.PlainText)
    widget.setFont(font_px(parent.font(), size, bold))
    return widget


class DevicePicker(QDialog):
    chosen = Signal(str)

    def __init__(self, devices, parent=None):
        super().__init__(parent)
        layout = dialog_layout(self)
        layout.addWidget(label("选择接收设备", self, 21, True))
        self.devices = QListWidget(self)
        self.devices.setMouseTracking(True)
        self.devices.setItemDelegate(DeviceRow(self.devices))
        self.devices.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.devices.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.devices.setAccessibleName("接收设备")
        self.devices.setCursor(Qt.PointingHandCursor)
        self.devices.itemClicked.connect(self.choose)
        self.devices.itemActivated.connect(self.choose)
        layout.addWidget(self.devices)
        self.empty = label("正在等待开启局域网穿屏的设备…", self, 14)
        layout.addWidget(self.empty)
        self._devices = None
        self._chosen = False
        self.set_devices(devices)

    def set_devices(self, devices):
        devices = tuple(sorted(devices, key=lambda d: (d[1].casefold(), d[3], d[0])))
        if self._devices == devices:
            return
        self._devices = devices
        current = self.devices.currentItem()
        previous = current.data(Qt.UserRole)[0] if current else None
        self.devices.clear()
        for identity, name, role, address in devices:
            detail = address
            if sum(n == name and a == address for _, n, _, a in devices) > 1:
                detail = f"{identity[:6]} · {address}"
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, (identity, name, role, detail))
            item.setData(Qt.DecorationRole, portrait(role))
            item.setToolTip(f"{name} · {role} · {detail}")
            item.setData(Qt.AccessibleTextRole, f"{name}，{role}，{detail}")
            self.devices.addItem(item)
            if identity == previous:
                self.devices.setCurrentItem(item)
        self.empty.setVisible(not devices)
        self.devices.setVisible(bool(devices))
        self.devices.setFixedHeight(min(5, len(devices))*70+4)
        self.adjustSize()

    def choose(self, item):
        if self._chosen or not item:
            return
        self._chosen = True
        self.chosen.emit(item.data(Qt.UserRole)[0])
        self.accept()

    def showEvent(self, event):
        self._chosen = False
        super().showEvent(event)


def byte_size(size):
    for unit, divisor in (("GB", 1000**3), ("MB", 1000**2), ("kB", 1000)):
        if size >= divisor:
            return f"{size/divisor:.1f} {unit}"
    return f"{size} B"


class ReceiveOffer(QDialog):
    def __init__(self, sender, role, files, parent=None):
        super().__init__(parent)
        files = tuple(files)
        layout = dialog_layout(self)
        header = QHBoxLayout()
        icon = QLabel(self)
        pixmap = QPixmap(104, 104)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        draw_avatar(painter, QRectF(pixmap.rect()), portrait(role), sender)
        painter.end()
        pixmap.setDevicePixelRatio(2.)
        icon.setPixmap(pixmap)
        header.addWidget(icon)
        copy = QVBoxLayout()
        title = label(f"{sender} 想发送文件", self, 17, True)
        title.setWordWrap(True)
        copy.addWidget(title)
        copy.addWidget(label(f"{len(files)} 个文件  ·  {byte_size(sum(size for _, size in files))}", self, 13))
        header.addLayout(copy, 1)
        layout.addLayout(header)
        self.files = QListWidget(self)
        self.files.setAccessibleName("待接收的文件")
        self.files.setSelectionMode(QAbstractItemView.NoSelection)
        self.files.setTextElideMode(Qt.ElideMiddle)
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for name, size in files:
            item = QListWidgetItem(name, self.files)
            item.setSizeHint(QSize(200, 26))
            item.setToolTip(f"{name} · {byte_size(size)}")
        self.files.setFixedHeight(min(5, len(files))*26+4)
        layout.addWidget(self.files)
        buttons = QHBoxLayout()
        buttons.addStretch()
        reject = QPushButton("拒绝", self)
        reject.clicked.connect(self.reject)
        buttons.addWidget(reject)
        accept = QPushButton("接收", self)
        accept.setObjectName("accept")
        accept.setAutoDefault(False)
        accept.clicked.connect(self.accept)
        buttons.addWidget(accept)
        reject.setDefault(True)
        layout.addLayout(buttons)
        self.resize(350, self.sizeHint().height())


def overlay_flags():
    return Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


def prepare_overlay(widget):
    widget.setAttribute(Qt.WA_TranslucentBackground)
    widget.setAttribute(Qt.WA_ShowWithoutActivating)
    if sys.platform == "darwin":
        widget.setAttribute(Qt.WA_MacAlwaysShowToolWindow)


class DiscardCorner(QWidget):
    """One drag-scoped drop target on each desktop's available top-right corner."""
    def __init__(self, screen, token):
        super().__init__(None, overlay_flags())
        prepare_overlay(self)
        self.token = token
        self.discarded = self.hovering = False
        self.setAcceptDrops(True)
        self.setAccessibleName("从文件架移除")
        area = screen.availableGeometry()
        side = min(128, area.width(), area.height())
        self.setGeometry(area.right()-side+1, area.top(), side, side)
        self.triangle = QPolygon([QPoint(0, 0), QPoint(side, 0), QPoint(side, side)])
        self.setMask(QRegion(self.triangle))

    def owns(self, event):
        data = event.mimeData()
        return (data.hasFormat(FILE_SHELF_MIME) and bytes(data.data(FILE_SHELF_MIME)) == self.token
                and self.triangle.containsPoint(event.position().toPoint(), Qt.OddEvenFill))

    def dragEnterEvent(self, event):
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        self.hovering = self.owns(event)
        if self.hovering:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()
        self.update()

    def dragLeaveEvent(self, event):
        self.hovering = False
        self.update()
        event.accept()

    def dropEvent(self, event):
        if self.owns(event):
            self.discarded = True
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#dc4650" if self.hovering else "#ad3948"))
        p.drawPolygon(self.triangle)
        p.setPen(QPen(QColor("#ffecec"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width()-30, 21
        p.drawLine(x-8, y-6, x+8, y-6)
        p.drawLine(x-3, y-9, x+3, y-9)
        p.drawRoundedRect(QRectF(x-5.5,y-3.5,11,13), 2, 2)
        p.setFont(font_px(self.font(), 12, True))
        p.drawText(QRect(self.width()-71, 35, 65, 22), Qt.AlignCenter, "移出文件架")
        p.end()


def file_glyph(p, rect):
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width()/24, rect.height()/24)
    outline = QPainterPath()
    outline.moveTo(5, 2)
    outline.lineTo(14, 2)
    outline.lineTo(20, 8)
    outline.lineTo(20, 21)
    outline.quadTo(20, 22, 19, 22)
    outline.lineTo(5, 22)
    outline.quadTo(4, 22, 4, 21)
    outline.lineTo(4, 3)
    outline.quadTo(4, 2, 5, 2)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(INK, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(outline)
    p.drawLine(14, 3, 14, 8)
    p.drawLine(14, 8, 19, 8)
    p.setPen(QPen(ACCENT, 1.6, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(8, 13, 16, 13)
    p.drawLine(8, 17, 13, 17)
    p.restore()


class FileShelf(QWidget):
    clicked = Signal()
    discarded = Signal()
    cancelled = Signal()
    exported = Signal()

    def __init__(self):
        super().__init__(None, overlay_flags() | Qt.NoDropShadowWindowHint)
        prepare_overlay(self)
        self.paths = ()
        self.summary = ""
        self.progress = None
        self.cancellable = False
        self._press = None
        self.dragging = False
        self._retired = False
        self.setCursor(Qt.PointingHandCursor)
        self.cancel_button = QPushButton("×", self)
        self.cancel_button.setAccessibleName("取消传输")
        self.cancel_button.setToolTip("取消传输")
        self.cancel_button.setStyleSheet("QPushButton {border: none; border-radius: 9px; color: #cee0e1; background: #374b52; font-size: 15px;} QPushButton:hover {background: #884b54;}")
        self.cancel_button.setFixedSize(20, 20)
        self.cancel_button.clicked.connect(self.cancelled)
        self.cancel_button.hide()
        self.resize(80, 30)

    def set_content(self, paths, description="", progress=None, cancellable=False, offered_names=()):
        self.paths = tuple(Path(p) for p in paths)
        self.progress = None if progress is None else min(1., max(0., progress))
        self.cancellable = cancellable
        # Offered names describe an incoming batch before any file is ready to drag.
        first = self.paths[0].name if self.paths else next(iter(offered_names), "")
        count = len(self.paths) or len(offered_names)
        extra = f" +{count-1}件" if count > 1 else ""
        name = first.replace("\r", " ").replace("\n", " ")
        metrics = QFontMetrics(font_px(self.font(), 12))
        suffix_width = metrics.horizontalAdvance(extra)
        shortened = metrics.elidedText(name, Qt.ElideMiddle, 164-suffix_width)
        self.summary = shortened + extra
        self.setAccessibleName(name + extra)
        self.setAccessibleDescription(description)
        self.setToolTip(f"<p>{escape(name + extra)}</p>" if name != shortened else "")

        self.resize(33 + metrics.horizontalAdvance(self.summary) + (28 if cancellable else 10), 30)
        self.cancel_button.move(self.width()-25, 5)
        self.cancel_button.setVisible(cancellable)
        self.update()

    def place(self, pet, stack_offset=0):
        area = pet.display.availableGeometry()
        if pet.mode in ("walk", "hover", "cross", "enter", "exit", "portal-enter", "portal-exit"):
            # The rig measures its full standing height over a walking cycle.
            # A moving hand, ear, or packet should never steer the label.
            center = round(pet.root.x())
            top = round(area.bottom() - 6 - pet.rig.standing_height)
            if not pet.name_rect.isEmpty():
                top -= 25
        else:
            bounds = pet.body_region.boundingRect().translated(pet.pos())
            center, top = bounds.center().x(), bounds.top()
        for rect in (pet.name_rect, pet.media_hover_bridge):
            if not rect.isEmpty():
                top = min(top, pet.y()+rect.top())
        x = min(max(area.left(), center-self.width()//2), max(area.left(), area.right()+1-self.width()))
        y = max(area.top(), min(top-4, area.bottom()+1)-self.height()-stack_offset)
        if self.x() != x or self.y() != y:
            self.move(x, y)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Leave the transparent corners to the desktop. The slightly wider
        # mask includes the antialiased outline inset one pixel in paintEvent.
        outline = QPainterPath()
        outline.addRoundedRect(QRectF(self.rect()), 8, 8)
        self.setMask(QRegion(outline.toFillPolygon().toPolygon()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        body = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor("#576e73"), 1))
        p.setBrush(QColor(25, 39, 46, 248))
        p.drawRoundedRect(body, 9, 9)
        ring = QRectF(6, 5, 20, 20)
        p.setPen(QPen(QColor("#476065"), 2 if self.progress is not None else 1))
        p.setBrush(QColor("#2e444b"))
        p.drawEllipse(ring)
        if self.progress is not None and self.progress > 0:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ACCENT, 2.4, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, 90*16, -round(5760*self.progress))
        file_glyph(p, QRectF(10, 8, 12, 14))
        box = self.rect().adjusted(33, 0, -28 if self.cancellable else -10, 0)
        p.setFont(font_px(self.font(), 12))
        p.setPen(INK)
        p.drawText(box, Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine, self.summary)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            event.accept()

    def mouseMoveEvent(self, event):
        if (self._press is not None and event.buttons() & Qt.LeftButton
                and (event.globalPosition().toPoint()-self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            self.start_drag()

    def mouseReleaseEvent(self, event):
        if self._press is not None and event.button() == Qt.LeftButton:
            self._press = None
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
            event.accept()

    def retire(self):
        self._retired = True
        self.hide()
        if not self.dragging:
            self.deleteLater()

    def start_drag(self):
        if self.dragging or self._retired or not self.paths:
            return
        payload = self.paths
        token = uuid.uuid4().hex.encode("ascii")
        mime = QMimeData()
        available = all(p.is_file() for p in payload)
        if available:
            mime.setUrls([QUrl.fromLocalFile(os.fspath(p.absolute())) for p in payload])
        mime.setData(FILE_SHELF_MIME, token)
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(QPoint(16, 15))
        corners = [DiscardCorner(s, token) for s in QGuiApplication.screens()]
        self.dragging = True
        try:
            for corner in corners:
                corner.show()
                corner.raise_()
            action = drag.exec(Qt.CopyAction, Qt.CopyAction)
            discarded = any(corner.discarded for corner in corners)
        finally:
            self.dragging = False
            for corner in corners:
                corner.hide()
                corner.deleteLater()
            drag.deleteLater()
        if self._retired:
            self.deleteLater()
        elif self.paths == payload:
            if discarded:
                self.discarded.emit()
            elif available and action == Qt.CopyAction:
                self.exported.emit()
