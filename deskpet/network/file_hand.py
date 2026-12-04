"""Paper packet drawn at the animated palm, in the rig's logical coordinates."""
import math

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from deskpet.network.file_widgets import overlay_flags, prepare_overlay


def packet_rect(pet, side=None):
    size = pet.size_percent / 100
    palm = pet.rig.palm(pet.rig.carry_side if side is None else side)
    return QRectF(palm.x() - 2*size, palm.y() - 21*size, 30*size, 23*size)


def draw_packet(painter, pet):
    paint_packet(painter, packet_rect(pet))


def paint_packet(painter, rect, angle=-7):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.bottomLeft())
    painter.scale(rect.width()/30., rect.height()/23.)
    painter.rotate(angle)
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


class FallenPacket(QWidget):
    """The visual file bundle, independent of the character and file contents."""
    def __init__(self, pet, clipboard=False):
        super().__init__(None, overlay_flags() | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        prepare_overlay(self)
        self.display = pet.display
        self.clipboard = clipboard
        self.resting_angle = 90. if clipboard else 0.
        if clipboard:
            self.image = pet.rig.clipboard_image
            self.packet_size = QSizeF(self.image.size()) * (pet.rig.standing_height / pet.rig.standing_reach)
        else:
            self.packet_size = packet_rect(pet).size()
        self.anchor = self.hand_position(pet, pet.rig.carry_side)
        self.velocity = QPointF(.18*pet.velocity.x(), 0.)
        self.angle = -115. if pet.angle > 0 else 115.
        self.on_floor = False
        self.reach_time = 0.
        span = max(56, math.ceil(math.hypot(self.packet_size.width(), self.packet_size.height())) + 8)
        self.resize(span, span)

    def hand_position(self, pet, side):
        point = ((pet.rig.palm(0)+pet.rig.palm(1))/2 if self.clipboard else packet_rect(pet, side).center())
        return pet.root + pet.basis().map(point)

    def place(self, anchor):
        self.move((anchor-QPointF(self.width()/2, self.height()/2)).toPoint())
        self.update()

    def advance(self, dt):
        if self.on_floor:
            return
        area = self.display.availableGeometry()
        resting_height = self.packet_size.width() if self.clipboard else self.packet_size.height()
        floor = area.bottom()-6-resting_height/2
        inset = min(60, area.width()/2)
        self.velocity.setY(self.velocity.y()+1150*dt)
        self.anchor += self.velocity*dt
        self.anchor.setX(max(area.left()+inset, min(area.right()-inset, self.anchor.x())))
        self.angle += (self.resting_angle-self.angle)*min(1., 5.*dt)
        if self.anchor.y() >= floor:
            self.anchor.setY(floor)
            self.angle = self.resting_angle
            self.on_floor = True
        self.place(self.anchor)

    def lift_to(self, pet, side, blend):
        target = self.hand_position(pet, side)
        self.angle = self.resting_angle*(1.-blend)-7.*blend
        self.place(self.anchor*(1.-blend) + target*blend)

    def paintEvent(self, event):
        painter = QPainter(self)
        frame = QRectF(QPointF(), self.packet_size)
        frame.moveCenter(QPointF(self.width()/2, self.height()/2))
        if self.clipboard:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.translate(frame.center())
            painter.rotate(self.angle)
            frame.moveCenter(QPointF())
            painter.drawImage(frame, self.image)
        else:
            paint_packet(painter, frame, self.angle)
