"""A grounded passenger, a walking or running pusher and two rear grips."""
import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import PairAction, step_grounded
from deskpet.animation.actions._running import pose_running
from deskpet.animation.actions.hand_run import run_progress
from deskpet.animation.contacts import free_hands, reach_hand, world_anchor
from deskpet.animation.rig import DENSITY
from deskpet.animation.wheelchair import RUNNING_PUSHERS, pair_allowed


# Backrest sockets and grip centres, in logical pixels at the default scale.
# Lemuen's stock chair has a curved silver rail. Her concert outfit has a
# lower, gilded backrest. Both need short extensions to clear her hair.
_SILVER = (((-50, -90), (-43, -104)), ((-90, -89), (-68, -98)))
_GOLD = (((-66, -72), (-52, -74)), ((-100, -84), (-78, -94)))


def _chair_points(rig):
    if getattr(rig, "wheelchair", False):
        layout = rig.wheelchair_layout
        return layout.handles, layout.handles
    points = _GOLD if rig.outfit else _SILVER
    return tuple(tuple(QPointF(x, y)*rig.scale for x, y in pair) for pair in points)


def _draw_extensions(rig, segments, weight):
    """Extend the backrest to the grips on the passenger's freshly drawn CPU frame."""
    if not segments:
        return
    gold = rig.name == "蕾缪安" and rig.outfit
    ratio = rig.frame.width()/rig.size
    p = QPainter(rig.frame)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(rig.base*ratio)
    p.scale(DENSITY*ratio, DENSITY*ratio)
    p.setOpacity(ease(weight*2.))
    unit = rig.scale
    for socket, end in segments:
        grip = socket+(end-socket)*ease(weight*1.6)
        path = QPainterPath(socket)
        mid = (socket.x()+grip.x())*.5
        path.cubicTo(mid, socket.y(), mid, grip.y(), grip.x(), grip.y())
        for colour, width in (("#2e2630", 5.5), ("#bc905a" if gold else "#bac1cc", 4.),
                              ("#ffe7b3" if gold else "#f7f9fb", 1.3)):
            p.setPen(QPen(QColor(colour), width*unit, Qt.SolidLine, Qt.RoundCap))
            p.drawPath(path)
        p.setPen(QPen(QColor("#383541"), 6.5*unit, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(grip-QPointF(5.*unit, 0.), grip+QPointF(5.*unit, 0.))
        bounds = path.boundingRect().adjusted(-10.*unit, -5.*unit, 10.*unit, 5.*unit)
        pixels = p.worldTransform().mapRect(bounds).toAlignedRect()
        rig.paint_region = rig.paint_region.united(pixels).intersected(rig.frame.rect())
    p.end()


class PushWheelchair(PairAction):
    """Approach from behind, hold both grips, roll forward and release at rest."""

    action = "push_wheelchair"
    front_index = 1
    grasp_time = .34
    release_time = .32

    def __init__(self, actor, passenger):
        super().__init__(actor, passenger)
        self.running = actor.rig.name in RUNNING_PUSHERS
        self.direction = self.toward
        self.hold = False
        self.elapsed = 0.
        self.hands = tuple(sorted(free_hands(actor.rig), key=lambda side: actor.rig.shoulder(side).x()))
        self.grips = {}
        self.can_start = False
        if not self.hands or not pair_allowed(self.action, actor, passenger):
            return
        height = actor.rig.standing_height
        chair = passenger.rig.standing_height
        _, handles = _chair_points(passenger.rig)
        depth = -.5*(handles[0].x()+handles[1].x())
        self.gap = max(depth+.16*height, .26*height+.29*chair)
        if getattr(passenger.rig, "wheelchair", False):
            # The tall universal grips end at head height. Keep the stock
            # bar in front of the pusher, especially during a running lean.
            self.gap = max(self.gap, -handles[0].x()+.29*height)
        else:
            # Short pushers need room for a lower grip behind the wheel rim.
            self.gap += max(0., .39*chair-.35*height)
        if self.running:
            self.gap += .05*height
        self.start = (actor.root.x(), passenger.root.x())
        rear, front = self.gap+.44*height, .45*chair
        left = self.area.left()+(rear if self.direction > 0 else front)
        right = self.area.right()-(front if self.direction > 0 else rear)
        if right-left < .35*height:
            return
        # Keep the passenger where they are if possible. Near an edge both
        # move to a safe staging point without crossing through each other.
        reserve = min(.7*(right-left), 1.15*height)
        if self.direction > 0:
            self.stage = max(left, min(right-reserve, self.start[1]))
            room = right-self.stage
        else:
            self.stage = min(right, max(left+reserve, self.start[1]))
            room = self.stage-left
        self.distance = min(room, (2.7 if self.running else 1.65)*height)
        if self.running:
            speed = max(1.04*height, 2.1*actor.rig.walk_speed)
        else:
            speed = min(.52*height, max(.29*height, actor.rig.walk_speed))
        self.duration = max(1., self.distance/speed+.30)
        self.ramp = min(.30, .24*self.duration)
        self.stride = .59*height
        self.run_center = None
        self.stations = (self.stage-self.direction*self.gap, self.stage)
        self.approach_time = max(.36, *(abs(x-end)/max(65., pet.rig.walk_speed)
                                        for x, end, pet in zip(self.start, self.stations, self.pets)))
        self.can_start = True

    def _grasp(self, weight):
        actor, chair = self.actor, self.passenger
        sockets, handles = _chair_points(chair.rig)
        basis = chair.basis()
        inverse, _ = basis.inverted()
        extensions = []
        chin = actor.rig.head_bounds().bottom()
        for i, side in enumerate(self.hands):
            shoulder = world_anchor(actor, "shoulder", side)
            span = actor.rig.arm_span(side)
            target = chair.root+basis.map(handles[i])
            # Bound the extension in the arm's reach cone. Different-sized
            # partners, the runner's compression and a tall seat must never
            # force a straight arm through the pusher's face.
            clear_head = chin-actor.rig.shoulder(side).y()+.09*span
            dy = min(.64*span, max(.08*span, clear_head, target.y()-shoulder.y()))
            reach = math.sqrt((.96*span)**2-dy*dy)
            dx = min(reach, max(.45*span, self.direction*(target.x()-shoulder.x())))
            grip = shoulder+QPointF(self.direction*dx, dy)
            miss = reach_hand(actor, side, grip, weight, redraw=False, elbow_down=True)
            # Some short mitten rigs have a minimum elbow radius. A sliding
            # grip can follow the last few pixels without stretching the mesh.
            if weight == 1. and miss > actor.rig.scale:
                grip = world_anchor(actor, "hand", side)
            self.grips[side] = grip
            end = inverse.map(grip-chair.root)
            if (end-sockets[i]).manhattanLength() > 2.*chair.rig.scale:
                extensions.append((sockets[i], end))
        _draw_extensions(chair.rig, extensions, weight)

    def advance(self, dt):
        self.elapsed += dt
        move_at = self.approach_time+self.grasp_time
        if self.hold:
            self.elapsed = min(self.elapsed, move_at+self.duration)
        t = self.elapsed-move_at
        approach = ease(self.elapsed/self.approach_time)
        grasp = ease((t+self.grasp_time)/self.grasp_time)*(1.-ease((t-self.duration)/self.release_time))
        weight = ease(min(t, self.duration-t)/self.ramp)
        travel = self.distance*run_progress(t, self.duration, self.ramp)
        for pet, start, end in zip(self.pets, self.start, self.stations):
            meeting = approach < 1. and abs(end-start) > .5
            moving = meeting or (0. < t < self.duration and (pet is self.passenger or not self.running))
            pet.facing = (1 if end > start else -1) if meeting else self.direction
            pet.angle = 0.
            x = start+(end-start)*approach+self.direction*travel
            step_grounded(pet, x, dt, moving, self.floor, redraw=False)
        actor = self.actor
        if self.running and weight > 0.:
            if self.run_center is None:
                self.run_center = .5*(actor.rig.sole_point(0).x()+actor.rig.sole_point(1).x())
            pose_running(actor, travel/self.stride, self.stride, self.run_center, self.floor, weight)
        if grasp > .6 and actor.face_override is None:
            actor.rig.set_action_face(1)
        self.passenger.rig.draw()
        if grasp > 0.:
            self._grasp(grasp)
        else:
            self.grips.clear()
        actor.rig.draw()
        self.contact_active = grasp > .04
        self.passenger.redraw()
        actor.redraw()
        return t < self.duration+self.release_time

    def _release_pet(self, pet, interruptor, interrupted):
        if pet is self.passenger:
            self.grips.clear()
            if interrupted:
                pet.rig.draw()
        super()._release_pet(pet, interruptor, interrupted)
