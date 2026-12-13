"""Ownership and interaction target arrows for the desktop pet's nameplate."""
from functools import lru_cache

from PySide6.QtCore import QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF


ARROW_WIDTH = 28
BADGE_HEIGHT = 22
ROW_GAP = 1
_PALETTES = {
    # glow, top highlight, center, tip
    "home": ("#148aff", "#8ceaff", "#20a4ff", "#1255ff"),
    "friend": ("#0ad572", "#88ffc2", "#19e57a", "#019c51"),
    "target": ("#ff203e", "#ffaca0", "#ff3543", "#c90425"),
}


def arrow_rect(bounds):
    """The arrow sits on the first row, centered even for a long owner name."""
    left = bounds.left() + (bounds.width()-ARROW_WIDTH)//2
    return QRect(left, bounds.top(), ARROW_WIDTH, BADGE_HEIGHT)


def label_rect(bounds):
    """The name always uses the last row, independently of the arrow."""
    return QRect(bounds.left(), bounds.bottom()+1-BADGE_HEIGHT, bounds.width(), BADGE_HEIGHT)


@lru_cache(maxsize=16)
def ownership_arrow(kind, upward, ratio):
    """Cache each glow at the display's pixel density, pointing toward the pet."""
    glow, highlight, center, tip = _PALETTES[kind]
    image = QImage(QSize(ARROW_WIDTH, BADGE_HEIGHT) * ratio, QImage.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    if upward:
        painter.translate(0, BADGE_HEIGHT)
        painter.scale(1, -1)

    arrow = QPolygonF([QPointF(5, 5), QPointF(14, 8), QPointF(23, 5), QPointF(14, 17)])
    color = QColor(glow)
    for width, alpha in ((9, 22), (6, 45), (4, 86)):
        color.setAlpha(alpha)
        painter.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolygon(arrow)
    fill = QLinearGradient(0, 5, 0, 17)
    fill.setColorAt(0, QColor(highlight))
    fill.setColorAt(.5, QColor(center))
    fill.setColorAt(1, QColor(tip))
    painter.setPen(QPen(QColor("#e9ffff"), 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(fill)
    painter.drawPolygon(arrow)
    painter.end()
    return image
