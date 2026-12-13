"""Maintain a grabbed contact and point a free hand towards the cursor."""
import math

from PySide6.QtCore import QPointF

from deskpet.animation.contacts import free_hands, world_anchor
from deskpet.animation.rig import HAND


class PinnedPose:
    def __init__(self, anchor):
        self.anchor = QPointF(anchor)
        self.side = None
        self.weight = 0.
        self.target = QPointF()

    def align(self, pet):
        pet.root = self.anchor-pet.held_offset()

    def advance(self, pet, cursor, dt, now):
        """Blend the reaction with a free-hand target and restore the grabbed contact."""
        rig = pet.rig
        rig.step(dt, pet.side, 1., pet.angle*pet.facing, air=pet.air,
                 face=pet.face_override or 0, grip=pet.grip, redraw=False)
        self.align(pet)
        pointing = self.pointing_goal(pet, cursor, dt)
        weight = pet.apply_tickle(pet.tickle_phase(now), pointing=pointing)
        if not weight and pointing is not None:
            side, offset, blend = pointing
            rig.aim_hand(side, rig.shoulder(side)+offset, blend, redraw=False)
        self.align(pet)
        rig.draw()

    def pointing_goal(self, pet, cursor, dt):
        """Track the cursor and return a target offset from an available shoulder."""
        rig = pet.rig
        free = [side for side in free_hands(rig) if (pet.grip, pet.side) != (HAND, side)]
        offset = cursor-world_anchor(pet, "chest")
        distance = math.hypot(offset.x(), offset.y())
        radius = max(72., .85*rig.standing_height)
        near = bool(free) and distance < radius and not pet.passes_mouse_input and not pet.menu_open
        blend = 1.-math.exp(-14.*dt)
        if self.side not in free:
            self.side = None
            self.weight = 0.
        if near:
            if self.side is None:
                self.side = min(free, key=lambda side: (world_anchor(pet, "shoulder", side)-cursor).manhattanLength())
                self.target = QPointF(cursor)
            self.target += (cursor-self.target)*blend
        desired = min(1., 3.*(1.-distance/radius)) if near else 0.
        self.weight += (desired-self.weight)*blend
        if self.side is None or self.weight <= .01:
            self.side = None
            return None
        inverse, _ = pet.basis().inverted()
        ray = inverse.map(self.target-pet.root)-rig.shoulder(self.side)
        length = math.hypot(ray.x(), ray.y())
        if length >= 2.:
            return self.side, ray*(.90*rig.arm_span(self.side)/length), self.weight
        return None
