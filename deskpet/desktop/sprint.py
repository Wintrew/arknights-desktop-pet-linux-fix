"""水灯心的连点加速，沿用牵手跑的脚步和桌宠的落地恢复。"""
import math
import random
import time

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from deskpet.animation.actions._running import pose_running
from deskpet.animation.contacts import free_hands
from deskpet.animation.rig import HAND, LEG
from deskpet.animation.wheelchair import uses_seat
from deskpet.desktop.screen_edges import DOWN, surface_floor


DURATION = 10.
TRIP_CLICKS = 5
TRIP_CHANCE = .30


class Sprint:
    def __init__(self):
        self.cancel()
        self.clicks = 0
        self.until = 0.
        self.phase = 0.
        self.base = None
        self.near = set()

    def cancel(self):
        self.origin = None

    def press(self, pet, event):
        self.cancel()
        if (event.button() != Qt.LeftButton or pet.mode not in ("walk", "hover")
                or pet.surface != DOWN or pet.exit_direction is not None or pet.descent
                or pet.menu_open or pet.rig.carrying or uses_seat(pet.rig)
                or pet.control.editor or (pet.control.furniture and pet.control.furniture.pose)
                or pet.effects.target.contains(event.position())
                or not pet.body_region.contains(event.position().toPoint())):
            return
        self.origin = event.globalPosition()
        self.pressed = time.monotonic()

    def move(self, event):
        if (self.origin is not None and
                (event.globalPosition()-self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.cancel()

    def release(self, pet, event):
        self.move(event)
        if self.origin is None:
            return False
        self.cancel()
        now = time.monotonic()
        if (event.button() != Qt.LeftButton or pet.hands_free_drag
                or now-self.pressed >= QApplication.startDragTime()/1000.
                or pet.mode not in ("held", "walk", "hover") or pet.pin_lifted
                or uses_seat(pet.rig) or pet.rig.carrying):
            return False
        if not self.active(now):
            self.phase = 0.
            self.base = None
        self.clicks += 1
        self.until = now+DURATION
        if not pet.control.active:
            # The ordinary press may already have picked up a hand or boot.
            # A stationary click should resume travel without a landing delay.
            pet.cancel_pointer_interaction()
            pet.clear_window_highlight()
            pet.mode = "walk"
            pet.grip = HAND
            pet.angle = pet.spin = pet.weight = pet.air = pet.hands = pet.grip_speed = 0.
            pet.velocity = QPointF()
            pet.skip_hover = True
            pet.rig.walk(True)
        event.accept()
        return True

    def active(self, now=None):
        if not self.clicks:
            return False
        if (time.monotonic() if now is None else now) >= self.until:
            self.clicks = 0
            self.near.clear()
            return False
        return True

    @property
    def factor(self):
        return 1.+.2*self.clicks

    def walk(self, pet, area, stride):
        if uses_seat(pet.rig) or pet.rig.carrying:
            pet.walk_across_displays(area, stride)
            return
        start = pet.root.x()
        pet.walk_across_displays(area, stride*self.factor)
        if pet.mode == "walk" and pet.surface == DOWN:
            self.pose(pet, abs(pet.root.x()-start), surface_floor(area, DOWN), 1.)
            self.pass_by(pet, start)

    def pose(self, pet, distance, floor, scale):
        """Advance the gait by actual travel, including projected manual movement."""
        rig = pet.rig
        height = rig.standing_height
        stride = .59*height
        self.phase = (self.phase+distance/(stride*scale)) % 1.
        if self.base is None:
            # The underlying walk shifts both feet sideways. Use one neutral
            # origin for the run so a planted foot stays put as the body moves.
            center = .5*(rig.sole_point(0).x()+rig.sole_point(1).x())
            self.base = center/height, rig.support()[2]/height
        center, offset = self.base
        pet.spin = 0.
        pet.root.setY(floor+offset*height*scale)
        pose_running(pet, self.phase, stride, center*height, floor, 1., scale=scale)
        for hand in free_hands(rig):
            swing = math.cos(math.tau*(self.phase+.5*hand))
            target = rig.shoulder(hand)+QPointF(.45*swing, .69-.12*swing)*rig.arm_span(hand)
            rig.aim_hand(hand, target, 1., redraw=False)

    def pass_by(self, pet, start):
        """One roll per encounter, even at high frame rates or if a step spans a whole guest."""
        desk, end = pet.desktop, pet.root.x()
        if (self.clicks < TRIP_CLICKS or not desk or pet.control.depth > 1.
                or pet.control.platform_height or pet.control.jump):
            self.near.clear()
            return
        if abs(end-start) < .01:
            return
        near = set()
        for other in (desk.home, *desk.visitor_pets):
            if (other is pet or other.surface != DOWN or other.gravity_direction != DOWN
                    or other.display != pet.display or other.isHidden() or other.control.active
                    or other.mode not in ("walk", "hover") or other.exit_direction is not None
                    or other.menu_open or other.descent or other.portal or other.file_drag_over
                    or other.rig.carrying or uses_seat(other.rig) or desk.policy_controls(other)):
                continue
            reach = .17*min(pet.rig.standing_height, other.rig.standing_height)
            x = other.root.x()
            if min(start, end)-reach <= x <= max(start, end)+reach:
                near.add(id(other))
                if id(other) not in self.near and random.random() < TRIP_CHANCE:
                    _stumble(other, 1 if end > start else -1)
        self.near = near


def _stumble(pet, direction):
    """Pitch forward over a caught foot, then hand off to the normal fall and recovery."""
    pet.rig.walk(False)
    pet.grip = LEG
    pet.begin_fall()
    pet.spin = direction*12.
    pet.velocity = QPointF(direction*100., -150.)*math.sqrt(pet.size_percent/100.)
    pet.skip_hover = True
