"""Choose a desktop pet from a scrollable portrait grid."""
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QLabel, QListView, QListWidget, QListWidgetItem,
    QStyle, QStyledItemDelegate, QVBoxLayout,
)

from deskpet.animation.portraits import portrait
from deskpet.animation.roster import ROSTER


CARD = QSize(120, 128)
ACCENT = QColor("#83e8d6")
TEXT = QColor("#e9f2f6")


class RoleTile(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return CARD

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        card = QRectF(option.rect).adjusted(4, 4, -4, -4)
        active = bool(index.data(Qt.UserRole))
        focused = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        painter.setPen(QPen(ACCENT if active or focused else QColor("#3e5664"), 1.5))
        painter.setBrush(QColor("#284655" if focused or hovered else "#1e303b"))
        painter.drawRoundedRect(card, 12, 12)

        avatar = QRectF(card.center().x() - 34, card.top() + 7, 68, 68)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#314e5e" if active else "#273e4c"))
        painter.drawRoundedRect(avatar, 17, 17)
        image = index.data(Qt.DecorationRole)
        name = index.data(Qt.DisplayRole)
        if image and not image.isNull():
            painter.drawPixmap(avatar.toRect().adjusted(2, 2, -2, -2), image)
        else:
            painter.setPen(TEXT)
            painter.drawText(avatar, Qt.AlignCenter, name[:1])
        if active:
            badge = QRectF(card.right() - 23, card.top() + 7, 15, 15)
            painter.setPen(Qt.NoPen)
            painter.setBrush(ACCENT)
            painter.drawEllipse(badge)
            painter.setPen(QColor("#142f36"))
            painter.drawText(badge, Qt.AlignCenter, "✓")

        painter.setPen(ACCENT if active else TEXT)
        painter.setFont(option.font)
        caption = QRectF(card.left() + 4, avatar.bottom() + 4, card.width() - 8, 38)
        if painter.fontMetrics().horizontalAdvance(name) > caption.width():
            name = name.replace("（", "\n（", 1)
        painter.drawText(caption, Qt.AlignCenter | Qt.TextWordWrap, name)
        painter.restore()


class RolePicker(QDialog):
    def __init__(self, current, screen_area, parent=None):
        super().__init__(parent)
        self.role = None
        self.setWindowTitle("明日方舟桌宠")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setStyleSheet("""
            QDialog {background: #14242e;}
            QLabel, QListWidget {color: #e9f2f6;}
            QListWidget {background: transparent; border: none; outline: none;}
            QScrollBar:vertical {background: transparent; width: 8px;}
            QScrollBar::handle:vertical {background: #527380; border-radius: 4px; min-height: 24px;}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height: 0;}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        title = QLabel("切换干员")
        font = title.font()
        font.setPixelSize(21)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        self.roles = QListWidget()
        self.roles.setAccessibleName("可切换的干员")
        self.roles.setViewMode(QListView.IconMode)
        self.roles.setMovement(QListView.Static)
        self.roles.setResizeMode(QListView.Adjust)
        self.roles.setGridSize(CARD)
        self.roles.setUniformItemSizes(True)
        self.roles.setMouseTracking(True)
        self.roles.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.roles.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.roles.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.roles.setItemDelegate(RoleTile(self.roles))
        for name in ROSTER:
            item = QListWidgetItem(name, self.roles)
            item.setData(Qt.DecorationRole, portrait(name))
            item.setData(Qt.UserRole, name == current)
            if name == current:
                item.setData(Qt.AccessibleDescriptionRole, "当前干员")
                self.roles.setCurrentItem(item)
        self.roles.itemClicked.connect(self.choose)
        self.roles.itemActivated.connect(self.choose)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda: self.choose(self.roles.currentItem()))
        layout.addWidget(self.roles, 1)
        self.roles.setFocus()

        columns = min(5, max(1, (screen_area.width() - 60) // CARD.width()))
        rows = (len(ROSTER) + columns - 1) // columns
        self.resize(columns * CARD.width() + 40,
                    min(rows * CARD.height() + 62, screen_area.height() - 70))
        self.move(screen_area.center() - self.rect().center())

    def showEvent(self, event):
        super().showEvent(event)
        self.roles.scrollToItem(self.roles.currentItem(), QAbstractItemView.EnsureVisible)

    def choose(self, item):
        if item is not None and self.role is None:
            self.role = item.text()
            self.accept()
