"""Qt controls for handing off a desktop pet's batch of files."""
from html import escape
from datetime import datetime
import os
from pathlib import Path
import sys
import uuid

from PySide6.QtCore import QEventLoop, QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDrag, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen,
                           QPolygon, QRegion)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from deskpet.animation.portraits import portrait
from deskpet.desktop.window_edges import raise_overlay


FILE_SHELF_MIME = "application/x-ark-desktop-pet-file-shelf"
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
    """返回设定像素字号和字重的字体副本。"""
    font = QFont(base)
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def draw_avatar(painter, box, image, fallback):
    """在指定范围内绘制角色头像，缺少贴图时改画替代图标。"""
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
        """返回设备卡片需要的显示尺寸。"""
        return QSize(240, 70)

    def paint(self, painter, option, index):
        """绘制列表中的设备头像、名称、网络地址与选中状态。"""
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
    """创建文件传输对话框共用的布局并设置边距。"""
    dialog.setWindowTitle("桌宠文件投递")
    dialog.setWindowFlag(Qt.WindowStaysOnTopHint)
    dialog.setStyleSheet(DIALOG_STYLE)
    dialog.setMinimumWidth(350)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(18, 16, 18, 15)
    layout.setSpacing(9)
    return layout


def label(text, parent, size, bold=False):
    """建立采用指定字号和字重的界面标签。"""
    widget = QLabel(text, parent)
    widget.setTextFormat(Qt.PlainText)
    widget.setFont(font_px(parent.font(), size, bold))
    return widget


class DevicePicker(QDialog):
    chosen = Signal(str)

    def __init__(self, devices, parent=None):
        """建立以角色头像和设备名称为主的接收方选择器。"""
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
        """刷新可接收设备列表，尽量保留仍有效的选择。"""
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
            item.setToolTip(f"<p>{escape(name)} · {escape(role)} · {escape(address)}<br>设备身份 {identity[:12]}</p>")
            item.setData(Qt.AccessibleTextRole, f"{name}，{role}，{detail}")
            self.devices.addItem(item)
            if identity == previous:
                self.devices.setCurrentItem(item)
        self.empty.setVisible(not devices)
        self.devices.setVisible(bool(devices))
        self.devices.setFixedHeight(min(5, len(devices))*70+4)
        self.adjustSize()

    def choose(self, item):
        """发出所选接收设备的唯一标识并关闭选择器。"""
        if self._chosen or not item:
            return
        self._chosen = True
        self.chosen.emit(item.data(Qt.UserRole)[0])
        self.accept()

    def showEvent(self, event):
        """每次显示设备选择器时重置已确认选择的标记。"""
        self._chosen = False
        super().showEvent(event)


class PairInvitation(QDialog):
    def __init__(self, local_name, local_id, request, parent=None):
        """创建互信邀请对话框，展示两端设备的名称和标识。"""
        super().__init__(parent)
        layout = dialog_layout(self)
        self.setWindowTitle("文件传输信任申请")
        self.setMinimumWidth(430)
        heading = label("请求与本机互信", self, 21, True)
        layout.addWidget(heading)
        for caption, name, identity in (("申请方", request.name, request.peer), ("本机", local_name, local_id)):
            layout.addWidget(label(f"{caption}　{name}", self, 15, True))
            detail = label(f"设备 ID　{identity}", self, 12)
            detail.setStyleSheet("color: #aed0d3")
            detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(detail)
        warning = label("同意后，双方可发送文件，收到的文件会自动保存。请只同意认识且预期的申请，打开文件前确认其来源。", self, 13)
        warning.setWordWrap(True)
        layout.addWidget(warning)
        buttons = QHBoxLayout()
        deny = QPushButton("拒绝", self)
        deny.clicked.connect(self.reject)
        self.allow = QPushButton("同意互信", self)
        self.allow.setObjectName("accept")
        self.allow.setAutoDefault(False)
        self.allow.clicked.connect(self.accept)
        buttons.addWidget(deny)
        buttons.addWidget(self.allow)
        layout.addLayout(buttons)
        deny.setDefault(True)
        deny.setFocus()


class TrustPanel(QWidget):
    changed = Signal()

    def __init__(self, trust, net, pairing, parent=None):
        """在局域网设置页中管理设备互信，复用当前传输会话。"""
        super().__init__(parent)
        self.trust, self.net, self.pairing = trust, net, pairing
        self.rows = self.online_rows = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.identity = label("", self, 13)
        self.identity.setObjectName("muted")
        self.identity.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.identity)

        def group(title, action):
            """将操作按钮和设备分组标题放在同一行。"""
            row = QHBoxLayout()
            row.addWidget(label(title, self, 16, True))
            row.addStretch()
            button = QPushButton(action, self)
            button.setAutoDefault(False)
            row.addWidget(button)
            layout.addLayout(row)
            devices = QListWidget(self)
            devices.setAccessibleName(title)
            devices.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            layout.addWidget(devices)
            return button, devices

        self.add, self.online = group("可申请互信的电脑", "申请互信")
        self.add.setObjectName("accept")
        self.add.clicked.connect(self.send_request)
        self.online.currentRowChanged.connect(self.update_button)
        self.no_candidates = label("", self, 14)
        self.no_candidates.setObjectName("empty")
        layout.addWidget(self.no_candidates)
        self.result = label("", self, 13)
        self.result.setObjectName("status")
        self.result.setWordWrap(True)
        self.result.hide()
        pairing.status.connect(self.show_status)
        layout.addWidget(self.result)
        self.revoke, self.devices = group("已信任的电脑", "撤回信任")
        self.revoke.clicked.connect(self.forget_selected)
        self.devices.currentRowChanged.connect(lambda row: self.revoke.setEnabled(row >= 0))
        self.empty = label("目前没有已信任的设备", self, 14)
        self.empty.setObjectName("empty")
        layout.addWidget(self.empty)
        warning = label("互信后，双方发送的文件会自动保存。请只信任熟悉的设备。连续 7 天未成功传输文件，互信将自动到期。", self, 13)
        warning.setObjectName("muted")
        warning.setWordWrap(True)
        layout.addWidget(warning)

    def show_status(self, message):
        """显示互信申请的反馈消息并同步可操作设备。"""
        self.result.setText(message)
        self.result.setVisible(bool(message))
        if self.isVisible():
            self.refresh()

    def update_button(self):
        """按设备选择与待确认状态更新申请按钮的文本和可用性。"""
        item = self.online.currentItem()
        pending = self.pairing.outgoing
        self.add.setText("等待对方确认" if pending else "申请互信")
        self.add.setEnabled(bool(item and not pending and item.flags() & Qt.ItemIsEnabled))

    def send_request(self):
        """向当前选中的候选设备发起互信申请。"""
        item = self.online.currentItem()
        if item:
            self.pairing.request(item.data(Qt.UserRole))
            self.update_button()

    def refresh(self):
        """同步本机身份、候选设备和互信列表，更新时尝试保留选中项。"""
        local = self.net.identity
        self.identity.setText(f"本机设备 ID　{local}" if local else "")
        self.identity.setVisible(bool(local))
        self.no_candidates.setText("暂无可申请的在线电脑" if local else "开启局域网穿屏后可发现附近的电脑")
        rows = self.trust.entries()
        trusted = {key for key, _, _ in rows}
        pending = self.pairing.outgoing
        incoming = self.pairing.incoming
        online = sorted((p.name, key, p.address.toString().removeprefix("::ffff:"),
                         "已申请 · 等待确认" if pending and pending.peer == key else
                         "待处理的来访申请" if incoming and incoming.peer == key else "")
                        for key, p in self.net.file_devices().items() if local and key != local and key not in trusted)
        if online != self.online_rows:
            selected = self.online.currentItem()
            previous = selected.data(Qt.UserRole) if selected else None
            self.online_rows = online
            self.online.clear()
            for name, key, address, state in online:
                item = QListWidgetItem(f"{name}　{state or address}\n设备 ID　{key}", self.online)
                item.setData(Qt.UserRole, key)
                if state:
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
                elif key == previous:
                    self.online.setCurrentItem(item)
            self.fit_list(self.online)
            self.online.setVisible(bool(online))
            self.no_candidates.setVisible(not online)
        if pending:
            self.result.setText(f"已向 {pending.name} 申请互信，等待对方确认。")
            self.result.show()
        elif not local:
            self.result.clear()
            self.result.hide()
        self.update_button()
        if rows == self.rows:
            return
        self.rows = rows
        selected = self.devices.currentItem()
        previous = selected.data(Qt.UserRole) if selected else None
        self.devices.clear()
        for peer, name, expires in rows:
            deadline = datetime.fromtimestamp(expires).strftime("%Y-%m-%d %H:%M")
            item = QListWidgetItem(f"{name}  ·  {peer}\n有效至 {deadline}", self.devices)
            item.setData(Qt.UserRole, peer)
            if peer == previous:
                self.devices.setCurrentItem(item)
        self.fit_list(self.devices)
        self.empty.setVisible(not rows)
        self.devices.setVisible(bool(rows))
        self.revoke.setEnabled(self.devices.currentRow() >= 0)

    @staticmethod
    def fit_list(devices):
        """为一台或两台电脑留出完整行高，更多设备在列表内滚动。"""
        if devices.count():
            devices.setFixedHeight(min(2, devices.count()) * devices.sizeHintForRow(0) + 10)

    def forget_selected(self):
        """撤回选中设备的互信记录并更新界面。"""
        item = self.devices.currentItem()
        if item is not None:
            self.pairing.cancel(item.data(Qt.UserRole))
            self.trust.revoke(item.data(Qt.UserRole))
            self.result.hide()
            self.changed.emit()
            self.refresh()


def overlay_flags():
    """返回文件浮层使用的无边框、置顶工具窗口标志。"""
    return Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


def prepare_overlay(widget):
    """为文件浮层启用透明背景和非激活显示。"""
    widget.setAttribute(Qt.WA_TranslucentBackground)
    widget.setAttribute(Qt.WA_ShowWithoutActivating)
    if sys.platform == "darwin":
        widget.setAttribute(Qt.WA_MacAlwaysShowToolWindow)


class DiscardCorner(QWidget):
    """One drag-scoped drop target on each desktop's available top-right corner."""
    def __init__(self, screen, token):
        """在指定屏幕创建当前拖拽令牌专用的三角丢弃区。"""
        super().__init__(None, overlay_flags() | Qt.NoDropShadowWindowHint)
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
        """判断拖动事件是否携带当前丢弃区接受的文件架令牌。"""
        data = event.mimeData()
        return (data.hasFormat(FILE_SHELF_MIME) and bytes(data.data(FILE_SHELF_MIME)) == self.token
                and self.triangle.containsPoint(event.position().toPoint(), Qt.OddEvenFill))

    def dragEnterEvent(self, event):
        """在匹配本次拖拽时接受进入丢弃区的事件。"""
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        """根据命中区域和拖拽令牌更新三角区的高亮和接受状态。"""
        self.hovering = self.owns(event)
        if self.hovering:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()
        self.update()

    def dragLeaveEvent(self, event):
        """清除拖离三角丢弃区后的高亮。"""
        self.hovering = False
        self.update()
        event.accept()

    def dropEvent(self, event):
        """接受属于当前拖拽的丢弃请求并记录丢弃结果。"""
        if self.owns(event):
            self.discarded = True
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def paintEvent(self, event):
        """绘制丢弃区的红色三角形及拖拽悬停反馈。"""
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
    """在指定区域绘制文件页图标与文字线条。"""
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


def mac_file_drag(paths, token):
    """尝试使用 Cocoa 发起文件拖放，并返回拖放结果或 Qt 回退信号。"""
    import ctypes as ct
    from deskpet.animation.rig import load_library

    lib = load_library()
    lib.pet_begin_file_drag.argtypes = [ct.POINTER(ct.c_char_p), ct.c_int, ct.c_char_p]
    lib.pet_begin_file_drag.restype = ct.c_void_p
    lib.pet_file_drag_result.argtypes = [ct.c_void_p]
    lib.pet_release_file_drag.argtypes = [ct.c_void_p]
    lib.pet_release_file_drag.restype = None
    names = (ct.c_char_p * len(paths))(*(os.fsencode(path.absolute()) for path in paths))
    session = lib.pet_begin_file_drag(names, len(paths), token)
    if not session:
        return None
    try:
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if lib.pet_file_drag_result(session) >= 0 else None)
        timer.start(32)
        if lib.pet_file_drag_result(session) < 0:
            loop.exec()
        timer.stop()
        return Qt.CopyAction if lib.pet_file_drag_result(session) > 0 else Qt.IgnoreAction
    finally:
        lib.pet_release_file_drag(session)


class FileShelf(QWidget):
    clicked = Signal()
    discarded = Signal()
    cancelled = Signal()
    exported = Signal()
    dragActiveChanged = Signal()
    saveRequested = Signal()
    resumeRequested = Signal()

    def __init__(self):
        """创建文件浮条、取消按钮、悬停提示及保存和续传菜单项。"""
        super().__init__(None, overlay_flags() | Qt.NoDropShadowWindowHint)
        prepare_overlay(self)
        self.paths = ()
        self.summary = ""
        self.progress = None
        self.cancellable = False
        self._press = None
        self._pressed_hint = ""
        self._hint_needs_layout = False
        self.dragging = False
        self._retired = False
        self.resume_action = self.addAction("继续发送")
        self.resume_action.triggered.connect(self.resumeRequested)
        self.resume_action.setVisible(False)
        self.resume_action.setEnabled(False)
        self.save_action = self.addAction("保存到下载")
        self.save_action.triggered.connect(self.saveRequested)
        self.save_action.setEnabled(False)
        self.setContextMenuPolicy(Qt.ActionsContextMenu)
        self.send_hint = QLabel("", self, Qt.ToolTip | Qt.FramelessWindowHint |
                                Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.send_hint.setAttribute(Qt.WA_ShowWithoutActivating)
        self.send_hint.setStyleSheet("background: #24363b; color: #eff6f8; border-radius: 5px; padding: 3px 8px;")
        self.send_hint.hide()
        self.setCursor(Qt.PointingHandCursor)
        self.cancel_button = QPushButton("×", self)
        self.cancel_button.setAccessibleName("取消传输")
        self.cancel_button.setToolTip("取消传输")
        self.cancel_button.setStyleSheet("QPushButton {border: none; border-radius: 9px; color: #cee0e1; background: #374b52; font-size: 15px;} QPushButton:hover {background: #884b54;}")
        self.cancel_button.setFixedSize(20, 20)
        self.cancel_button.clicked.connect(self.cancelled)
        self.cancel_button.hide()
        self.resize(80, 30)

    def set_content(self, paths, description="", progress=None, cancellable=False, offered_names=(), *,
                    action_hint="", saving=False, can_resume=False):
        """更新文件名、额外文件数、传输进度和当前可用操作。"""
        self.paths = tuple(Path(p) for p in paths)
        self.progress = None if progress is None else min(1., max(0., progress))
        self.cancellable = cancellable
        if self.send_hint.text() != action_hint:
            self.send_hint.setText(action_hint)
            self._hint_needs_layout = True
        self.save_action.setEnabled(bool(self.paths) and not saving)
        self.resume_action.setEnabled(can_resume)
        self.resume_action.setVisible(can_resume)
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
        self.setAccessibleDescription("。".join(x for x in
            (description, action_hint, "右键可继续发送" if can_resume else "") if x))
        self.setToolTip(f"<p>{escape(name + extra)}</p>" if name != shortened else "")

        self.resize(33 + metrics.horizontalAdvance(self.summary) + (28 if cancellable else 10), 30)
        self.cancel_button.move(self.width()-25, 5)
        self.cancel_button.setVisible(cancellable)
        self.update_hint()
        self.update()

    def update_hint(self):
        """根据悬停、拖动和屏幕空间决定是否显示操作提示及其位置。"""
        hint = self.send_hint
        if not hint.text() or self.dragging or not self.isVisible() or not self.underMouse():
            hint.hide()
            return
        if self._hint_needs_layout:
            hint.adjustSize()
            self._hint_needs_layout = False
        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry()
        x = self.x() + (self.width() - hint.width()) // 2
        y = self.y() - hint.height() - 3
        if y < bounds.top():
            y = self.geometry().bottom() + 3
        hint.move(max(bounds.left(), min(x, bounds.right() + 1 - hint.width())), y)
        hint.show()

    def enterEvent(self, event):
        """在指针进入浮条时刷新操作提示。"""
        super().enterEvent(event)
        self.update_hint()

    def leaveEvent(self, event):
        """在指针离开时隐藏文件操作提示。"""
        self.send_hint.hide()
        super().leaveEvent(event)

    def moveEvent(self, event):
        """浮条移动后重新定位操作提示。"""
        super().moveEvent(event)
        self.update_hint()

    def hideEvent(self, event):
        """在文件浮条隐藏时同时隐藏其操作提示。"""
        self.send_hint.hide()
        super().hideEvent(event)

    def place(self, pet, stack_offset=0):
        """把浮条安排在角色或其按钮上方，并限制在对应的显示屏内。"""
        area = pet.display.availableGeometry()
        if (pet.mode in ("walk", "hover", "cross", "enter", "exit", "portal-enter", "portal-exit")
                and not pet.control.depth and not pet.control.jump):
            # The rig measures its full standing height over a walking cycle.
            # A moving hand, ear, or packet should never steer the label.
            center = round(pet.root.x())
            top = round(area.bottom() - 6 - pet.rig.standing_height)
            if not pet.badge_rect.isEmpty():
                top -= pet.badge_rect.height()+3
        else:
            bounds = pet.body_region.boundingRect().translated(pet.pos())
            center, top = bounds.center().x(), bounds.top()
        for rect in (pet.badge_rect, pet.media_hover_bridge):
            if not rect.isEmpty():
                top = min(top, pet.y()+rect.top())
        x = min(max(area.left(), center-self.width()//2), max(area.left(), area.right()+1-self.width()))
        y = max(area.top(), min(top-4, area.bottom()+1)-self.height()-stack_offset)
        if self.x() != x or self.y() != y:
            self.move(x, y)

    def resizeEvent(self, event):
        """按圆角外形更新浮条的窗口命中区域。"""
        super().resizeEvent(event)
        # Leave the transparent corners to the desktop. The slightly wider
        # mask includes the antialiased outline inset one pixel in paintEvent.
        outline = QPainterPath()
        outline.addRoundedRect(QRectF(self.rect()), 8, 8)
        self.setMask(QRegion(outline.toFillPolygon().toPolygon()))

    def paintEvent(self, event):
        """绘制文件浮条、名称、图标和可选的传输进度。"""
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
        """记录鼠标左键按下的位置和当时对应的操作提示。"""
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._pressed_hint = self.send_hint.text()
            event.accept()

    def mouseMoveEvent(self, event):
        """当左键移动超过系统拖拽阈值时开始拖出文件。"""
        if (self._press is not None and event.buttons() & Qt.LeftButton
                and (event.globalPosition().toPoint()-self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            self.start_drag()

    def mouseReleaseEvent(self, event):
        """在鼠标仍位于浮条且操作语义未变时发出点击信号。"""
        if self._press is not None and event.button() == Qt.LeftButton:
            self._press = None
            if self.rect().contains(event.position().toPoint()) and self._pressed_hint == self.send_hint.text():
                self.clicked.emit()
            event.accept()

    def retire(self):
        """隐藏已移除的浮条，等正在进行的系统拖放结束后销毁。"""
        self._retired = True
        self.hide()
        if not self.dragging:
            self.deleteLater()

    def start_drag(self):
        """发起携带本地文件 URL 的拖放，并按导出、丢弃或取消处理浮条。"""
        if self.dragging or self._retired or not self.save_action.isEnabled():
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
            self.send_hint.hide()
            self.setWindowOpacity(0.)
            self.dragActiveChanged.emit()
            for corner in corners:
                corner.show()
                raise_overlay(corner)
            action = mac_file_drag(payload, token) if available and QApplication.platformName() == "cocoa" else None
            if action is None:
                action = drag.exec(Qt.CopyAction | Qt.LinkAction, Qt.CopyAction)
            discarded = any(corner.discarded for corner in corners)
            if not self._retired and self.paths == payload:
                if discarded:
                    self.discarded.emit()
                elif available and action != Qt.IgnoreAction:
                    self.exported.emit()
        finally:
            self.dragging = False
            for corner in corners:
                corner.hide()
                corner.deleteLater()
            drag.deleteLater()
            if self._retired:
                self.deleteLater()
            else:
                self.setWindowOpacity(1.)
                self.dragActiveChanged.emit()
                self.update_hint()
