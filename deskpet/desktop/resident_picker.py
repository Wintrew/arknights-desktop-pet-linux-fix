"""Choose the locally installed operators who stay on the desktop."""
from PySide6.QtCore import QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidgetItem,
    QPushButton, QSizePolicy, QVBoxLayout,
)

from deskpet.animation.portraits import portrait
from deskpet.animation.role_assets import installed_roles
from deskpet.animation.roster import matches_role
from deskpet.desktop.residents import MAX_RESIDENTS
from deskpet.desktop.role_cards import PortraitList, icon
from deskpet.network.file_widgets import ACCENT, DIALOG_STYLE, INK, MUTED, draw_avatar, font_px, label


STYLE = DIALOG_STYLE + """
QLineEdit {background: #23363f; color: #eff6f8; border: 1px solid #425a64;
           border-radius: 7px; padding: 6px 9px; font-size: 14px;}
QLineEdit:focus {border-color: #81e1dc;}
QLabel#count {color: #85e7df; background: #234449; border-radius: 8px; padding: 3px 9px;}
QLabel#muted {color: #adc1c8;}
QPushButton {font-size: 14px;}
QPushButton#accept:disabled {background: #294249; color: #91aaad;}
"""


class ResidentSlot(QPushButton):
    """A compact, removable portrait that stays visible while filtering the grid."""

    def __init__(self, primary):
        super().__init__()
        self.primary = primary
        self.setAutoDefault(False)
        self.setFixedHeight(64)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def display(self, name, image):
        self.name, self.image = name, image
        description = f"{name}（当前主控）" if self.primary else f"移除{name}" if name else "搜索干员"
        self.setAccessibleName(description)
        self.setToolTip(description)
        self.setEnabled(not self.primary)
        self.setCursor(Qt.ArrowCursor if self.primary else Qt.PointingHandCursor)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        active = self.hasFocus() or (self.isEnabled() and self.underMouse())
        edge = ACCENT if active else QColor("#4d837f" if self.primary else "#435c65")
        painter.setPen(QPen(edge, 1.5 if active else 1, Qt.SolidLine if self.name else Qt.DashLine))
        painter.setBrush(QColor("#234449" if self.primary else "#2f474f" if active else "#21333c"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        if self.name:
            size = 44 if self.width() >= 155 else 34
            draw_avatar(painter, QRectF(10, (self.height()-size)/2, size, size), self.image, self.name)
            text = self.rect().adjusted(size+18, 9, -7, -9)
            painter.setFont(font_px(self.font(), 14, True))
            painter.setPen(INK)
            painter.drawText(text, Qt.AlignLeft | Qt.AlignTop,
                             painter.fontMetrics().elidedText(self.name, Qt.ElideRight, text.width()))
            painter.setPen(ACCENT if self.primary else MUTED)
            painter.setFont(font_px(self.font(), 12))
            painter.drawText(text, Qt.AlignLeft | Qt.AlignBottom, "当前主控" if self.primary else "×  移除")
        else:
            painter.setPen(MUTED)
            painter.setFont(font_px(self.font(), 13))
            painter.drawText(self.rect(), Qt.AlignCenter, "＋  添加干员")
        painter.end()


class ResidentPicker(QDialog):
    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self.initial = tuple(desktop.resident_roles)
        self.selected = list(self.initial)
        self.setWindowTitle("明日方舟桌宠 · 常驻干员")
        self.setModal(True)
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(11)

        header = QHBoxLayout()
        header.addWidget(label("常驻干员", self, 20, True))
        self.count = label("", self, 13, True)
        self.count.setObjectName("count")
        header.addWidget(self.count)
        hint = label("双击桌面上的常驻干员可切换主控", self, 12)
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        hint.setWordWrap(True)
        header.addWidget(hint, 1)
        layout.addLayout(header)

        slots = QHBoxLayout()
        self.cards = [ResidentSlot(index == 0) for index in range(MAX_RESIDENTS)]
        for index, card in enumerate(self.cards):
            card.clicked.connect(lambda checked=False, i=index: self.edit_slot(i))
            slots.addWidget(card, 1)
        layout.addLayout(slots)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.addAction(icon("搜索"), QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索已安装干员")
        self.search.setPlaceholderText("搜索已安装干员")
        filters.addWidget(self.search, 1)
        self.matches = label("", self, 13)
        self.matches.setObjectName("muted")
        filters.addWidget(self.matches)
        layout.addLayout(filters)

        self.roles = PortraitList()
        self.roles.setAccessibleName("已安装干员，可多选")
        self.roles.setSelectionMode(QAbstractItemView.MultiSelection)
        self.items = {}
        for name in installed_roles():
            item = QListWidgetItem(name, self.roles)
            item.setData(Qt.DecorationRole, portrait(name))
            item.setToolTip(name)
            self.items[name] = item
        self.empty = QLabel("没有匹配的已安装干员")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setObjectName("muted")
        QVBoxLayout(self.roles.viewport()).addWidget(self.empty)
        layout.addWidget(self.roles, 1)

        footer = QHBoxLayout()
        self.message = label("", self, 12)
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = QPushButton("应用")
        self.apply_button.setObjectName("accept")
        self.apply_button.clicked.connect(self.apply)
        for button in (self.cancel_button, self.apply_button):
            button.setAutoDefault(False)
            button.setMinimumWidth(86)
            footer.addWidget(button)
        layout.addLayout(footer)

        self.roles.itemSelectionChanged.connect(self.selection_changed)
        self.search.textChanged.connect(self.filter_roles)
        self.filter_roles("")
        self.refresh()
        self.search.setFocus()
        area = (parent or self).screen().availableGeometry()
        self.setMinimumWidth(min(390, area.width()-24))
        self.resize(min(618, area.width()-24), min(592, area.height()-54))
        self.move(area.center() - self.rect().center())

    def filter_roles(self, text):
        query = text.strip().casefold()
        count = 0
        with QSignalBlocker(self.roles):
            for name, item in self.items.items():
                match = matches_role(name, query)
                item.setHidden(not match)
                count += match
        self.roles.fit_cards(count)
        self.roles.scrollToTop()
        self.empty.setVisible(not count)
        self.matches.setText(f"匹配 {count} 位" if query else f"已安装 {count} 位")

    def edit_slot(self, index):
        if index >= len(self.selected):
            self.search.clear()
            self.search.setFocus()
        elif index:
            self.selected.pop(index)
            self.refresh()

    def selection_changed(self):
        # selectedItems() excludes hidden rows. Search must preserve earlier choices.
        checked = [name for name, item in self.items.items() if item.isSelected()]
        proposed = [name for name in self.selected if name in checked or name not in self.items]
        proposed.extend(name for name in checked if name not in self.selected)
        if self.initial[0] not in proposed:
            self.refresh("当前主控不能移除。请先在桌面双击其他常驻干员切换主控。")
        elif len(proposed) > MAX_RESIDENTS:
            self.refresh(f"含主控最多常驻 {MAX_RESIDENTS} 位，请先移除一位再添加。")
        else:
            self.selected = proposed
            self.refresh()

    def refresh(self, warning=""):
        with QSignalBlocker(self.roles):
            for name, item in self.items.items():
                chosen = name in self.selected
                item.setSelected(chosen)
                item.setData(Qt.UserRole, chosen)
        for index, card in enumerate(self.cards):
            name = self.selected[index] if index < len(self.selected) else ""
            image = self.items[name].data(Qt.DecorationRole) if name in self.items else portrait(name)
            card.display(name, image)
        self.count.setText(f"{len(self.selected)} / {MAX_RESIDENTS}")
        self.apply_button.setEnabled(tuple(self.selected) != self.initial)
        self.message.setStyleSheet("color: #ffb494;" if warning else "color: #adc1c8;")
        self.message.setText(warning or "找不到干员？可在「切换干员」中下载资源。")

    def apply(self):
        try:
            self.desktop.set_resident_roles(tuple(self.selected))
        except (ValueError, RuntimeError) as error:
            self.refresh(str(error) or "无法更新常驻名单，请重试。")
            return
        self.accept()
