"""Logos's workshop stool race. Each seated pet keeps its normal movement owner."""
import math

from deskpet.animation.stool import stool_image


def can_lead(pet):
    return pet.rig.name == "逻各斯" and pet.desktop is not None and pet is pet.desktop.home


class Ride:
    def __init__(self, facing):
        self.layout = None
        self.direction = float(facing)
        self.vx = self.vz = self.speed = self.phase = self.swing = 0.
        self.held_direction = self.reversed_key = 0

    def turn(self, facing, dt, moving):
        # Rotate around the seat while the casters continue moving. Reversing
        # halfway through the turn retraces the same arc without a frame jump.
        delta = dt * 2. / .32
        self.direction += min(delta, max(-delta, facing-self.direction))
        if moving:
            self.phase += dt*7.
        target = .38*math.sin(self.phase) if moving else 0.
        self.swing += (target-self.swing)*(-math.expm1(-dt*12.))

    def project(self, transform):
        seat = self.layout.ground
        # The front and side projections share the wheel contact point.
        side = math.sin(.5*math.pi*self.direction)
        yaw = math.cos(.5*math.pi*self.direction)
        transform.translate(0., seat.y())
        transform.shear(.105*yaw, 0.)
        transform.scale(math.copysign(math.hypot(side, .66*yaw), side), 1.)
        transform.translate(-seat.x(), -seat.y())

    def face_target(self, facing):
        # Hand contact and gesture targets use this exact direction for IK.
        self.direction = facing
        self.vx = self.vz = self.swing = 0.
        self.held_direction = self.reversed_key = 0

    def steer(self, dx, dz, dt):
        self.held_direction = dx
        # R reverses a continuing push. A fresh direction key takes over.
        if dx != self.reversed_key:
            self.reversed_key = 0
        elif self.reversed_key:
            dx = -dx
        length = max(1., math.hypot(dx, dz))
        # Retain a short coast after release. Pass the displacement to the
        # same floor plan as walking so furniture still stops the rider.
        blend = -math.expm1(-dt*(11. if dx or dz else 7.5))
        self.vx += (dx/length-self.vx)*blend
        self.vz += (dz/length-self.vz)*blend
        if not dx and abs(self.vx) < .01:
            self.vx = 0.
        if not dz and abs(self.vz) < .01:
            self.vz = 0.
        return self.vx, self.vz

    def stride(self, pet, dt):
        # Independent stride lengths keep the racers from moving in lockstep.
        target = 1.25*pet.rig.standing_height + .65*pet.rig.walk_speed
        self.speed += (target-self.speed)*(-math.expm1(-dt*5.))
        return self.speed*dt


def join(pet):
    """New arrivals and busy visitors can join once they're free."""
    if (pet.rig.stool or pet.portal or pet.descent or pet.exit_direction is not None
            or pet.rig.carrying or pet.file_drag_over or pet.control.jump or pet.control.editor
            or pet.control.pending or pet.desktop.policy_controls(pet)
            or (pet.control.furniture and pet.control.furniture.pose)):
        return
    if pet.mode in ("rest", "rise"):
        pet.finish_rise()
        pet.rig.walk(True)
        pet.unsetCursor()
    if pet.mode not in ("walk", "hover", "dance"):
        return
    pet.desktop.drop_duet(pet)
    if pet.mode == "dance":
        pet.mode = "walk"
        pet.dance_blend = 0.
        pet.rig.walk(True)
    pet.angle = pet.spin = 0.
    pet.rig.set_stool(Ride(pet.facing))
    _align(pet)


def _align(pet):
    if pet.mode in ("walk", "hover") and not pet.portal:
        if pet.control.active:
            pet.root.setY(pet.control.floor+pet.ground_offset())
        else:
            pet.align_to_surface(pet.display.availableGeometry(), pet.ground_offset())
        pet.redraw(refresh_hover_area=True)


def stop(desktop):
    desktop.stool_race = False
    for pet in (desktop.home, *desktop.visitor_pets):
        if pet.rig.stool:
            pet.rig.set_stool(None)
            _align(pet)


def toggle(leader):
    if not can_lead(leader):
        return ""
    desk = leader.desktop
    if desk.stool_race:
        stop(desk)
        return "圆凳滑行已结束"
    if (leader.mode not in ("walk", "hover", "dance", "rest", "rise")
            or leader.rig.carrying or leader.control.jump or leader.control.pending
            or leader.portal or leader.descent or desk.policy_controls(leader)
            or (leader.control.furniture and leader.control.furniture.pose)):
        return "请先结束当前动作"
    try:
        stool_image()
    except RuntimeError as error:
        return str(error)
    desk.stool_race = True
    for pet in (leader, *desk.visitor_pets):
        join(pet)
    return "全员圆凳滑行 · R 转身"


def reverse(leader):
    if not can_lead(leader) or not leader.desktop.stool_race:
        return
    for pet in (leader, *leader.desktop.visitor_pets):
        ride = pet.rig.stool
        if ride and pet.mode in ("walk", "hover") and not pet.portal and pet.exit_direction is None:
            pet.facing *= -1
            ride.vx *= -1
            ride.reversed_key = 0 if ride.reversed_key else ride.held_direction
            pet.wall_attempt = 0
