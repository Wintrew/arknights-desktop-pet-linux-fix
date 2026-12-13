"""Turn into an anchored back pose, lower from the ledge, then turn out in flight."""
import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter


def ease(value):
    """将阶段进度限制到零到一并平滑插值。"""
    t = max(0., min(1., value))
    return t*t*(3.-2.*t)


class WindowDescent:
    turn_time = .40
    lower_start = .45
    lower_end = 1.36
    jump_time = 1.50
    release_turn_time = .29

    def __init__(self, pet, back):
        """为角色创建从窗沿下来的动作，并准备背身扒窗素材。"""
        self.back = back
        hips = pet.root + pet.basis().map(pet.rig.hip())
        hands = [pet.basis().map(pet.rig.palm(i)) for i in pet.rig.profile.hand_sides]
        self.start_hands = pet.root + sum(hands, QPointF())/len(hands) - pet.window_seat.point
        self.start_hips = hips - pet.window_seat.point
        self.time = self.turn = self.extension = self.air_time = 0.
        self.grip = QPointF(pet.window_seat.point)
        self.clearance = None
        self.update_frame(pet)

    def update_frame(self, pet):
        """按窗沿到地面的可用空间选择悬挂帧与当前分辨率的贴图。"""
        scale = pet.rig.standing_height / self.back.standing
        room = pet.display.availableGeometry().bottom()-6-pet.window_seat.point.y()
        key = (room, scale)
        if self.clearance != key:
            self.clearance = key
            self.max_extension = 1.
            def reaches_floor(progress):
                """判断给定悬挂帧中的手脚距离是否会使脚触地。"""
                _, hands, soles = self.back.cell(progress)
                return (soles.y()-hands.y())*scale > room
            if reaches_floor(1.):
                lo, hi = 0., 1.
                for _ in range(7):
                    mid = (lo+hi)/2
                    if not reaches_floor(mid):
                        lo = mid
                    else:
                        hi = mid
                self.max_extension = lo
        progress = self.extension*self.max_extension
        cell, hands, feet = self.back.cell(progress)
        self.feet_offset = (feet-hands)*scale
        self.target = QRectF(-hands.x()*scale, -hands.y()*scale, cell.width()*scale, cell.height()*scale)
        self.image, self.source = self.back.texture(progress, cell, scale*pet.devicePixelRatioF())

    def advance(self, pet, dt):
        """推进窗沿转身、扒住和垂下身体的过程，并更新角色根节点。"""
        self.time += dt
        self.turn = ease(self.time/self.turn_time)
        self.extension = ease((self.time-self.lower_start)/(self.lower_end-self.lower_start))
        # A small flexion anticipates the push away from the wall.
        self.extension -= .065*ease((self.time-self.lower_end)/(self.jump_time-self.lower_end))
        self.update_frame(pet)
        self.grip = pet.window_seat.point + self.start_hands*(1.-self.turn)
        if self.time-dt < self.turn_time <= self.time:
            pet.rig.walk(False)
        weight = .9*ease((self.time-self.turn_time)/.40)
        pet.rig.step(dt, 0, weight, 0., air=weight, face=pet.face_override or 0, grip=pet.grip)
        sitting = pet.window_seat.point+self.start_hips-pet.basis().map(pet.rig.hip())
        feet = pet.rig.support()
        front_feet = pet.basis().map(QPointF((feet[0]+feet[1])/2, -feet[2]))
        suspended = self.grip+QPointF(pet.facing*self.feet_offset.x(), self.feet_offset.y())-front_feet
        blend = ease((self.time-.14)/.32)
        pet.root = sitting*(1.-blend) + suspended*blend

    def release(self, pet):
        """保存松手瞬间的抓点偏移和转向进度。"""
        self.release_grip = self.grip-pet.root
        self.release_turn = self.turn

    def airborne(self, pet, dt):
        """推进松手后的转身过渡，返回背身画面是否还需继续显示。"""
        self.air_time += dt
        self.grip = pet.root + self.release_grip
        self.turn = self.release_turn*(1.-ease(self.air_time/self.release_turn_time))
        return self.air_time < self.release_turn_time

    def paint(self, painter, pet, corner):
        """以窗沿抓点为支点，将坐姿正面和悬挂背面投影到桌宠窗体。"""
        pin = self.grip-QPointF(corner)
        sine, cosine = math.sin(math.pi*self.turn), math.cos(math.pi*self.turn)
        rear = ease(.5-cosine/.70)
        painter.save()
        painter.translate(pin)
        painter.shear(-pet.facing*.06*sine, 0.)
        painter.scale(math.hypot(cosine, .54*sine), 1.)
        painter.translate(-pin)
        if rear < 1.:
            painter.setOpacity(1.-rear)
            pet.paint_front(painter)
        if rear > 0.:
            painter.translate(pin)
            painter.scale(pet.facing, 1.)
            if rear < 1.:
                painter.setCompositionMode(QPainter.CompositionMode_Plus)
            painter.setOpacity(rear)
            painter.drawImage(self.target, self.image, self.source)
        painter.restore()
