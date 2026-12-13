"""A grounded bow with a brief smile at the low point."""
from deskpet.animation.actions._base import ease
from deskpet.animation.actions._gesture import GestureAction


class Bow(GestureAction):
    """Acknowledge a partner using the head and chest of the standing pose."""

    action = "bow"

    def pose(self):
        phase = self.elapsed / self.duration
        # The chin dips first, stays low while the torso rises, then lifts.
        chin = ease(phase / .29) * ease((1. - phase) / .34)
        torso = ease((phase - .06) / .34) * ease((.96 - phase) / .41)
        self.rig.rotate_joint("chest", 24., self.intensity * torso, redraw=False)
        self.rig.rotate_joint("head", 9., self.intensity * chin, redraw=False)
        if self.actor.face_override is None and self.intensity * torso > .23:
            self.rig.set_action_face(1)
