"""Walk two pets together and bring their raised palms to the same point."""
from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import FaceToFaceAction, step_grounded
from deskpet.animation.contacts import free_hands, reach_hand, world_anchor


class HighFive(FaceToFaceAction):
    """为两名角色安排相对站位，并将两只手掌伸向同一接触点。"""

    action = "high_five"
    front_index = 1
    windup_time = .42
    contact_start = .56
    contact_end = .73
    end_time = 1.12

    def __init__(self, actor, passenger):
        """根据屏幕空间和双方的手臂长度选定击掌位置与站位。"""
        super().__init__(actor, passenger)
        # Each pet faces inward once planted. Use its forward shoulder,
        # including characters which only expose one usable arm.
        choices = tuple(free_hands(pet.rig) for pet in self.pets)
        if not all(choices):
            self.can_start = False
            return
        self.hands = tuple(max(sides, key=lambda side: pet.rig.shoulder(side).x())
                           for pet, sides in zip(self.pets, choices))
        self.reaching_across = any(len(sides) < len(pet.rig.profile.hand_sides)
                                   for pet, sides in zip(self.pets, choices))
        front = sum(pet.rig.shoulder(side).x() for pet, side in zip(self.pets, self.hands))
        # Reserve space between both faces for raised palms and cuffs.
        reach = sum(pet.rig.arm_span(side) for pet, side in zip(self.pets, self.hands))
        gap = max(.18*min(self.heights), front+(.90 if self.reaching_across else .84)*reach)
        self.plan_meeting(gap)

    def gesture(self, dt, elapsed):
        """为双方采样伸手、碰掌和收手的进度，并求解掌心位置。"""
        lift = ease(elapsed/self.windup_time)
        release = ease((elapsed-self.contact_end)/(self.end_time-self.contact_end))
        weight = lift*(1.-release)
        self.contact_active = weight > .04
        strike = ease((elapsed-self.windup_time)/(self.contact_start-self.windup_time))
        strike *= 1.-ease((elapsed-self.contact_end)/.19)
        for pet, direction, x in zip(self.pets, self.directions, self.stage):
            pet.facing = direction
            pet.angle = 0.
            step_grounded(pet, x, dt, False, self.floor, redraw=False)

        shoulder_y = tuple(world_anchor(pet, "shoulder", hand).y() for pet, hand in zip(self.pets, self.hands))
        for pet, y, height in zip(self.pets, shoulder_y, self.heights):
            # A taller pet bends its knees before reaching down to the shorter one.
            dip = min(.24*height, .8*(max(shoulder_y)-y))
            pet.rig.crouch(dip*weight, redraw=False)
            # Lift the chin slightly. Long bangs otherwise hide the point
            # of contact even when the two palms meet exactly.
            pet.rig.rotate_joint("head", -12., weight, redraw=False)
            pet.root.setY(self.floor+pet.rig.support()[2])

        shoulders = tuple(world_anchor(pet, "shoulder", hand) for pet, hand in zip(self.pets, self.hands))
        lengths = [pet.rig.arm_span(side) for pet, side in zip(self.pets, self.hands)]
        fraction = lengths[0]/max(1., sum(lengths))
        meeting = shoulders[0]*(1.-fraction)+shoulders[1]*fraction
        # If the leading hand holds a prop, the other hand has to reach
        # across the chest. Meet just above the prop and below the eyes.
        rise = (.04 if self.reaching_across else .078)*min(self.heights)-.05*abs(self.heights[0]-self.heights[1])
        meeting -= QPointF(0., max(0., rise))
        for pet, hand, shoulder, direction, height in zip(
                self.pets, self.hands, shoulders, self.directions, self.heights):
            offset = QPointF(direction*.165, -.02) if self.reaching_across else QPointF(direction*.115, -.09)
            ready = shoulder+offset*height
            reach_hand(pet, hand, ready*(1.-strike)+meeting*strike, weight, redraw=False, elbow_down=True)
