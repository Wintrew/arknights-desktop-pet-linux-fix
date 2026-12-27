"""Short desktop scenes using the actors' own rigs, hands and floor contacts."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from shiboken6 import isValid

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._running import pose_running
from deskpet.animation.contacts import free_hands, world_anchor
from deskpet.animation.rig import HAND
from deskpet.animation.wheelchair import uses_seat
from deskpet.desktop.effect_window import EffectWindow
from deskpet.desktop.screen_edges import DOWN, surface_floor


def _limit(x, left, right):
    return min(right, max(left, x))


def _lettering(p, size, color):
    font = p.font()
    font.setFamilies(["Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC"])
    font.setBold(True)
    font.setPixelSize(size)
    p.setFont(font)
    p.setPen(QColor(color))


def _pose(pet, dt, *, moving=False, face=0, air=0.):
    rig = pet.rig
    pet.angle = 0.
    rig.walk(moving)
    rig.step(dt, pet.side, 0., 0., air=air, walk_broom=not air,
             face=pet.face_override if pet.face_override is not None else face, redraw=False)
    pet.align_to_surface(pet.display.availableGeometry(), pet.ground_offset())


def _wave(pet, phase, weight):
    rig = pet.rig
    hands = free_hands(rig)
    if hands:
        side = max(hands, key=lambda s: rig.shoulder(s).x())
        # The streamer's glove starts immediately under her chin.
        angle = (.25 + .28*math.sin(phase) if rig.profile.chair_only else .78 + .45*math.sin(phase))
        goal = rig.shoulder(side) + QPointF(math.cos(angle), -math.sin(angle))*rig.arm_span(side)
        rig.aim_hand(side, goal, weight, redraw=False)


class _Scene(EffectWindow):
    def __init__(self, owner, guests=()):
        super().__init__(owner)
        self.owner = owner
        self.actors = (owner, *guests)
        self.area = owner.display.availableGeometry()
        self.floor = surface_floor(self.area, DOWN)
        self.h = owner.rig.standing_height
        self.elapsed = 0.

    def advance(self, dt):
        self.elapsed += dt
        if self.elapsed >= self.duration:
            return False
        self.pose(dt)
        for pet in self.actors:
            pet.render_motion()
        return True

    def close(self):
        for pet in self.actors:
            if isValid(pet) and pet.mode == "walk" and not pet.control.active and pet.rig.handle:
                pet.angle = 0.
                pet.rig.walk(True)
                pet.align_to_surface(pet.display.availableGeometry(), pet.ground_offset())
        self.actors = ()
        return super().close()


class NightSign(_Scene):
    """Raise a hand-held sign on the side with enough screen space."""
    duration = 7.

    def __init__(self, owner):
        super().__init__(owner)
        if (owner.root.x()-self.area.center().x())*owner.facing > 0:
            owner.facing *= -1
        self.scale = max(.8, owner.size_percent/100.)

    def pose(self, dt):
        t, pet = self.elapsed, self.owner
        self.lift = ease(t/.58)*ease((self.duration-t)/.52)
        _pose(pet, dt, face=4)
        rig = pet.rig
        hand = max(free_hands(rig), key=lambda s: rig.shoulder(s).x())
        target = rig.shoulder(hand)+QPointF(.97, -.08+.045*math.sin(t*3.))*rig.arm_span(hand)
        rig.aim_hand(hand, target, self.lift, redraw=False, elbow_down=True)
        rig.rotate_joint("head", 6.*math.sin(4.*t), .5*self.lift, redraw=False)
        palm = world_anchor(pet, "hand", hand)
        width, height = 156*self.scale, 88*self.scale
        left = palm.x() - (14*self.scale if pet.facing > 0 else width-14*self.scale)
        self.present(QRectF(left, palm.y()-height, width, height))

    def paint_effect(self, p):
        p.scale(self.scale, self.scale)
        p.setOpacity(self.lift)
        x = 14 if self.owner.facing > 0 else 142
        p.setPen(QPen(QColor("#183e54"), 7., Qt.SolidLine, Qt.RoundCap))
        p.drawLine(x, 35, x, 84)
        p.setPen(QPen(QColor("#e6ba80"), 3.))
        p.drawLine(x, 35, x, 85)
        p.setBrush(QColor("#173454"))
        p.setPen(QPen(QColor("#93e4fa"), 2.))
        p.drawRoundedRect(QRectF(2, 3, 152, 45), 7., 7.)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffdf88"))
        p.drawEllipse(QPointF(21, 26), 9., 9.)
        p.setBrush(QColor("#173454"))
        p.drawEllipse(QPointF(25, 22), 8., 8.)
        p.setBrush(QColor("#ffdf88"))
        p.drawEllipse(QPointF(29, 21), 1.8, 1.8)
        _lettering(p, 16, "#ffffff")
        p.drawText(QRectF(33, 3, 116, 45), Qt.AlignCenter, "博士，该休息啦")


class Stare(_Scene):
    duration = 12.

    def __init__(self, owner, target):
        super().__init__(owner)
        self.target = target
        self.watching = 0.
        self.cursor = QPointF(target.root)

    def pose(self, dt):
        pet, target = self.owner, self.target
        if isValid(target) and target.isVisible() and target.display == pet.display:
            if target.mode == "held":
                self.cursor = target.last_cursor
            elif target.mode == "pinned":
                self.cursor = target.pin.anchor
        dx = self.cursor.x()-pet.root.x()
        margin = .39*self.h
        direction = 1 if dx >= 0 else -1
        goal = _limit(self.cursor.x()-.53*self.h*direction,
                      self.area.left()+margin, self.area.right()-margin)
        # Stand on the other side if the pointer is against a screen edge.
        if abs(goal-self.cursor.x()) < .33*self.h:
            goal = self.cursor.x()+.53*self.h*direction
        delta = goal-pet.root.x()
        walking = abs(delta) > .035*self.h and self.elapsed < 8.
        speed = max(1.25*self.h, abs(delta)*.95)
        pet.facing = (1 if delta > 0 else -1) if walking else direction
        if walking:
            pet.root.setX(pet.root.x()+_limit(delta, -dt*speed, dt*speed))
        _pose(pet, dt*min(3., speed/pet.rig.walk_speed) if walking else dt, moving=walking, face=8)
        if walking:
            self.hide()
            return
        self.watching += dt
        if self.watching >= 3.2:
            self.duration = self.elapsed
        head = pet.basis().mapRect(pet.rig.head_bounds()).translated(pet.root)
        tilt = math.atan2(self.cursor.y()-head.center().y(), max(1., abs(dx)))
        pet.rig.rotate_joint("head", _limit(tilt*14., -16., 10.), ease(self.watching/.25), redraw=False)
        center = head.center().x()+direction*.34*self.h
        self.present(QRectF(_limit(center-23., self.area.left(), self.area.right()-46.),
                            head.center().y()-40., 46., 31.))

    def paint_effect(self, p):
        p.setPen(QPen(QColor("#276157"), 1.5))
        p.setBrush(QColor("#edfff9"))
        p.drawRoundedRect(QRectF(1, 1, 44, 26), 12., 12.)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#234840"))
        for i in range(3):
            if self.watching > .17*i:
                p.drawEllipse(QPointF(14+9*i, 14), 2.25, 2.25)


class Livestream(_Scene):
    """A pretend viewfinder and a short dash to the host, entirely local."""
    duration = 8.

    def __init__(self, owner, candidates):
        super().__init__(owner, candidates[:2])
        self.stride = {}
        unit = max(p.rig.standing_height for p in self.actors)
        self.width_px = min(self.area.width(), (1.+.65*(len(self.actors)-1))*unit)
        self.height_px = min(self.area.height(), unit+76.)
        left = _limit(owner.root.x()-self.width_px*.5, self.area.left(), self.area.right()+1-self.width_px)
        self.frame = QRectF(left, self.area.bottom()+1-self.height_px, self.width_px, self.height_px)
        # The host keeps her position. Fill the free side first at screen edges.
        x = owner.root.x()
        direction = 1 if x < self.frame.center().x() else -1
        if len(self.actors) == 2:
            # The narrower two-person frame can leave less than a full stride
            # beside a centered host. Keep the guest on the open side.
            margin = min(.25*unit, self.width_px/6.)
            self.spots = [_limit(x+.61*unit*direction, left+margin, self.frame.right()-margin)]
        else:
            spots = (x+.61*unit*direction, x-.61*unit*direction, x+1.22*unit*direction)
            self.spots = [v for v in spots if left+.25*unit <= v <= self.frame.right()-.25*unit]
        for guest in self.actors[1:]:
            rig = guest.rig
            self.stride[guest] = (0., .5*(rig.sole_point(0).x()+rig.sole_point(1).x()))

    def pose(self, dt):
        t = self.elapsed
        _pose(self.owner, dt, face=1)
        _wave(self.owner, 10.*t, ease(t/.3))
        for i, pet in enumerate(self.actors[1:]):
            x = self.spots[i] if i < len(self.spots) else self.frame.center().x()
            h = pet.rig.standing_height
            dx = x-pet.root.x()
            distance = min(abs(dx), dt*max(2.15*h, abs(dx)*1.3))
            running = abs(dx) > .5
            pet.facing = (1 if dx > 0 else -1) if running else (1 if x < self.owner.root.x() else -1)
            pet.root.setX(pet.root.x()+pet.facing*distance if running else x)
            _pose(pet, dt, moving=running, face=1)
            if running and not uses_seat(pet.rig):
                phase, center = self.stride[pet]
                phase = (phase+distance/(.59*h)) % 1.
                self.stride[pet] = phase, center
                pose_running(pet, phase, .59*h, center, self.floor, 1.)
            elif not running:
                _wave(pet, 11.*t+2.*i, 1.)
                if not uses_seat(pet.rig):
                    pet.root.setY(pet.root.y()-.095*h*max(0., math.sin(6.*t+3.*i)))
        self.present(self.frame)

    def paint_effect(self, p):
        t = self.elapsed
        w, h = self.width(), self.height()
        p.setOpacity(ease(t/.3)*ease((self.duration-t)/.4))
        for color, size in (("#714461", 4.5), ("#fff3fa", 2.5)):
            p.setPen(QPen(QColor(color), size, Qt.SolidLine, Qt.RoundCap))
            for x, dx in ((4, 1), (w-4, -1)):
                for y, dy in ((4, 1), (h-4, -1)):
                    p.drawLine(x, y, x+dx*17, y)
                    p.drawLine(x, y, x, y+dy*17)
        p.setBrush(QColor("#e8366d"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(12, 12, 98, 24), 5., 5.)
        p.setBrush(QColor("#fff5fa"))
        p.drawEllipse(QPointF(24, 24), 3.+math.sin(t*6.), 3.+math.sin(t*6.))
        _lettering(p, 13, "#ffffff")
        p.drawText(QRectF(30, 12, 77, 24), Qt.AlignCenter, f"LIVE  00:0{int(t)}")
        heart = QPainterPath(QPointF(0, 6))
        heart.cubicTo(-14, -3, -5, -11, 0, -5)
        heart.cubicTo(5, -11, 14, -3, 0, 6)
        for i, color in enumerate(("#ff5385", "#ffb75d", "#ff5385", "#bf89fa")):
            age = (t*.58+i*.25) % 1.
            p.save()
            p.setOpacity(p.opacity()*math.sin(age*math.pi))
            p.translate(w-24.+9.*math.sin(i+age*8.), h*(.9-.72*age))
            p.setPen(QPen(QColor("#fff4ff"), 1.))
            p.setBrush(QColor(color))
            p.drawPath(heart)
            p.restore()


class Whirlwind(_Scene):
    duration = 4.2

    def __init__(self, owner, candidates):
        super().__init__(owner, candidates[:3])
        self.starts = [p.root.x() for p in self.actors[1:]]
        self.unit = min(self.h, self.area.height()*.39, self.area.width()*.32)
        side = 1 if self.starts[0] >= owner.root.x() else -1
        if (self.area.right()-owner.root.x() if side == 1 else owner.root.x()-self.area.left()) < self.unit:
            side *= -1
        owner.facing = side
        self.center = _limit(owner.root.x()+side*self.unit, self.area.left()+.82*self.unit,
                             self.area.right()-.82*self.unit)

    def close(self):
        # A grab can dismiss the funnel while several guests are airborne.
        # Keep the grabbed point under the pointer and let gravity take the rest.
        for pet in self.actors[1:]:
            if (isValid(pet) and pet.isVisible() and pet.mode == "walk" and pet.rig.handle
                    and not (pet.control.active or uses_seat(pet.rig) or pet.portal)
                    and pet.root.y() < self.floor + pet.rig.support()[2] - 5.):
                pet.velocity = QPointF()
                pet.spin = 0.
                pet.grip = HAND
                pet.begin_fall()
        return super().close()

    def pose(self, dt):
        t, u = self.elapsed, self.unit
        self.power = ease(t/.85)*ease((self.duration-t)/.85)
        _pose(self.owner, dt, face=1)
        _wave(self.owner, t*2., self.power)
        for i, pet in enumerate(self.actors[1:]):
            angle = t*4.8 + i*math.tau/len(self.starts)
            radius = .41*u*self.power
            _pose(pet, dt, face=9, air=self.power)
            pet.root.setX(self.starts[i]+(self.center-self.starts[i])*self.power + radius*math.cos(angle))
            pet.root.setY(pet.root.y() - self.power*u*(.85+.28*math.sin(angle)+.06*i))
            pet.angle = .36*self.power*math.cos(angle)
        self.present(QRectF(self.center-.83*u, self.floor-2.11*u, 1.66*u, 2.11*u+5.))

    def paint_effect(self, p):
        t, u = self.elapsed, self.unit
        p.translate(self.width()*.5, self.height()-5.)
        p.scale(u/200., u/200.)
        p.setOpacity(self.power)
        # Tapering bands rise from the floor. Offset the gaps to show rotation
        # without obscuring the airborne operators inside the funnel.
        for i in range(13):
            z = (i/13.+t*.38) % 1.
            x = 14.*math.sin(z*6.-t*5.)
            y = -380.*z*self.power
            radius = (32.+115.*z)*self.power
            ring = QRectF(x-radius, y-.18*radius, 2.*radius, .36*radius)
            start = round((t*420.-z*178.+i*53.)*16.)
            alpha = math.sin(math.pi*z)**.6
            for color, width, arc in ((QColor(70, 178, 193, int(88*alpha)), 14., 246),
                                      (QColor(210, 255, 252, int(232*alpha)), 3., 162)):
                p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(ring, start, 16*arc)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(200, 250, 224, int(240*alpha)))
            p.drawEllipse(ring.center()+QPointF(radius*math.cos(t*7.+i), 11.), 4., 2.)
