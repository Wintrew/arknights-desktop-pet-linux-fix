"""Play the operator's own Sleep clip on a bed or sofa in manual control."""
import math

from PySide6.QtCore import QPointF


class Recline:
    def __init__(self, pet):
        self.pet = pet
        self.rig = rig = pet.rig
        self.angle = pet.angle
        self.elapsed = 0.
        # The three Reverse: 1999 sleep clips are authored upright. Reorient
        # their existing pose in the pet's normal drawing and hit-test basis.
        self.upright = rig.profile.asset.startswith("re1999_")
        self._orient()
        self.anchor = self._anchor()

    def _orient(self):
        self.pet.angle = -self.pet.facing * math.pi/2 if self.upright else 0.

    def _anchor(self):
        """Bind once in standing-height units so breathing does not slide the body."""
        rig = self.rig
        height = rig.standing_height
        center = rig.paint_rect().center()
        hip = rig.hip()
        if self.upright:
            return QPointF(center.y()/height, -hip.x()/height + .09)
        # Some clips include an off-centre prop. Keep it from shifting the
        # operator away from the cushion, and use the pelvis for seat contact.
        x = max(-.12, min(.12, center.x()/height))
        return QPointF(x, hip.y()/height + .055)

    def offset(self, pet):
        """Logical pixels from the mattress centre to the operator root."""
        return QPointF(-pet.facing*self.anchor.x(), -self.anchor.y()) * (
            pet.rig.standing_height * pet.control.scale)

    def step(self, dt):
        if self.pet is not None and self.pet.rig is self.rig and self.rig.handle:
            self.elapsed += dt
            self._orient()
            self.rig.sleep(self.elapsed)

    def stop(self):
        pet, self.pet = self.pet, None
        if pet is not None:
            pet.angle = self.angle
            if pet.rig is self.rig and self.rig.handle:
                self.rig.step(0., pet.side, 0., 0., walk_broom=bool(self.rig.walk_broom_mix))


def start(pet):
    """Begin at clip time zero. Return None if this model has no sleep clip."""
    if pet.rig.sleep(0.):
        return Recline(pet)
    return None
