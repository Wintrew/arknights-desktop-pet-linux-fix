"""Shared card painting and responsive layout for the operator wardrobe."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QStyle, QStyledItemDelegate

CARD = QSize(78, 104)
ACCENT = QColor("#ffa27d")
TEXT = QColor("#edf2f5")
PACK_ACTION = Qt.UserRole + 1
OUTFIT_ID = Qt.UserRole + 2
LOCAL_VISIT_BLOCKED = Qt.UserRole + 3
DEFAULT_OUTFIT = Qt.UserRole + 4

# Small outline symbols drawn at the display's pixel density.
_SYMBOLS = {
    "全部": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "先锋": "M4 12l8-8 8 8M4 20l8-8 8 8",
    "近卫": "M3 21l6-6M4 11l9 9M7 14L18 3h3v3L10 17",
    "重装": "M12 2L3 6v5q1 7 9 11 8-4 9-11V6zM12 7v9",
    "狙击": "M12 4a8 8 0 1 0 .01 0M12 1v6m0 10v6M1 12h6m10 0h6",
    "术师": "M12 2l9 10-9 10-9-10zM12 8l3 4-3 4-3-4z",
    "医疗": "M9 3h6v6h6v6h-6v6H9v-6H3V9h6z",
    "辅助": "M12 3l3 6 6 3-6 3-3 6-3-6-6-3 6-3zM18 3h4m-2-2v4",
    "特种": "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10",
    "联动": "M10 7l3-3a5 5 0 0 1 7 7l-3 3M7 10l-3 3a5 5 0 0 0 7 7l3-3M8 16l8-8",
    "搜索": "M10 3a7 7 0 1 0 .01 0M15 15l6 6",
    "目录": "M2 6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2zM2 10h20",
    "刷新": "M3 11a9 9 0 0 1 16-5l2 3m0-6v6h-6M21 13A9 9 0 0 1 5 18l-2-3m0 6v-6h6",
    "下载": "M12 2v13m-5-5 5 5 5-5M3 15v5h18v-5",
}


def icon(symbol):
    path = _SYMBOLS.get(symbol, _SYMBOLS["联动"])
    svg = QSvgRenderer(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                       f'<path d="{path}" stroke="#c6d5de" stroke-width="1.8" fill="none" '
                       'stroke-linejoin="round" stroke-linecap="round"/></svg>'.encode())
    image = QPixmap(48, 48)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    svg.render(painter)
    painter.end()
    return QIcon(image)


class PortraitList(QListWidget):
    """A fixed vertical filmstrip or a grid that fills the remaining column."""

    def __init__(self, *, strip=False):
        super().__init__()
        self.strip = strip
        self.matches = 0
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Reserve the gutter even if all rows fit. Otherwise adding a
        # scrollbar shrinks the square outfit cards until it disappears.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setItemDelegate(RoleTile(self))
        if not strip:
            self.setViewMode(QListView.IconMode)
            self.setMovement(QListView.Static)
            self.setGridSize(CARD)
        self.setMinimumSize(64, 72)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_cards()

    def fit_cards(self, matches=None):
        if matches is not None:
            self.matches = matches
        width = self.viewport().width()
        if self.strip:
            self.setGridSize(QSize(width, width))
            return
        columns = max(1, min(6, width//70), width//102)
        # Enlarge short filtered lists up to the native 144 px portrait
        # while keeping all matches in view. Leave 1 px to avoid wrapping.
        for count in range(max(1, (width+152)//153), columns):
            rows = (self.matches+count-1)//count
            if rows * max(CARD.height(), (width-1)//count+24) <= self.viewport().height():
                columns = count
                break
        cell = max(1, (width-1)//columns)
        self.setGridSize(QSize(cell, max(CARD.height(), cell+24)))


class RoleTile(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().gridSize()

    def paint(self, painter, option, index):
        strip = self.parent().strip
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        rect = QRectF(option.rect).adjusted(4, 4, -4, -4)
        shape = QPainterPath()
        shape.addRoundedRect(rect, 10, 10)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0., QColor("#76524b" if selected else "#40525e" if hovered else "#344651"))
        gradient.setColorAt(1., QColor("#3c302f" if selected else "#202e38"))
        painter.fillPath(shape, gradient)
        painter.setClipPath(shape)
        name = index.data(Qt.DisplayRole)
        long_label = "（" in name and (len(name)*11+4 > rect.width())
        caption = 0 if strip else 32 if long_label else 25
        size = min(rect.width()-2, rect.height()-caption)
        image = index.data(Qt.DecorationRole)
        portrait_rect = QRectF(rect.center().x()-size/2, rect.bottom()-caption-size, size, size)
        if image and not image.isNull():
            painter.drawPixmap(portrait_rect, image, QRectF(image.rect()))
        else:
            painter.setPen(TEXT)
            painter.drawText(portrait_rect, Qt.AlignCenter, name[:1])
        if not strip:
            label = QRectF(rect.left(), rect.bottom()-caption, rect.width(), caption)
            painter.fillRect(label, ACCENT if selected else QColor("#22313b"))
            painter.setPen(QColor("#262326") if selected else TEXT)
            font = QFont(option.font)
            font.setBold(selected)
            font.setPixelSize(13 if rect.width() >= 75 else 12)
            painter.setFont(font)
            if long_label:
                name = name.replace("（", "\n（", 1)
            if painter.fontMetrics().horizontalAdvance(name) > label.width()-4:
                font.setPixelSize(max(10, min(11, int((label.width()-3)/max(map(len, name.splitlines()))))))
                painter.setFont(font)
            if not long_label:
                name = painter.fontMetrics().elidedText(name, Qt.ElideRight, int(label.width()-3))
            painter.drawText(label, Qt.AlignCenter, name)
        blocked = not strip and index.data(LOCAL_VISIT_BLOCKED)
        if blocked:
            font = QFont(option.font)
            font.setPixelSize(12 if size >= 80 else 11 if size >= 64 else 10)
            font.setBold(True)
            painter.setFont(font)
            text = "已屏蔽"
            width = min(rect.width()-6, painter.fontMetrics().horizontalAdvance(text)+6)
            badge = QRectF(rect.left()+3, rect.top()+3, width, font.pixelSize()+6)
            painter.setBrush(QColor("#963e4b"))
            painter.setPen(QColor("#ffabb1"))
            painter.drawRoundedRect(badge, 4, 4)
            painter.setPen(Qt.white)
            painter.drawText(badge, Qt.AlignCenter, text)
        action = index.data(PACK_ACTION)
        if action or index.data(Qt.UserRole):
            # Installed selection and download state remain visible when
            # the keyboard focus moves from the grid into the outfit list.
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#23333d") if action else QColor("#8eead5"))
            x, y = rect.left()+12, rect.top()+12
            if blocked:
                x = rect.right()-12
                if x-10 < badge.right():
                    y = badge.bottom()+11
            painter.drawEllipse(QPointF(x, y), 8.5, 8.5)
            painter.setPen(QPen(TEXT if action else QColor("#163431"), 1.7, Qt.SolidLine, Qt.RoundCap))
            if action:
                painter.drawLine(QPointF(x, y-4), QPointF(x, y+3))
                painter.drawLine(QPointF(x-3, y), QPointF(x, y+3))
                painter.drawLine(QPointF(x, y+3), QPointF(x+3, y))
            else:
                painter.drawLine(QPointF(x-3.5, y), QPointF(x-1, y+2.5))
                painter.drawLine(QPointF(x-1, y+2.5), QPointF(x+4, y-2.5))
        if strip and index.data(DEFAULT_OUTFIT):
            badge = QRectF(rect.right()-21, rect.bottom()-21, 18, 18)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#28313a"))
            painter.drawEllipse(badge)
            font = QFont(option.font)
            font.setPixelSize(14)
            painter.setFont(font)
            painter.setPen(QColor("#ffda80"))
            painter.drawText(badge, Qt.AlignCenter, "★")
        painter.setClipping(False)
        edge = ACCENT if selected else QColor("#a7bec9" if hovered else "#40515c")
        painter.setPen(QPen(edge, 2.5 if selected else 1.))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(shape)
        painter.restore()
