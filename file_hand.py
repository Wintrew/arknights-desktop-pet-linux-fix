"""Paper packet drawn at the animated palm, in the rig's logical coordinates."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


def packet_rect(pet):
    size = pet.size_percent / 100
    palm = pet.rig.palm(pet.rig.carry_side)
    return QRectF(palm.x() - 2*size, palm.y() - 21*size, 30*size, 23*size)


def draw_packet(painter, pet):
    rect = packet_rect(pet)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.bottomLeft())
    painter.scale(rect.width()/30., rect.height()/23.)
    painter.rotate(-7)
    painter.setPen(QPen(QColor("#263747"), 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor("#f1d1a2"))
    painter.drawRoundedRect(QRectF(0, -19, 29, 19), 2.4, 2.4)
    painter.setBrush(QColor("#fff7e6"))
    painter.drawRoundedRect(QRectF(3, -23, 22, 16), 1.6, 1.6)
    flap = QPainterPath(QPointF(0, -14))
    flap.lineTo(10, -14)
    flap.lineTo(13, -17)
    flap.lineTo(29, -17)
    flap.lineTo(29, -2)
    flap.quadTo(29, 0, 27, 0)
    flap.lineTo(2, 0)
    flap.quadTo(0, 0, 0, -2)
    flap.closeSubpath()
    painter.setBrush(QColor("#edb969"))
    painter.drawPath(flap)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#426978"))
    painter.drawRoundedRect(QRectF(18, -13, 7, 3), 1., 1.)
    painter.restore()
