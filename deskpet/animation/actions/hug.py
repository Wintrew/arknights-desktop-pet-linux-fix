"""Two standing operators step in, embrace at torso height, then step apart."""
from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import FaceToFaceAction, step_grounded
from deskpet.animation.blink import BLINK_DURATION, CLOSED_PHASE
from deskpet.animation.contacts import free_hands, reach_hand, world_anchor
from deskpet.animation.rig import CHEST
from deskpet.desktop.contact_overlay import ContactOverlay
from deskpet.desktop.window_edges import raise_overlay


class Hug(FaceToFaceAction):
    """双手分别落在对方的上身和腰侧；只有一只空手时改为单臂拥抱。"""

    action = "hug"
    contact_start = .52
    contact_end = 1.40
    end_time = 1.98

    def __init__(self, actor, passenger):
        super().__init__(actor, passenger)
        self.front_index = 0 if self.heights[0] < self.heights[1] else 1
        self.hands = tuple(sorted(free_hands(p.rig), key=lambda s: p.rig.shoulder(s).x(),
                                  reverse=True) for p in self.pets)
        self.can_start = all(self.hands)
        if not self.can_start:
            return

        # Leave elbow room for the shorter-reaching lead arm at full contact.
        spans = []
        for pet, other, hands in zip(self.pets, reversed(self.pets), self.hands):
            side = hands[0]
            near_chest = other.rig.grip_point(CHEST, 0).x()+.02*other.rig.standing_height
            spans.append(pet.rig.shoulder(side).x()+.91*pet.rig.arm_span(side)+near_chest)
        # A short sleeve or an occupied leading arm must not pull the two
        # heads to the same position. The outer hand can rest on the side.
        # A mouth can be well forward of the root, especially on rigs
        # carrying a clipboard. Reserve space between faces, not roots.
        face_gap = sum(p.rig.mouth().x() for p in self.pets)+.17*min(self.heights)
        gap = max(.21*min(self.heights), face_gap, min(spans))
        self.step_in = .075*min(self.heights)
        self.plan_meeting(gap+2.*self.step_in)

    def gesture(self, dt, elapsed):
        close = ease(elapsed/self.contact_start)
        open_arms = ease((elapsed-self.contact_end)/(self.end_time-self.contact_end))
        weight = close*(1.-open_arms)
        for pet, direction, x in zip(self.pets, self.directions, self.stage):
            pet.facing = direction
            pet.angle = 0.
            x += direction*self.step_in*weight
            step_grounded(pet, x, dt, abs(x-pet.root.x()) > .02, self.floor, redraw=False)

        chests = tuple(world_anchor(pet, "chest").y() for pet in self.pets)
        for i, pet in enumerate(self.pets):
            # Bend the taller partner toward the shorter one's shoulder.
            dip = min(.22*self.heights[i], .86*(max(chests)-chests[i]))
            pet.rig.crouch(dip*weight, redraw=False)
            pet.rig.rotate_joint("chest", 3., weight, redraw=False)
            pet.rig.rotate_joint("head", -11. if i else -8., weight, redraw=False)
            pet.root.setY(self.floor+pet.rig.support()[2])
            # The initiator smiles first, the partner responds as the arms close.
            if pet.face_override is None and (.12 if i == 0 else .30) < elapsed < self.end_time-.16:
                pet.rig.set_action_face(1)
                # Keep the relaxed expression while resting on the shoulder.
                # Both transitions sample the model's calibrated eyelid track.
                start = self.contact_start+.06*i
                duration = self.contact_end-start
                time = elapsed-start
                if 0. < time < duration:
                    phase = min(time/BLINK_DURATION,
                                max(CLOSED_PHASE, 1.-(duration-time)/BLINK_DURATION))
                    pet.rig.set_blink(phase)

        for i, (pet, other, hands) in enumerate(zip(self.pets, reversed(self.pets), self.hands)):
            chest, hip = world_anchor(other, "chest"), world_anchor(other, "hip")
            for level, side in enumerate(hands):
                shoulder = world_anchor(pet, "shoulder", side)
                # The visible wrapping arm crosses the ribcage, the opposite
                # sleeve goes under it. Keep the elbows low on the way out too.
                along = .76 if level else (.30 if i == self.front_index else .55)
                target = chest+(hip-chest)*along
                target += QPointF(other.facing*(.02 if level == 0 else .10)*other.rig.standing_height, 0.)
                ready = shoulder+QPointF(pet.facing*.46, .82)*pet.rig.arm_span(side)
                reach_hand(pet, side, ready*(1.-weight)+target*weight, weight, redraw=False, elbow_down=True)

    def advance(self, dt):
        running = super().advance(dt)
        elapsed = self.elapsed-self.approach_time
        # Keep the smaller face visible, even when that operator initiated
        # the hug. Only the other operator's wrapping arm comes forward.
        self.contact_active = .25 <= elapsed <= self.end_time-.18
        if self.contact_active:
            front, back = self.pets[self.front_index], self.pets[1-self.front_index]
            if self.overlay is None:
                raise_overlay(front)
                self.overlay = ContactOverlay()
                from deskpet.animation.contact_layers import contact_layers
                self.overlay.layers = contact_layers(self)
            self.overlay.refresh(back, front, self.hands[1-self.front_index][0])
        elif self.overlay is not None:
            self.overlay.hide()
        return running

    def release(self, interruptor=None, *, interrupted=False):
        if self.overlay is not None:
            self.overlay.close()
            self.overlay.deleteLater()
            self.overlay = None
        if not interrupted:
            for pet in self.pets:
                pet.facing = -pet.facing
        super().release(interruptor, interrupted=interrupted)
