"""Furniture contact in the same room coordinates used by the layout editor."""
import math

from PySide6.QtCore import QPointF

from deskpet.animation.rig import DESKTOP_BASE_SCALE
from . import obstacles, scene, store, surfaces
from .navigation import FloorPlan
from .seating import Sitting


# Heights and walking distances are in room cells, independent of the chosen
# desktop sprite size, monitor DPI, camera zoom and projected floor depth.
STANDING_HEIGHT = 4.3
JUMP_HEIGHT = 2.65
WALK_SPEED = 5.2


class FurnitureControl:
    def __init__(self, control):
        self.control = control
        self.pet = control.parent()
        self.rig = self.pet.rig
        self.pose = None
        self.rows = store.catalog()[control.room.layout["theme"]]["depth"]
        self.refresh()
        self.fit()

    @property
    def view(self):
        return self.control.room.view_index

    @property
    def camera(self):
        return self.control.room.camera

    def fit(self):
        # Resize only the live rig, never the user's size preference. The full
        # standing rig is also used by the original bench, flip and pair solvers.
        height = STANDING_HEIGHT * self.camera.rest_width * scene.NEAR / self.camera.columns
        self.rig.set_scale(height/(self.rig.standing_reach*DESKTOP_BASE_SCALE))
        self.rig.draw()

    def refresh(self):
        layout = self.control.room.layout
        self.surfaces = surfaces.build(layout)
        self.plan = FloorPlan(obstacles.build(layout, self.surfaces), self.camera.columns, self.rows)
        self.route = None
        self.margin = 0.
        self.support = None
        self.elevation = self.velocity = self.last_lift = 0.

    def close(self):
        self.wake()
        if self.pet.rig is self.rig:
            self.rig.set_scale(self.pet.size_percent/100)
            self.rig.draw()

    @property
    def fraction(self):
        return self.control.depth/self.control.span

    @property
    def unit(self):
        return (self.camera.width * scene.NEAR / self.camera.columns
                * (1-(1-self.camera.far_scale)*self.fraction))

    @property
    def position(self):
        t = self.fraction
        z = self.rows*(1-t)/(1-(1-self.camera.far_scale)*t)
        return (self.camera.u if self.camera.u is not None else .5)*self.camera.columns, z

    @property
    def visible_depth(self):
        # Legs and reclining bodies extend over the front edge of the cushion.
        if not self.pose:
            return self.fraction
        if isinstance(self.pose, Sitting):
            z = min(self.support.z1+.55, self.rows)
        else:
            z = min(self.support.z1+.12, self.position[1]+1.25, self.rows)
        ratio = z/self.rows
        return (1-ratio)/(1-(1-self.camera.far_scale)*ratio)

    def set_z(self, z):
        # Camera projection round-trips can miss the foreground by a fraction
        # of a pixel. The original partner/bench actions wait for exactly zero.
        if z >= self.rows-1e-6:
            self.control.depth = 0.
        elif z <= 1e-6:
            self.control.depth = self.control.span
        else:
            ratio = z/self.rows
            self.control.depth = self.control.span*(1-ratio)/(1-(1-self.camera.far_scale)*ratio)

    def change_view(self, index):
        room = self.control.room
        _, far, span = scene.VIEWS[index]
        z = self.position[1] if self.camera.u is not None else self.rows
        room.frame = scene.render(room.layout, room.frame.image.width(), far_scale=far, span=span,
                                  frame=False)
        self.camera.set_projection(far, span)
        self.set_z(z)
        room.view_index = index

    def cycle(self):
        try:
            self.change_view((self.view+1) % len(scene.VIEWS))
        except store.RoomError as error:
            self.control.hint.set_status(str(error))
            return
        name, far, span = scene.VIEWS[self.view]
        self.pet.settings.setValue("room/view", name)
        self.control.guide.update()
        self.control.hint.set_status(f"远端 {far:.0%}  ·  消失点高度 {span/(1-far):.0%} 房宽")

    def _return_step(self, x, z, distance):
        """Route automatic approaches around obstacles without steering manual input."""
        if self.route is None:
            self.route = self.plan.front_route(x, z, self.margin)
        if self.route is None:
            self.control.pending = None
            self.control.hint.set_status("前方没有通道，请先绕行或跳过家具")
            return 0., 0.
        while self.route:
            u, v = self.route[-1]
            length = math.hypot(u-x, v-z)
            if length > 1e-5:
                k = min(1., distance/length)
                return k*(u-x), k*(v-z)
            self.route.pop()
        return 0., 0.

    def step(self, dt, dx, dz, speed, companion=0.):
        """Integrate in world space, so changing the view keeps jump range constant."""
        c = self.control
        if self.camera.u is None:
            self.camera.follow(self.pet.root.x(), 0., self.fraction, 0.)
        x, z = self.position
        travel = WALK_SPEED*dt*speed
        if c.pending and self.plan.walls:
            tx, tz = self._return_step(x, z, travel)
        else:
            self.route = None
            travel /= max(1., math.hypot(dx, dz))
            tx, tz = dx*travel, -dz*travel
        # Linked partners can jump together but must both have room to land.
        feet = 0. if c.room_pair else self.elevation+max(self.last_lift, c.lift/self.unit)
        nx, nz = self.plan.move(x, z, tx, tz, feet, companion)
        before = self.control.depth
        if abs(nz-z) > 1e-7:
            self.set_z(nz)
        if c.pending and dt and (tx or tz) and abs(nx-x)+abs(nz-z) < 1e-6:
            self.route = None
        moved = (nx-x)*self.unit if abs(nx-x) > 1e-7 else 0.
        return moved, self.control.depth-before

    def settle(self, screen_x, margin):
        """Keep feet clear after a layout change, a step off a seat or a short jump."""
        self.margin = margin/self.unit
        x, z = self.position
        height = self.elevation+self.control.lift/self.unit
        nx, nz = self.plan.outside(x, z, height, self.margin)
        if (nx, nz) == (x, z):
            return screen_x
        self.route = None
        self.camera.u = nx/self.camera.columns
        self.set_z(nz)
        return self.camera.follow(screen_x, 0., self.fraction, margin)

    def _below(self, ceiling):
        x, z = self.position
        candidates = (s for s in self.surfaces if s.can_land and s.height <= ceiling+.005
                      and s.x0 <= x <= s.x1 and s.z0 <= z <= s.z1)
        return max(candidates, key=lambda s: s.height, default=None)

    def land(self, dt):
        """Only catch a platform when crossing its top on the descending part."""
        jump = self.control.jump
        lift = self.control.lift/self.unit if jump else 0.
        previous = self.last_lift
        self.last_lift = lift
        if lift > 0 or previous > 0:
            if lift >= previous:
                return
            top = self._below(self.elevation+previous)
            if top and top.height >= self.elevation+lift-.005:
                self.support = top
                self.elevation = top.height
                self.velocity = self.last_lift = 0.
                if jump:
                    jump.land()
                return
            if lift > 0:
                return
        if self.elevation <= 0:
            return
        # Step off a seat or table onto a lower object, or all the way down.
        surface = self._below(self.elevation)
        floor = surface.height if surface else 0.
        self.velocity += 36.*dt
        self.elevation = max(floor, self.elevation-self.velocity*dt)
        if self.elevation <= floor:
            self.velocity = 0.
            self.support = surface
        else:
            self.support = None

    def nearest(self):
        if self.camera.u is None:
            return None
        x, z = self.position
        best, limit = None, 1.8
        for surface in self.surfaces:
            if surface.kind not in ("bed", "sofa", "chair"):
                continue
            if surface is self.support:
                return surface
            dx = max(0., surface.x0-x, x-surface.x1)
            dz = max(0., surface.z0-z, z-surface.z1)
            distance = math.hypot(dx, dz)
            if distance < limit:
                best, limit = surface, distance
        return best

    def _available(self):
        if self.rig.stool:
            return None
        if self.pose:
            return self.support
        if (not self.rig.carrying and not self.control.jump and not self.velocity
                and not self.control.pending and self.pet.mode in ("walk", "hover")):
            return self.nearest()

    def update_hint(self):
        surface = self._available()
        action = seat = ""
        if surface:
            sitting = isinstance(self.pose, Sitting)
            if surface.kind == "chair":
                seat = action = "起身" if sitting else "坐上椅子"
            elif surface.kind == "sofa":
                seat = "起身" if sitting else "坐上沙发"
                action = "躺上沙发" if sitting or not self.pose else "起身"
            else:
                action = "起身" if self.pose else "躺上床"
        self.control.hint.set_room(scene.VIEWS[self.view][0], action, seat)

    def wake(self):
        if self.pose:
            if isinstance(self.pose, Sitting):
                # Step onto the floor in front of the seat, not onto its backrest.
                self.set_z(self.support.z1+.4)
                self.elevation = 0.
                self.support = None
            self.pose.stop()
            self.pose = None
            self.pet.facing = self.old_facing
            x = self.camera.follow(self.pet.root.x(), 0., self.fraction, 0.)
            x = self.settle(x, self.margin*self.unit)
            self.pet.root = QPointF(x, self.control.floor+self.pet.ground_offset())
            self.control._show_guide()
            self.pet.redraw()

    def try_sit(self):
        """Let 5 retain its desktop bench and cancellation behavior elsewhere."""
        surface = self._available()
        if not surface or surface.kind not in ("chair", "sofa"):
            return False
        self.toggle(sit=True)
        return True

    def toggle(self, *, sit=False):
        c = self.control
        if self.rig.stool:
            c.hint.set_status("请先按 G 结束滑行")
            return
        if c.jump or self.velocity or c.pending or self.pet.mode not in ("walk", "hover"):
            c.hint.set_status("请等当前动作结束")
            return
        if self.rig.carrying:
            c.hint.set_status("请先放下手中的文件")
            return
        surface = self.support if self.pose else self.nearest()
        if not surface:
            c.hint.set_status("请靠近床、沙发或椅子")
            return
        sit = sit or surface.kind == "chair"
        if self.pose and sit == isinstance(self.pose, Sitting):
            self.wake()
            self.update_hint()
            return
        switching = self.pose is not None
        if switching:
            self.pose.stop()
        else:
            self.old_facing = self.pet.facing
        direction = c.room.layout["items"][surface.index]["dir"]
        if sit:
            self.pose = Sitting(self.pet, direction, surface.height-self.elevation, from_recline=switching)
        else:
            from . import recline
            self.pet.facing = -1 if direction in (2, 3) else 1
            self.pose = recline.start(self.pet)
        if not self.pose:
            self.pet.facing = self.old_facing
            c.hint.set_status("当前干员无法躺下")
            return
        self.support = surface
        self.elevation = surface.height
        self.camera.u = (surface.x0+surface.x1)*.5/self.camera.columns
        self.set_z((surface.z0+surface.z1)*.5)
        c.keys.clear()
        c.taps.clear()
        c.hint.set_status("")
        self.update_hint()
        self.rest(0.)

    def rest(self, dt):
        c = self.control
        fraction = self.fraction
        self.camera.advance(dt, False)
        c.depth = fraction*c.span
        x = self.camera.follow(self.pet.root.x(), 0., fraction, 0.)
        self.pose.step(dt)
        y = c.floor if isinstance(self.pose, Sitting) else c.floor-.17*self.unit
        self.pet.root = QPointF(x, y) + self.pose.offset(self.pet)
        c._show_guide()
        self.pet.redraw()
