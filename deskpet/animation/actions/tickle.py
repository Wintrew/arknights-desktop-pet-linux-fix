"""Layer a full-body recoil and laugh over the current pose."""
import math

from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._gesture import GestureAction
from deskpet.animation.contacts import free_hands
from deskpet.animation.rig import CHEST, HAND, LEG


def _dodge_feet(rig, phase, intensity, weight, contact):
    if contact is not None:
        for side in (0, 1):
            if contact != (LEG, side):
                tuck = weight*(.66+.34*math.sin(math.tau*(2.*phase+.5*side)))
                rig.rotate_leg(side, -32., 60., 10., tuck, redraw=False)
        return

    height = rig.standing_height
    # Stagger the lifts so one shoe can support the crouch throughout.
    for side, start in enumerate((.06, .42)):
        lift = intensity*ease((phase-start)/.14)*ease((start+.34-phase)/.20)
        if lift > 0.:
            sole = rig.sole_point(side)
            dodge = QPointF((2*side-1)*.062, -.115)*height*lift
            rig.aim_sole(side, sole+dodge, -14.*lift, ease(lift/.28))


def _guard_torso(rig, phase, weight, contact, pointing):
    chest, hip = rig.grip_point(CHEST, 0), rig.hip()
    hands = sorted(rig.profile.hand_sides, key=lambda side: rig.shoulder(side).x())
    empty = free_hands(rig)
    for index, side in enumerate(hands):
        if contact == (HAND, side):
            continue
        shoulder = rig.shoulder(side)
        span = rig.arm_span(side)
        pulse = .5+.5*math.sin(math.tau*(2.*phase+.5*index))
        outward = 2*index-1 if len(hands) > 1 else math.copysign(1., shoulder.x()-chest.x())
        guard = chest+(hip-chest)*(.48+.15*index)
        guard.setX(guard.x()+outward*(.34+.14*pulse)*span)
        guard.setY(max(shoulder.y()+.30*span, guard.y()-.15*pulse*span))
        if side not in empty:
            # Draw a held item a little closer while keeping its grip intact.
            palm = rig.palm(side)
            guard = palm+(guard-palm)*.28
        blend = weight*(.82+.18*pulse)
        if pointing is not None and pointing[0] == side:
            _, offset, strength = pointing
            steer = strength*(1.-ease(weight/.55))
            guard = (guard*blend+(shoulder+offset)*steer)/(blend+steer)
            blend = min(1., blend+steer)
        rig.aim_hand(side, guard, blend, redraw=False)


def tickle_pose(rig, phase, intensity, *, contact=None, pointing=None, smile=True):
    """Add a curl, guarding arms and dodging feet, then return the reaction weight.

    contact is the pinned (grip, side), or None for a grounded rig. The caller
    keeps that anchor fixed after applying this local pose.
    pointing can supply a side, shoulder-relative goal, and blend for a pinned
    arm to ease between pointing and guarding with a single IK solve.
    """
    weight = intensity*ease(phase/.12)*ease((1.-phase)/.48)
    if weight <= 0.:
        return 0.
    shiver = math.sin(math.tau*2.5*phase)
    curl = weight*(.86+.14*shiver)
    if contact is None:
        rig.crouch(.065*rig.standing_height*curl, redraw=False)
    else:
        rig.rotate_joint("waist", 18., curl, redraw=False)
    rig.rotate_joint("chest", 22.+5.*shiver, curl, redraw=False)
    rig.rotate_joint("head", 9.-8.*shiver, curl, redraw=False)
    _dodge_feet(rig, phase, intensity, weight, contact)
    _guard_torso(rig, phase, weight, contact, pointing)
    if smile and weight > .10:
        rig.set_action_face(2 if phase < .18 else 1)
        squeeze = (phase-.19)/.44
        if 0. < squeeze < 1.:
            rig.set_blink(squeeze)
    return weight


class Tickle(GestureAction):
    """Play a ticklish reaction while keeping the actor in place."""

    action = "tickle"

    def pose(self):
        tickle_pose(self.rig, self.elapsed/self.duration, self.intensity,
                    smile=self.actor.face_override is None)
        self.align_feet()
