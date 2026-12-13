"""Interpolate running foot trajectories while preserving desktop contact."""
import math

from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import ease


STANCE = .38


def foot_sample(phase, stride, height):
    """Sample tread offset, clearance and pitch over one stride of a leg."""
    phase %= 1.
    reach = .5*STANCE*stride
    if phase < STANCE:
        stance = phase/STANCE
        pitch = -8.*(1.-ease(stance/.32))+21.*ease((stance-.61)/.39)
        # As the root advances, the sole retreats by the same distance.
        return reach-phase*stride, 0., pitch

    swing = (phase-STANCE)/(1.-STANCE)
    # The cubic matches the ground-relative speed at takeoff and touchdown.
    x = -reach+2.*reach*ease(swing)-(1.-STANCE)*stride*swing*(1.-swing)*(1.-2.*swing)
    lift = .21*height*ease(swing/.33)*(1.-ease((swing-.33)/.67))
    pitch = 21.*(1.-ease(swing/.47))-8.*ease((swing-.49)/.51)
    return x, lift, pitch


def pose_running(pet, phase, stride, center, ground, weight, *, scale=1.):
    """Apply body compression and two independent sole trajectories to the sampled rig."""
    height = pet.rig.standing_height
    # Compress through midstance and rise smoothly into the next step.
    compression = .042+.027*math.cos(2.*math.tau*(phase-.5*STANCE))
    pet.root.setY(pet.root.y()+height*compression*weight*scale)
    pet.angle = pet.facing*.12*weight
    inverse, _ = pet.basis().inverted()
    # The IK solver takes a unit up vector and lengths in the unscaled rig.
    up = inverse.map(QPointF(0., -scale))
    targets = []
    correction = 0.
    for side in (0, 1):
        x, lift, pitch = foot_sample(phase+.5*side, stride, height)
        target = QPointF(pet.root.x()+pet.facing*(center+x)*scale, ground-lift*scale)
        pitch -= math.degrees(pet.angle)*pet.facing
        local = inverse.map(target-pet.root)
        # As either sole rises, its target naturally falls within reach.
        # Keep the reach correction continuous through takeoff and landing.
        correction = max(correction, pet.rig.sole_support_drop(side, local, pitch, up))
        targets.append((local, pitch))
    correction = min(.072*height, correction)*weight
    pet.root.setY(pet.root.y()+correction*scale)
    for side, (local, pitch) in enumerate(targets):
        pet.rig.aim_sole(side, local+up*correction, pitch, weight)
