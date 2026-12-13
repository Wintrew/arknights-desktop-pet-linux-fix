"""Two standing operators meet palms, then run in the same direction."""
import math

from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import PairAction, step_grounded
from deskpet.animation.actions._running import pose_running
from deskpet.animation.contacts import free_hands, reach_hand, world_anchor


def run_progress(time, duration, ramp):
    """Integrate a smooth acceleration ramp, steady speed and a mirrored stop."""
    if time <= 0.:
        return 0.
    if time >= duration:
        return 1.
    if time > duration-ramp:
        return 1.-run_progress(duration-time, duration, ramp)
    if time < ramp:
        phase = time/ramp
        return ramp*phase**3*(1.-.5*phase)/(duration-ramp)
    return (time-.5*ramp)/(duration-ramp)


def joined_hands(a, b, reach_a, reach_b):
    """在两侧肩膀都能触及的范围里下垂牵手，避免挥臂时把手抬到脸上。"""
    # Start on the shoulder line, split in proportion to the arm lengths.
    # The two reach circles bound the available vertical drop at this x.
    middle = a+(b-a)*(reach_a/max(1., reach_a+reach_b))
    lowest = middle.y()+.58*min(reach_a, reach_b)
    for shoulder, radius in ((a, reach_a), (b, reach_b)):
        dy = math.sqrt(max(0., radius**2-(middle.x()-shoulder.x())**2))
        lowest = min(lowest, shoulder.y()+dy)
    return QPointF(middle.x(), max(middle.y(), lowest))


class HandRun(PairAction):
    action = "hand_run"

    def __init__(self, actor, passenger):
        super().__init__(actor, passenger)
        self.available_hands = tuple(free_hands(pet.rig) for pet in self.pets)
        if not all(self.available_hands):
            self.can_start = False
            return
        self.direction = -self.toward
        height = max(pet.rig.standing_height for pet in self.pets)
        self.gap = .36*min(pet.rig.standing_height for pet in self.pets)
        self.start = tuple(pet.root.x() for pet in self.pets)
        if self.manual:
            # No runway is required when the player chooses which way to go.
            margin = min(.42*height, (self.area.width()-1-self.gap)*.5)
            self.margins = (margin+max(0., -self.toward*self.gap),
                            margin+max(0., self.toward*self.gap))
            left, right = self.area.left()+self.margins[0], self.area.right()-self.margins[1]
            self.travel = self.run_blend = 0.
        else:
            left = self.area.left()+.37*height+(self.gap if self.direction < 0 else 0.)
            right = self.area.right()-.37*height-(self.gap if self.direction > 0 else 0.)
        self.stage = min(right, max(left, (self.start[0]+self.start[1]+self.direction*self.gap)*.5))
        self.distance = min(self.area.width()*.30, (self.stage-left) if self.direction < 0 else (right-self.stage))
        self.can_start = self.area.width() > self.gap+1 if self.manual else self.distance >= .35*height
        speed = min(pet.rig.walk_speed for pet in self.pets)
        self.duration = max(1., self.distance/max(95., 2.15*speed))
        self.ramp = min(.29, .24*self.duration)
        self.approach_time = max(.45, max(abs(x-(self.stage-self.direction*self.gap*i))
                                        for i, x in enumerate(self.start))/max(55., speed))
        self.hands = self._inside_hands()
        self.stride = .59*min(pet.rig.standing_height for pet in self.pets)
        self.run_bases = None
        self.wrist_offset = None
        self.elapsed = 0.

    def _inside_hands(self):
        choices = (min, max) if self.direction == -self.toward else (max, min)
        return tuple(choose(sides, key=lambda side: pet.rig.shoulder(side).x())
                     for pet, sides, choose in zip(self.pets, self.available_hands, choices))

    @property
    def can_jump(self):
        return self.run_bases is not None

    def _move_together(self, dt):
        """按实走距离推进跑步周期，掉头时换手，保留两人的左右站位。"""
        last_scale = self.manual.scale
        dx, dz = self.manual.move_pair(self, dt, *self.margins)
        scale = self.manual.scale
        distance = math.hypot(dx, dz)
        self.travel += distance / ((last_scale+scale)*.5)
        if self.manual.jump:
            self.run_blend = 0.
        else:
            self.run_blend = max(0., min(1., self.run_blend+(dt if distance else -dt)/.12))
        if dx*self.direction < 0.:
            self.direction *= -1
            self.hands = self._inside_hands()
            self.wrist_offset = None
        self.passenger.root.setX(self.actor.root.x()+self.toward*self.gap*scale)
        for pet in self.pets:
            pet.facing = self.direction
            pet.angle = 0.
            step_grounded(pet, pet.root.x(), dt, False, self.floor, redraw=False, scale=scale,
                          jump=self.manual.jump)

    def advance(self, dt):
        self.elapsed += dt
        run_at = self.elapsed-self.approach_time-.27
        scale = 1.
        if self.manual and run_at >= 0.:
            self._move_together(dt)
            scale = self.manual.scale
            grasp, run_weight, traveled = 1., ease(self.run_blend), self.travel
        else:
            meet = ease(self.elapsed/self.approach_time)
            grasp = ease((run_at+.27)/.27)*(1.-ease((run_at-self.duration)/.30))
            run_weight = ease(min(run_at, self.duration-run_at)/self.ramp)
            traveled = self.distance*run_progress(run_at, self.duration, self.ramp)
            for i, (pet, start) in enumerate(zip(self.pets, self.start)):
                station = self.stage-self.direction*self.gap*i
                moving = meet < 1. and abs(station-start) > .5
                pet.facing = (1 if station > start else -1) if moving else self.direction
                pet.angle = 0.
                step_grounded(pet, start+(station-start)*meet+self.direction*traveled,
                              dt, moving, self.floor, redraw=False)
        phase = traveled/self.stride
        if run_at >= 0. and self.run_bases is None:
            self.run_bases = tuple(((pet.rig.sole_point(0).x()+pet.rig.sole_point(1).x())*.5,
                                    pet.rig.support()[2]) for pet in self.pets)
        for i, pet in enumerate(self.pets):
            if run_weight > 0.:
                center, offset = self.run_bases[i]
                standing_y = self.floor+offset*scale
                pet.root.setY(pet.root.y()+(standing_y-pet.root.y())*run_weight)
                local_phase = phase+.11*i
                pose_running(pet, local_phase, self.stride, center, self.floor, run_weight, scale=scale)
                hand = 1-self.hands[i]
                if hand in self.available_hands[i]:
                    shoulder = pet.rig.shoulder(hand)
                    span = pet.rig.arm_span(hand)
                    swing = math.cos(math.tau*(local_phase+.5*hand))
                    pet.rig.aim_hand(hand, shoulder+QPointF(.45*swing*span, (.69-.12*swing)*span),
                                     run_weight, redraw=False)
            if pet.face_override is None and grasp > .6:
                pet.rig.set_action_face(1)
        if grasp > 0.:
            a, b = (world_anchor(pet, "shoulder", hand) for pet, hand in zip(self.pets, self.hands))
            reach_a, reach_b = (pet.rig.arm_span(hand) for pet, hand in zip(self.pets, self.hands))
            goal = joined_hands(a, b, reach_a*scale, reach_b*scale)
            # Smooth the joined hands in the moving pair's frame of reference.
            pivot = QPointF((self.actor.root.x()+self.passenger.root.x())*.5, self.floor)
            offset = (goal-pivot)/scale
            if self.wrist_offset is None:
                self.wrist_offset = offset
            else:
                self.wrist_offset += (offset-self.wrist_offset)*-math.expm1(-28.*dt)
            for pet, hand in zip(self.pets, self.hands):
                reach_hand(pet, hand, pivot+self.wrist_offset*scale, grasp, redraw=False, elbow_down=True)
        self.contact_active = grasp > .04
        for pet in self.pets:
            pet.rig.draw()
        # Either window may composite a partner's joints. Both poses must
        # be rasterized before either window reads the other's silhouette.
        for pet in self.pets:
            pet.redraw()
        return self.manual is not None or run_at < self.duration+.31
