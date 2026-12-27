"""Short, interruptible two-person routes on a single desktop floor."""
import math

from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import step_grounded
from deskpet.animation.actions._running import pose_running
from deskpet.animation.actions.hand_run import run_progress
from deskpet.animation.contacts import free_hands
from deskpet.animation.wheelchair import uses_seat
from deskpet.desktop.screen_edges import DOWN, surface_floor
from deskpet.social.planner import MAX_DISTANCE


def _available(pet, kind):
    d = pet.desktop
    return (d and pet.rig.handle and d.contact_available(pet) and pet.mode == "walk"
            and pet.exit_direction is None and pet.gravity_direction == DOWN
            and not (d.cup or d.stool_race or d.home.control.active or pet.fullscreen_hidden
                     or pet.control.active or pet.control.pending or pet.control.depth or pet.control.room
                     or pet.descent or pet.grab_start is not None or pet.tickle_started is not None
                     or pet.waiting_for_duet or uses_seat(pet.rig)
                     or (pet.sprint and pet.sprint.active())
                     or (kind == "chase" and pet.rig.mount_enabled)
                     or (pet is d.home and (d.net.pending or d.net.active or d.outbound_delivery))))


def _route(leader, follower, kind):
    if (kind not in ("chase", "stroll") or leader is follower
            or leader.desktop is not follower.desktop or leader.display != follower.display
            or not _available(leader, kind) or not _available(follower, kind)):
        return None
    area = leader.display.availableGeometry()
    floor = surface_floor(area, DOWN)
    heights = leader.rig.standing_height, follower.rig.standing_height
    height = sum(heights)*.5
    if height <= 0 or any(not area.left() <= p.root.x() <= area.right()
                          or abs(p.root.y()-p.ground_offset()-floor) > .12*height
                          for p in (leader, follower)):
        return None
    dx = leader.root.x()-follower.root.x()
    direction = (1 if dx > 0 else -1) if dx else leader.facing
    margin = .48*max(heights)
    edge = area.right() if direction > 0 else area.left()
    room = (edge-leader.root.x())*direction-margin
    # Keep their order. At the edge the other actor may lead in the opposite direction.
    adjustment = .78*height-abs(dx)
    if abs(dx) > MAX_DISTANCE*height or room < max(0., adjustment)+.65*height:
        return None
    return direction, height, room, adjustment


def can_move(leader, follower, kind):
    return _route(leader, follower, kind) is not None


class SocialMotion:
    """Both walkers sample a common route on their existing frame timers."""

    def __init__(self, leader, follower, kind):
        self.leader, self.follower = self.pets = (leader, follower)
        self.kind = kind
        self.status = "cancelled"
        route = _route(leader, follower, kind)
        if route is None:
            return  # The invitation may have ended by a wall or after a user action.
        self.direction, height, room, adjustment = route
        self.screen = leader.display
        self.area = self.screen.availableGeometry()
        self.floor = surface_floor(self.area, DOWN)
        self.original = tuple((p.rig, p.size_percent) for p in self.pets)
        self.start = tuple(p.root.x() for p in self.pets)
        self.elapsed = [0., 0.]
        if kind == "chase":
            # A short head start, a visible pause to look back, then a shared stop.
            lead = min(room, 2.15*height)
            follow = lead-adjustment
            self.distances = lead, follow
            self.delay = .36
            first = lead/(1.36*height)+.20
            second = max(first+.42-self.delay, follow/(1.68*height)+.20)
            self.times = first, second
            self.duration = self.delay+second+.38
            self.bases = [None, None]
            self.hands = tuple(free_hands(p.rig) for p in self.pets)
        else:
            # Close an initial gap or let the leader get a few steps ahead.
            self.alignment = max(0., adjustment), max(0., -adjustment)
            self.join = abs(adjustment)/(.62*height)+.20
            speed = max(.30*height, min(.57*height, leader.rig.walk_speed, follower.rig.walk_speed))
            self.distance = min(room-self.alignment[0], 3.6*speed)
            self.distances = tuple(d+self.distance for d in self.alignment)
            self.duration = self.join+self.distance/speed+.20
        self.status = "running"

    def valid(self):
        return (self.status == "running"
                and all(p.rig is rig and p.size_percent == size and p.display == self.screen
                        and _available(p, self.kind)
                        for p, (rig, size) in zip(self.pets, self.original))
                and self.screen.availableGeometry() == self.area)

    def _chase(self, pet, i, t, dt):
        t -= self.delay*i
        duration = self.times[i]
        distance = self.distances[i]*run_progress(t, duration, .20)
        weight = ease(min(t, duration-t)/.20)
        pet.facing = -self.direction if not i and t >= duration else self.direction
        x = self.start[i]+self.direction*distance
        step_grounded(pet, x, dt, False, self.floor, redraw=False)
        rig = pet.rig
        if pet.face_override is None and t >= 0.:
            rig.set_action_face(1)
        if weight <= 0.:
            return
        if self.bases[i] is None:
            self.bases[i] = .5*(rig.sole_point(0).x()+rig.sole_point(1).x()), rig.support()[2]
        center, offset = self.bases[i]
        stride = .59*rig.standing_height
        phase = distance/stride
        pet.root.setY(pet.root.y()+(self.floor+offset-pet.root.y())*weight)
        pose_running(pet, phase, stride, center, self.floor, weight)
        for hand in self.hands[i]:
            swing = math.cos(math.tau*(phase+.5*hand))
            target = rig.shoulder(hand)+QPointF(.45*swing, .69-.12*swing)*rig.arm_span(hand)
            rig.aim_hand(hand, target, weight, redraw=False)

    def _stroll(self, pet, i, t, dt):
        space = self.alignment[i]*run_progress(t, self.join, min(.15, self.join*.4))
        travel = self.distance*run_progress(t-self.join, self.duration-self.join, .20)
        x = self.start[i]+self.direction*(space+travel)
        pet.facing = -self.direction if not i and self.alignment[1] and t < self.join else self.direction
        step_grounded(pet, x, dt, abs(x-pet.root.x()) > .001, self.floor, redraw=False, walk_broom=True)

    def advance(self, dt, pet):
        """Advance just this pet. Only 'running' queues a render, once per actor.

        'completed' and 'cancelled' leave this tick to the normal walk loop.
        """
        if not self.valid():
            self.cancel()
            return self.status
        i = self.pets.index(pet)
        t = self.elapsed[i] = min(self.duration, self.elapsed[i]+dt)
        if abs(self.elapsed[0]-self.elapsed[1]) > .25:
            # A suspended actor must not leave the other one waiting indefinitely.
            self.cancel()
            return self.status
        if min(self.elapsed) >= self.duration:
            pet.root.setX(self.start[i]+self.direction*self.distances[i])
            self._release("completed")
            return self.status
        pet.angle = pet.spin = 0.
        if self.kind == "chase":
            self._chase(pet, i, t, dt)
        else:
            self._stroll(pet, i, t, dt)
        pet.render_motion()
        return self.status

    def _release(self, status):
        self.status = status
        for pet, (rig, _) in zip(self.pets, self.original):
            if (pet.mode == "walk" and pet.rig is rig and rig.handle
                    and not (pet.control.active or rig.carrying or uses_seat(rig))):
                pet.angle = 0.
                rig.walk(True)

    def cancel(self):
        if self.status == "running":
            self._release("cancelled")
