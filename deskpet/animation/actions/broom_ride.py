"""Fly Angelina's broom on a scripted path or under mouse control."""
import math

from PySide6.QtCore import QPointF
from PySide6.QtGui import QCursor

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import PairAction, step_grounded
from deskpet.desktop.pointer_buttons import left_button_pressed


ANGELINA = "予愿安洁莉娜"


class BroomRide(PairAction):
    action = "broom_ride"
    takeoff = .62

    def __init__(self, actor, passenger, *, follow_cursor=False):
        super().__init__(actor, passenger)
        if passenger is None or actor.rig.name == ANGELINA:
            self.pilot, self.rider = actor, passenger
        else:
            self.pilot, self.rider = passenger, actor
        self.front_index = self.pets.index(self.pilot)
        self.crew = (self.pilot, self.rider) if self.rider else (self.pilot,)
        height = self.pilot.rig.standing_height
        self.crew_height = max(pet.rig.standing_height for pet in self.crew)
        self.spacing = max(.42*height, .28*self.rider.rig.standing_height+.15*height) if self.rider else 0.
        self.extension = max(0., 1.5*(self.spacing/height-.42))
        self.lift = min(.54*height, self.area.height()*.20)
        self.direction = self.pilot.facing
        if self.rider is not None:
            self.direction = 1 if self.rider.root.x() <= self.pilot.root.x() else -1
        self.follow_cursor = follow_cursor
        self.start = tuple(pet.root.x() for pet in self.crew)
        margin = .72*self.crew_height
        left = self.area.left()+margin+(self.spacing if self.direction > 0 else 0.)
        right = self.area.right()-margin-(self.spacing if self.direction < 0 else 0.)
        self.stage = max(left, min(right, self.start[0]))
        self.distance = min(self.area.width()*.31, (right-self.stage) if self.direction > 0 else (self.stage-left))
        self.flight_time = max(2.2, self.distance/130.)
        self.left = self.area.left()+margin+.5*self.spacing
        self.right = self.area.right()-margin-.5*self.spacing
        if follow_cursor:
            center = max(self.left, min(self.right, self.start[0]-.5*self.direction*self.spacing))
            self.stage = center+.5*self.direction*self.spacing
        else:
            center = self.stage-.5*self.direction*self.spacing
        horizontal_room = self.right > self.left if follow_cursor else self.distance >= .38*height
        self.can_start = (self.pilot.rig.name == ANGELINA and horizontal_room
                          and self.area.height() >= 1.6*self.crew_height)
        self.approach_time = max(.42, max(abs(x-(self.stage-self.direction*i*self.spacing))
                                         for i, x in enumerate(self.start))/95.)
        self.elapsed = 0.
        self.position = QPointF(center, self.floor)
        self.turn = float(self.direction)
        self.bank = self.weight = 0.
        self.button_down = left_button_pressed() if follow_cursor else False
        self.landing_from = None

    def request_landing(self):
        """Freeze the target at the current position and begin a slow descent."""
        if self.landing_from is not None:
            return
        self.landing_from = QPointF(self.position)
        self.landing_duration = max(1.15, min(2.6, (self.floor-self.position.y())/190.))
        self.landing_time = 0.
        self.landing_turn, self.landing_bank, self.landing_weight = self.turn, self.bank, self.weight
        self.direction = 1 if self.turn >= 0. else -1

    def advance(self, dt):
        if self.follow_cursor and self.landing_from is None:
            down = left_button_pressed()
            if down and not self.button_down:
                self.request_landing()
            self.button_down = down
        self.elapsed += dt
        time = self.elapsed-self.approach_time
        if self.landing_from is not None and self.landing_weight <= 0.:
            return False
        if time < 0.:
            phase = ease(self.elapsed/self.approach_time)
            for i, pet in enumerate(self.crew):
                target = self.stage-self.direction*i*self.spacing
                x = self.start[i]+(target-self.start[i])*phase
                moving = abs(x-pet.root.x()) > .03
                pet.facing = (1 if x > pet.root.x() else -1) if moving else self.direction
                step_grounded(pet, x, dt, moving, self.floor, walk_broom=pet is self.pilot)
                pet.redraw()
            return True
        if self.follow_cursor:
            return self._advance_cursor_flight(dt, time)

        landing = .72
        progress = ease((time-self.takeoff)/self.flight_time)
        weight = ease(time/self.takeoff)*(1.-ease((time-self.takeoff-self.flight_time)/landing))
        self.position.setX(self.stage+self.direction*(self.distance*progress-.5*self.spacing))
        bob = .036*self.pilot.rig.standing_height*math.sin(6.*time)
        self.position.setY(self.floor-(self.lift+bob)*weight)
        self.bank = .075*self.direction*math.sin(2.*math.pi*progress)*weight
        self._pose(dt, time, weight, self.direction)
        return time < self.takeoff+self.flight_time+landing+.16

    def _advance_cursor_flight(self, dt, time):
        height = self.pilot.rig.standing_height
        if self.landing_from is not None:
            self.landing_time += dt
            progress = self.landing_time/self.landing_duration
            settle = ease(progress)
            self.position.setY(self.landing_from.y()+(self.floor-self.landing_from.y())*settle)
            self.weight = self.landing_weight*(1.-ease((progress-.65)/.35))
            self.turn = self.landing_turn+(self.direction-self.landing_turn)*ease(progress/.45)
            self.bank = self.landing_bank*(1.-settle)
        elif time < self.takeoff:
            self.weight = ease(time/self.takeoff)
            self.position.setY(self.floor-self.lift*self.weight)
        else:
            cursor = QCursor.pos()
            target = QPointF(max(self.left, min(self.right, cursor.x())),
                             max(self.area.top()+1.10*self.crew_height,
                                 min(self.floor-.22*height, cursor.y()+.30*height)))
            delta = target-self.position
            if abs(delta.x()) > .12*height:
                self.direction = 1 if delta.x() > 0. else -1
            turn_delta = self.direction-self.turn
            self.turn += max(-dt/.14, min(dt/.14, turn_delta))
            speed = max(420., 2.8*height)
            distance = math.hypot(delta.x(), delta.y())
            travel = delta*min(-math.expm1(-4.*dt), speed*dt/max(1., distance))
            self.position += travel
            bank = .12*travel.x()/max(1., speed*dt)
            self.bank += (bank-self.bank)*(-math.expm1(-8.*dt))
            self.weight = 1.
        # Mirror the whole group through the same narrow side silhouette.
        mirror = math.sin(.5*math.pi*self.turn)
        mirror = math.copysign(max(.025, abs(mirror)), mirror)
        self._pose(dt, time, self.weight, mirror)
        return self.landing_from is None or self.landing_time < self.landing_duration

    def _pose(self, dt, time, weight, mirror):
        """Place the crew with one projected flight pivot and seat anchor."""
        height = self.pilot.rig.standing_height
        pilot, rider = self.pilot, self.rider
        for pet in self.crew:
            pet.facing = self.direction
            pet.angle = self.bank
            pet.broom_mirror = mirror
        pilot.rig.set_broom(1., self.extension*weight)
        pilot.rig.walk(weight > .02)
        pilot.rig.step(dt, 0, 0., 0., face=pilot.face_override if pilot.face_override is not None else 1,
                       redraw=False)
        grip = pilot.rig.broom_grip()
        shaft_rise = 0.
        if grip is not None:
            hand, point, shaft_rise = grip
            pilot.rig.aim_hand(hand, point, weight, redraw=False)
        pilot.rig.draw()
        basis = pilot.basis()
        offset = basis.map(QPointF(.5*self.spacing, 0.))
        pilot.root = self.position+offset+QPointF(0., pilot.rig.support()[2])
        if rider is not None:
            if weight > .48:
                rider.rig.sit()
            else:
                rider.rig.walk(False)
            rider.rig.step(dt, 0, 0., 0., face=rider.face_override if rider.face_override is not None else 1,
                           seat_swing=.22*weight*math.sin(7.*time))
            seat = pilot.root+basis.map(pilot.rig.hip()+QPointF(-self.spacing, .08*height-shaft_rise))
            seated = seat-basis.map(rider.rig.hip())
            standing = QPointF(self.position.x()-offset.x(), self.floor+rider.rig.support()[2])
            rider.root = standing*(1.-weight)+seated*weight

        for pet in self.crew:
            pet.redraw()

    def release(self, interruptor=None, *, interrupted=False):
        if interrupted:
            self.pilot.rig.set_broom(0.)
            self.pilot.rig.draw()
        else:
            self.pilot.rig.walk_broom_mix = 1.
        for pet in self.pets:
            pet.broom_mirror = None
            if pet is not interruptor and interrupted and pet.root.y() < self.floor-.15*pet.rig.standing_height:
                pet.leave_window()
        super().release(interruptor, interrupted=interrupted)
