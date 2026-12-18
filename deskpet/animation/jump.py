"""A short jump over the projected desktop floor, independent of movement."""
from deskpet.animation.recovery import recovery_pose


_TAKEOFF = .10
_LAND = .62
# Fold, thighs, shins, upper arms, forearms and arm blend. Keep the legs
# long at takeoff and touchdown so both ends of the arc meet the floor.
_POSES = (
    (0.,       ( 0,  0,   0,   0,   0, 0.)),
    (.065,     (22, 34, -30, -30, -18, .55)),
    (_TAKEOFF, (-3,  3,  -3,  55,  85, .65)),
    (.21,      ( 3, 27, -26, 114, 138, .82)),
    (.36,      (10, 46, -41, 128, 148, .85)),
    (.53,      ( 5, 22, -19,  86,  97, .65)),
    (_LAND,    ( 7,  6,  -5,  47,  66, .48)),
    (.68,      (26, 39, -32,  31,  54, .52)),
    (.80,      ( 0,  0,   0,   0,   0, 0.)),
)


class Jump:
    def __init__(self, pet, partner=None):
        control = pet.control
        self.elapsed = 0.
        self.height = min(.55*pet.rig.standing_height, 115.*pet.size_percent/100)
        top = pet.y()+pet._painted_bounds.top()
        if partner is not None:
            top = min(top, partner.y()+partner._painted_bounds.top())
        self.clearance = (control.floor-top)/control.scale
        self.center = pet.ground_offset()/control.scale+pet.rig.flip_center().y()

    def advance(self, dt):
        self.elapsed += dt
        return self.elapsed < _POSES[-1][0]

    @property
    def progress(self):
        t = max(0., min(1., (self.elapsed-_TAKEOFF)/(_LAND-_TAKEOFF)))
        return 4.*t*(1.-t)

    def land(self):
        """Keep the original landing pose when a raised surface intercepts the arc."""
        self.elapsed = max(self.elapsed, _LAND)

    def lift(self, scale, available):
        room = max(0., available-self.clearance*scale-12.)
        return self.progress*min(self.height*scale, room)

    def pose(self, rig, *, paired=False):
        # Let the mount keep its rider. The contact solver owns linked hands.
        if rig.mount_visible or rig.name == "蕾缪安" or getattr(rig, "wheelchair", False):
            return None
        pose = recovery_pose(_POSES, self.elapsed, _POSES[0][1])
        if paired or rig.carrying:
            return (*pose[:5], 0.)
        return pose

    def offset(self, pet):
        # Follow the body centre through the arc instead of pushing the torso
        # down as knees tuck. Return to the exact sole anchor on landing.
        ground = pet.ground_offset()
        airborne = (self.center-pet.rig.flip_center().y())*pet.control.scale
        return ground+(airborne-ground)*min(1., 2.*self.progress)
