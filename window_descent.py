"""Turn into an anchored back pose, lower from the ledge, then turn out in flight."""
import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter
from roster import ROSTER


def ease(value):
    t = max(0., min(1., value))
    return t*t*(3.-2.*t)


class WindowDescent:
    turn_time = .40
    lower_start = .45
    lower_end = 1.36
    jump_time = 1.50
    release_turn_time = .29

    def __init__(self, pet):
        from window_hang import WindowHang
        self.back = WindowHang(pet.rig.name)
        hips = pet.root + pet.basis().map(pet.rig.hip())
        hands = [pet.basis().map(pet.rig.palm(i)) for i in ROSTER[pet.rig.name].hand_sides]
        self.start_hands = pet.root + sum(hands, QPointF())/len(hands) - pet.window_seat.point
        self.start_hips = hips - pet.window_seat.point
        self.time = self.turn = self.extension = self.air_time = 0.
        self.grip = QPointF(pet.window_seat.point)
        self.clearance = None
        self.update_frame(pet)

    def sample(self, progress):
        image, grip, feet = self.back.frame(progress, self.height_px)
        offset = (feet-grip)/self.density
        return image, grip/self.density, offset

    def update_frame(self, pet):
        self.density = max(1., pet.devicePixelRatioF())
        self.height_px = max(1, round(pet.rig.standing_height*self.density))
        room = pet.display.availableGeometry().bottom()-6-pet.window_seat.point.y()
        key = (round(room), self.height_px, self.density)
        if self.clearance != key:
            self.clearance = key
            self.max_extension = 1.
            if self.sample(1.)[2].y() > room:
                lo, hi = 0., 1.
                for _ in range(7):
                    mid = (lo+hi)/2
                    if self.sample(mid)[2].y() <= room:
                        lo = mid
                    else:
                        hi = mid
                self.max_extension = lo
        self.image, self.hand_in_image, self.feet_offset = self.sample(self.extension*self.max_extension)

    def advance(self, pet, dt):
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
        self.release_grip = self.grip-pet.root
        self.release_turn = self.turn

    def airborne(self, pet, dt):
        self.air_time += dt
        self.grip = pet.root + self.release_grip
        self.turn = self.release_turn*(1.-ease(self.air_time/self.release_turn_time))
        return self.air_time < self.release_turn_time

    def paint(self, painter, pet, corner):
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
            painter.drawImage(QRectF(-self.hand_in_image.x(), -self.hand_in_image.y(),
                                     self.image.width()/self.density, self.image.height()/self.density), self.image)
        painter.restore()
