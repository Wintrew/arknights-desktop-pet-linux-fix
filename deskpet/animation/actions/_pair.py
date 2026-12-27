"""Shared actor preparation, standing poses and movement for pair actions."""
from abc import abstractmethod
from functools import partial
import math

from PySide6.QtCore import QPointF

from deskpet.animation.actions._base import PolicyAction, ease
from deskpet.animation.contacts import free_hands, world_anchor
from deskpet.animation.recovery import GroundRise


def step_grounded(pet, x, dt, moving, floor, *, redraw=True, walk_broom=False, scale=1., travel=None,
                  jump=None):
    """移动角色并按脚底支撑调整根节点高度。

    pet 为移动的角色，x 和 floor 为桌面逻辑像素。
    moving 为真时按位移采样步态，待机时按 dt 秒采样。
    redraw 控制本次修改是否立即绘制到骨骼帧。
    """
    if travel is None:
        travel = abs(x-pet.root.x())
    if jump:
        moving = False
    pet.root.setX(x)
    if pet.rig.stool:
        pet.rig.stool.face_target(pet.facing)
    pet.rig.walk(moving)
    pet.rig.step(travel/max(1., pet.rig.walk_speed*scale) if moving else dt, 0, 0., 0.,
                 face=pet.face_override or 0, redraw=redraw, walk_broom=walk_broom,
                 flip=jump.pose(pet.rig, paired=True) if jump else None)
    pet.root.setY(floor+pet.rig.support()[2]*scale)


class PairAction(PolicyAction):
    """记录双人动作的参与者与屏幕约束，提供准备和释放流程。"""

    front_index = 0
    overlay = None
    contact_active = False

    @classmethod
    def prepare(cls, desktop, node, actor, target):
        """准备双人接触动作并返回启动回调，无法编排时返回 None。"""
        pair = desktop._prepare_pair_contact(actor, cls.action, target)
        return partial(desktop._begin_pair_contact, pair) if pair is not None else None

    def __init__(self, actor, passenger):
        """记录发起者 actor、参与者 passenger 和两人所在屏幕的几何信息。"""
        self.actor, self.passenger = actor, passenger
        self.pets = (actor,) if passenger is None else (actor, passenger)
        self.screen = actor.display
        self.area = self.screen.availableGeometry()
        self.sizes = tuple(pet.size_percent for pet in self.pets)
        self.toward = actor.facing if passenger is None else (1 if passenger.root.x() >= actor.root.x() else -1)
        self.floor = self.area.bottom()-6
        control = getattr(actor, "control", None)
        self.manual = control if control and control.steers(self.action) else None

    def still_available(self):
        """检查两名角色是否仍处于同屏、可见且可继续合作的状态。"""
        return (all(pet.mode == "pair" and pet.display == self.screen and pet.isVisible()
                    and not pet.rig.carrying and not pet.menu_open and not pet.file_drag_over
                    for pet in self.pets)
                and self.screen.availableGeometry() == self.area
                and tuple(pet.size_percent for pet in self.pets) == self.sizes)

    def _release_pet(self, pet, interruptor, interrupted):
        """让一名角色恢复走路，为触发中断的角色保留交互姿态。"""
        pet.mode = "walk"
        pet.rig.walk(True)
        if pet is not interruptor:
            pet.angle = 0.
            pet.skip_hover = True
            pet.redraw()

    def release(self, interruptor=None, *, interrupted=False):
        """释放仍处于双人动作模式的参与者。

        interruptor 是由鼠标接手且需保留姿态的角色，可省略。
        interrupted 为真时使用中断流程恢复其余参与者。
        """
        self.contact_active = False
        if self.manual:
            # Only the home pet remains on the perspective floor after release.
            guest = self.passenger
            elevated = guest.control.depth > 0. or self.manual.lift > 0.
            guest.control.depth = 0.
            if self.manual.room_pair:
                self.manual.room_pair = guest.control.room_pair = False
                guest.control.room = None
            if elevated and guest is not interruptor and guest.mode == "pair":
                guest.leave_window()
        for pet in self.pets:
            if pet.mode == "pair":
                self._release_pet(pet, interruptor, interrupted)
        if self.manual and self.manual.active and self.actor is not interruptor and self.actor.mode == "walk":
            self.actor.mode = "hover"
            self.actor.rig.walk(False)


class FaceToFaceAction(PairAction):
    """两名干员按各自步速会合；子类只实现接触时的动作。"""

    def __init__(self, actor, passenger):
        super().__init__(actor, passenger)
        self.heights = tuple(pet.rig.standing_height for pet in self.pets)
        self.directions = (self.toward, -self.toward)
        self.start = tuple(pet.root.x() for pet in self.pets)

    def plan_meeting(self, gap):
        """用根节点间距规划一个在当前屏幕内的面对面站位。"""
        left, right = self.heights if self.toward > 0 else self.heights[::-1]
        lo = self.area.left()+.42*left+gap/2
        hi = self.area.right()-.42*right-gap/2
        self.can_start = lo <= hi
        speeds = tuple(max(1., pet.rig.walk_speed) for pet in self.pets)
        distance = self.start[1]-self.start[0]-self.toward*gap
        center = self.start[0]+self.toward*gap/2+distance*speeds[0]/sum(speeds)
        center = max(lo, min(hi, center))
        self.stage = (center-self.toward*gap/2, center+self.toward*gap/2)
        travel_times = (abs(end-start)/speed for start, end, speed in zip(self.start, self.stage, speeds))
        self.approach_time = max(.27, *travel_times)
        self.elapsed = 0.

    def approach(self, dt):
        """让两名角色朝共同的互动站位靠近，抵达后开始手势。"""
        progress = ease(self.elapsed/self.approach_time)
        for pet, start, end, direction in zip(self.pets, self.start, self.stage, self.directions):
            x = start+(end-start)*progress
            moving = abs(end-start) > 1.
            pet.facing = (1 if end > start else -1) if moving else direction
            pet.angle = 0.
            step_grounded(pet, x, dt, moving, self.floor, redraw=False)

    @abstractmethod
    def gesture(self, dt, elapsed):
        """在相对站位或其附近完成动作，并在最后一帧松开接触。"""

    def advance(self, dt):
        """推进双人动作的靠近与接触阶段，完成后释放参与者。"""
        self.elapsed += dt
        elapsed = self.elapsed-self.approach_time
        if elapsed < 0.:
            self.approach(dt)
        else:
            self.gesture(min(dt, elapsed), elapsed)
        if (self.action == "high_five" and elapsed < self.end_time
                and all(getattr(pet, "timer", None) is not None for pet in self.pets)):
            # The front hand uses both sprites. One timer can be recovering
            # on the GUI thread while the other still has a queued draw.
            remaining = len(self.pets)

            def drawn():
                nonlocal remaining
                remaining -= 1
                if not remaining:
                    for member in self.pets:
                        member.timer.compose(member.redraw)

            for pet in self.pets:
                pet.timer.render(pet.rig.draw, drawn)
            return True
        for pet in self.pets:
            pet.rig.draw()
        for pet in self.pets:
            pet.redraw()
        return elapsed < self.end_time


class TransportAction(PairAction):
    """推进靠近、搬运与放下的时间轴，由子类负责乘员姿态和接触。"""

    lift_time = .68
    lower_time = .70
    rise_keys = None

    def __init__(self, actor, passenger):
        """根据角色高度与屏幕边界计算搬运动作的起步点、行程和时长。"""
        if self.rise_keys is None:
            raise TypeError("搬运动作需要提供起身关键姿势 rise_keys")
        super().__init__(actor, passenger)
        self.angle = self.toward*self.passenger_tilt
        self.height = actor.rig.standing_height
        self.staging_x = passenger.root.x()-self.toward*.32*self.height
        margin = .48*self.height
        passenger_room = max(margin, .36*self.height + .78*passenger.rig.standing_height)
        if self.manual and margin+passenger_room < self.area.width():
            # Reserve space for a turn on either side of the actor. Swapping
            # asymmetric limits at an edge would teleport the pair in one frame.
            margin = passenger_room = min(passenger_room, self.area.width()*.42)
        self.margins = (margin, passenger_room) if self.toward > 0 else (passenger_room, margin)
        lo = self.area.left()+self.margins[0]
        hi = self.area.right()-self.margins[1]
        self.staging_x = max(lo, min(hi, self.staging_x))
        edge = lo if self.toward > 0 else hi
        self.distance = min(abs(edge-self.staging_x), .64*self.height) if hi > lo else 0.
        self.travel_time = max(.62, self.distance/max(1., actor.rig.walk_speed*.75))
        self.grip_hands = free_hands(actor.rig)
        self.can_start = bool(self.grip_hands) and (hi >= lo if self.manual else self.distance >= .20*self.height)
        self.elapsed = None
        self.hand = 0
        self.passenger_start = QPointF(passenger.root)
        self.hold = self.manual is not None
        self.moving = False
        self.release_before_contact = False
        self.release_at = None
        self.rise = None

    @property
    def phase(self):
        """返回当前搬运阶段，供菜单和状态检查读取。"""
        if self.rise is not None:
            return "rise"
        if self.release_before_contact or self.release_at is not None:
            return "release"
        if self.elapsed is None:
            return "approach"
        if self.elapsed < self.lift_time:
            return "lift"
        if self.manual:
            return "travel" if self.moving else "hold"
        if self.elapsed < self.lift_time+self.travel_time:
            return "travel"
        return "hold" if self.hold else "travel"

    def ground_passenger(self, angle):
        """根据倾斜姿态的最低可见部位计算乘员贴地时的根节点高度。"""
        pet = self.passenger
        # The lowest part becomes hair, torso or a boot as the body tilts.
        sole = -pet.rig.support(angle*pet.facing)[2]*self.scale
        lower = pet.basis().map(pet.silhouette()).boundingRect().bottom() if abs(angle) > .04 else sole
        return self.floor - max(sole, lower)

    @property
    def scale(self):
        return self.manual.scale if self.manual else 1.

    @property
    def can_jump(self):
        return self.phase in ("travel", "hold")

    def approach(self, dt):
        """让发起者走到预备站位，抵达后确定乘员的姿态和主力手。"""
        actor = self.actor
        dx = self.staging_x-actor.root.x()
        stride = actor.rig.walk_speed*dt
        if abs(dx) > .01:
            actor.facing = 1 if dx > 0 else -1
        step_grounded(actor, actor.root.x()+math.copysign(min(abs(dx), stride), dx), dt, abs(dx) > stride, self.floor)
        actor.redraw()
        passenger = self.passenger
        passenger.rig.step(dt, 0, 0., 0., face=passenger.face_override or 0)
        passenger.root.setY(self.floor+passenger.rig.support()[2])
        passenger.redraw()
        if abs(dx) <= stride:
            self.elapsed = 0.
            actor.facing = -self.toward
            self.prepare_passenger()
            self.hand = max(self.grip_hands,
                            key=lambda side: self.toward*world_anchor(actor, "hand", side).x())
            self.passenger_start = QPointF(passenger.root)
        return True

    def prepare_passenger(self):
        """在靠近结束时选择乘员的姿态和接触锚点。"""

    @abstractmethod
    def pose_passenger(self, dt, weight):
        """按 dt 秒采样乘员骨骼，并用接触权重 weight 混合姿态。"""

    @abstractmethod
    def apply_contact(self, dt, weight, base):
        """在 dt 秒的更新中，按接触权重 weight 求解双方的接触。

        base 为乘员的桌面参考点，在起始位置和释放位置之间过渡。
        """

    def after_draw(self, weight):
        """在双方重绘后按当前接触权重 weight 更新覆盖层。"""

    def draw_transport(self):
        self.actor.redraw()
        self.passenger.redraw()

    def request_release(self):
        """从当前站位开始松开接触；靠近阶段收到请求时直接结束。"""
        if self.elapsed is None:
            self.release_before_contact = True
        elif self.release_at is None and self.rise is None:
            self.release_at = self.elapsed
            self.release_actor_x = self.actor.root.x()
            self.release_passenger = QPointF(self.passenger.root)
            self.release_angle = self.passenger.angle
            self.release_weight = ease(self.elapsed/self.lift_time)

    def advance_rise(self, dt):
        """让发起者停稳，同时用通用起身器恢复另一名角色。"""
        actor, passenger = self.actor, self.passenger
        step_grounded(actor, actor.root.x(), dt, False, self.floor, redraw=False)
        moving = self.rise.advance(dt)
        actor.rig.draw()
        self.draw_transport()
        self.after_draw(0.)
        return moving

    def advance(self, dt):
        """按靠近、搬运、保持、松手和起身的顺序同步更新双方。"""
        if self.elapsed is None:
            if self.release_before_contact:
                return False
            return self.approach(dt)
        self.elapsed += dt
        if self.rise is not None:
            return self.advance_rise(dt)
        travel_end = self.lift_time+self.travel_time
        if self.release_at is None and not self.hold and self.elapsed >= travel_end:
            self.request_release()
        actor, passenger = self.actor, self.passenger
        travel_px = None
        if self.release_at is None:
            lift = ease(self.elapsed/self.lift_time)
            if self.manual:
                dx, dz = self.manual.move_pair(self, dt, *self.margins) if lift >= 1. else (0., 0.)
                if dx*self.toward > 0.:
                    # Mirror the formation about the actor's feet. Keep the
                    # same anatomical hand, ankle and shoulder in contact.
                    self.toward *= -1
                    self.angle *= -1
                    actor.facing = -self.toward
                    passenger.facing *= -1
                travel_px = math.hypot(dx, dz)
                self.moving = moving = travel_px > .001
                x = actor.root.x()
            else:
                travel = ease((self.elapsed-self.lift_time)/self.travel_time)
                x = self.staging_x-self.toward*self.distance*travel
                moving = 0. < travel < 1.
            weight = lift
            base = self.passenger_start
            passenger.angle = self.angle*lift
        else:
            lower = ease((self.elapsed-self.release_at)/self.lower_time)
            x = self.release_actor_x
            weight = self.release_weight*(1.-lower)
            end = QPointF(x+self.toward*self.release_spacing*self.height, self.floor)
            base = self.release_passenger*(1.-lower)+end*lower
            moving = False
            passenger.angle = self.release_angle
        step_grounded(actor, x, dt, moving, self.floor, redraw=False, scale=self.scale, travel=travel_px,
                      jump=self.manual.jump if self.manual else None)
        passenger.rig.walk(False)
        self.pose_passenger(dt, weight)
        self.apply_contact(dt, weight, base)
        self.contact_active = weight > .60
        if self.release_at is not None and self.elapsed-self.release_at >= self.lower_time:
            self.rise = GroundRise.from_pet(passenger, self.floor, self.rise_keys)
            self.rise.advance(0.)
        actor.rig.draw()
        self.draw_transport()
        self.after_draw(weight)
        return True

    def _release_pet(self, pet, interruptor, interrupted):
        """结束搬运对单名角色的控制，并按结束或中断的情况恢复其姿态。"""
        if interrupted and pet is self.passenger and pet is not interruptor and abs(pet.angle) > .04:
            pet.leave_window()
        else:
            super()._release_pet(pet, interruptor, interrupted)
