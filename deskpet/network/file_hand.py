"""Paper packets carried by the pet or dropped onto the desktop."""
import math

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QWidget

from deskpet.animation.contacts import Attachment, world_anchor


PACKET_ANGLE = -7.
PACKET_GRIP = QPointF(-13./30, 9.5/23)


def packet_rect(pet, side=None):
    """根据指定持物手和当前体型计算文件包的局部矩形。"""
    size = pet.size_percent / 100
    palm = pet.rig.palm(pet.rig.carry_side if side is None else side)
    return QRectF(palm.x() - 2*size, palm.y() - 21*size, 30*size, 23*size)


def draw_packet(painter, pet):
    """在角色骨骼变换下将文件包画在当前持物手上。"""
    rect = packet_rect(pet)
    palm = pet.rig.palm(pet.rig.carry_side)
    painter.save()
    painter.translate(palm)
    painter.rotate(PACKET_ANGLE)
    paint_packet(painter, rect.translated(-palm))
    painter.restore()


def paint_packet(painter, rect):
    """将一个文件包图标绘制到指定的逻辑坐标矩形。"""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.bottomLeft())
    painter.scale(rect.width()/30., rect.height()/23.)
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
        """将角色手中的文件包或剪贴板初始化为独立下落的窗体。"""
        from deskpet.network.file_widgets import overlay_flags, prepare_overlay

        super().__init__(None, overlay_flags() | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        prepare_overlay(self)
        self.display = pet.display
        self.clipboard = clipboard
        self.resting_angle = 90. if clipboard else 180.
        self.carried_angle = 0. if clipboard else PACKET_ANGLE
        self.facing = float(pet.facing)
        self.angle = math.degrees(pet.angle) + self.facing*self.carried_angle
        self.side = pet.rig.carry_side
        self.grip = QPointF(-.43*self.facing, 0.) if clipboard else PACKET_GRIP
        if clipboard:
            self.image = pet.rig.clipboard_image
            self.packet_size = QSizeF(self.image.size()) * (pet.rig.standing_height / pet.rig.standing_reach)
            self.anchor = (world_anchor(pet, "hand", 0)+world_anchor(pet, "hand", 1))/2
        else:
            self.packet_size = packet_rect(pet).size()
            self.anchor = world_anchor(pet, "hand", self.side) - self.grip_offset()
        self.velocity = QPointF(.18*pet.velocity.x(), 0.)
        self.on_floor = False
        self.picked_up = False
        self.reach_time = 0.
        self.lift_time = 0.
        self.reach_rig = None
        self.attachment = None
        span = max(56, math.ceil(math.hypot(self.packet_size.width(), self.packet_size.height())) + 8)
        self.resize(span, span)

    def orientation(self):
        """返回掉落物当前旋转与镜像的组合变换。"""
        return QTransform().rotate(self.angle).scale(self.facing, 1.)

    def grip_offset(self):
        """将归一化抓握点转换为相对掉落物中心的桌面位移。"""
        return self.orientation().map(QPointF(self.grip.x()*self.packet_size.width(),
                                              self.grip.y()*self.packet_size.height()))

    def grip_position(self):
        """返回当前掉落物抓握点的全局桌面坐标。"""
        return self.anchor + self.grip_offset()

    def place(self):
        """用当前掉落物锚点更新窗体的位置并请求重绘。"""
        self.move((self.anchor-QPointF(self.width()/2, self.height()/2)).toPoint())
        self.update()

    def advance(self, dt):
        """更新未贴地且未被抓住的掉落物重力、角度和落地状态。"""
        if self.on_floor or self.attachment:
            return
        area = self.display.availableGeometry()
        resting_height = self.packet_size.width() if self.clipboard else self.packet_size.height()
        floor = area.bottom()-6-resting_height/2
        inset = min(60, area.width()/2)
        self.velocity.setY(self.velocity.y()+1150*dt)
        self.anchor += self.velocity*dt
        self.anchor.setX(max(area.left()+inset, min(area.right()-inset, self.anchor.x())))
        self.angle += math.remainder(self.resting_angle-self.angle, 360.)*min(1., 5.*dt)
        if self.anchor.y() >= floor:
            self.anchor.setY(floor)
            self.angle = self.resting_angle
            self.facing = math.copysign(1., self.facing)
            if self.clipboard:
                self.grip = QPointF(-.43*self.facing, 0.)
            self.floor_anchor = QPointF(self.anchor)
            self.on_floor = True
        self.place()

    def start_lift(self, pet):
        """记录落地朝向，并将掉落物的抓点约束到角色手掌。"""
        self.reach_offset = self.grip_position() - world_anchor(pet, "shoulder", self.side)
        self.resting_facing = self.facing
        self.floor_grip = self.grip
        self.attachment = Attachment(lambda: world_anchor(pet, "hand", self.side),
                                     self.grip_position, self.translate)
        self.attachment.solve()

    def translate(self, delta):
        """按桌面位移移动掉落物锚点与其窗体。"""
        self.anchor += delta
        self.place()

    def follow_hand(self, pet, progress):
        """按拾起进度调整掉落物的旋转、朝向和抓点，再求解跟手约束。"""
        angle = math.degrees(pet.angle) + pet.facing*self.carried_angle
        self.angle = self.resting_angle + math.remainder(angle-self.resting_angle, 360.)*progress
        self.facing = self.resting_facing + (pet.facing-self.resting_facing)*progress
        if self.clipboard:
            palm = world_anchor(pet, "hand", self.side)
            other = world_anchor(pet, "hand", 1-self.side)
            offset = pet.basis().inverted()[0].map((palm-other)/2)
            carried_grip = QPointF(offset.x()/self.packet_size.width(), offset.y()/self.packet_size.height())
            self.grip = self.floor_grip*(1.-progress) + carried_grip*progress
        self.attachment.solve()

    def interrupt(self):
        """中断拾取状态及跟手约束，使已经抬起的物件重新下落。"""
        self.reach_time = self.lift_time = 0.
        self.reach_rig = None
        if self.attachment:
            self.attachment = None
            self.on_floor = False
            self.velocity = QPointF()

    def paintEvent(self, event):
        """按当前朝向绘制掉落的文件包或内置剪贴板。"""
        painter = QPainter(self)
        frame = QRectF(QPointF(), self.packet_size)
        frame.moveCenter(QPointF())
        painter.translate(self.anchor - QPointF(self.pos()))
        painter.setTransform(self.orientation(), True)
        if self.clipboard:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(frame, self.image)
        else:
            paint_packet(painter, frame)
