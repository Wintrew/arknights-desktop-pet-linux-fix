"""Use the operator's normal Sit motion without spawning a desktop bench."""
from PySide6.QtCore import QPointF

from deskpet.animation.wheelchair import seat_projection


_MIX = .26  # Same transition as the standing-to-bench motion.


class Sitting:
    def __init__(self, pet, direction, rise, *, from_recline=False):
        self.pet = pet
        self.rig = rig = pet.rig
        self.elapsed = 0.
        self.rise = rise
        rig.walk(False)
        rig.sit(on_furniture=True)
        # In model space a quarter turn maps the front of the seat to the left.
        pet.facing = -1 if direction in (1, 2) else 1
        if seat_projection(rig) is not None:
            pet.facing *= -1
        if from_recline:
            self.step(_MIX)

    def step(self, dt):
        pet, rig = self.pet, self.rig
        self.elapsed += dt
        face = pet.face_override
        if face is None:
            face = 4 if rig.name == "阿米娅" else 0
        rig.step(dt, pet.side, 0., 0., face=face, redraw=not rig.wheelchair)
        if rig.wheelchair:
            # The passenger is already seated. Only hide the chair layer while
            # using the cushion, preserving the user's mobility preference.
            rig.wheelchair_layout = rig.turn_projection = None
            rig.draw_front()

    def offset(self, pet):
        hip = self.rig.hip()
        seated = QPointF(-pet.facing*hip.x(), -hip.y()-6.*self.rig.scale)*pet.control.scale
        if self.elapsed >= _MIX:
            return seated
        t = self.elapsed/_MIX
        t = t*t*(3.-2.*t)
        start = QPointF(0., pet.ground_offset()+self.rise*pet.control.furniture.unit)
        return start+(seated-start)*t

    def stop(self):
        if self.pet.rig is self.rig and self.rig.handle:
            self.rig.walk(False)
            self.rig.step(_MIX, self.pet.side, 0., 0., walk_broom=True)
