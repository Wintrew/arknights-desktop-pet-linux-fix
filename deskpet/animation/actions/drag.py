"""Drag a partner along the floor by one ankle."""
from functools import partial
import math

from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QTransform
from PySide6.QtWidgets import QApplication

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import TransportAction
from deskpet.animation.actions._route import PairRoute
from deskpet.animation.contacts import reach_hand, world_anchor
from deskpet.animation.recovery import DRAG_RISE
from deskpet.animation.rig import CHEST, LEG


class Drag(TransportAction):
    """将发起者手掌约束到搭档的脚踝，维持搭档贴地拖行的姿势。"""

    action = "drag"
    passenger_tilt = math.radians(88.)
    release_spacing = .28
    drag_crouch_limit = .09
    drag_floor_give = .12
    rise_keys = DRAG_RISE

    @classmethod
    def prepare(cls, desktop, node, actor, target):
        """按策略的 hold 参数准备普通拖行或等待用户松手的拖行。"""
        pair = desktop._prepare_pair_contact(actor, cls.action, target)
        if pair is None:
            return None
        pair.hold = pair.manual is not None or node["hold"]
        return partial(desktop._begin_pair_contact, pair)

    def __init__(self, actor, passenger):
        """初始化拖拽动作的倾角与支撑状态。"""
        super().__init__(actor, passenger)
        self.leg = 0
        self.drag_lean = abs(self.angle)
        if self.manual:
            # Steering stays on the screen with the controls and depth guide.
            self.route = None
            return
        front = .48*self.height
        rear = max(front, .36*self.height+.78*passenger.rig.standing_height)
        options = []
        for toward in (self.toward, -self.toward):
            left, right = (front, rear) if toward > 0 else (rear, front)
            stage = max(self.area.left()+left, min(self.area.right()-right,
                        passenger.root.x()-toward*.32*self.height))
            options.append((PairRoute(self.screen, -toward, stage, front, rear), toward, stage))
        self.route, self.toward, self.staging_x = max(options, key=lambda option: option[0].distance)
        self.angle = self.toward*self.passenger_tilt
        self.distance = self.route.distance
        self.travel_time = max(.62, self.distance/max(105., actor.rig.walk_speed*1.15))
        self.can_start = bool(self.grip_hands) and self.distance >= .20*self.height

    def still_available(self):
        return super().still_available() and (self.route is None or self.route.valid(QApplication.screens()))

    def draw_transport(self):
        if self.route is None:
            return super().draw_transport()
        for pet in self.pets:
            self.route.draw(pet)

    def release(self, interruptor=None, *, interrupted=False):
        if self.route is not None:
            for pet in self.pets:
                self.route.restore(pet, QApplication.screens())
        super().release(interruptor, interrupted=interrupted)

    def prepare_passenger(self):
        """在拖拽开始前选定要抓住的乘员脚踝。"""
        passenger = self.passenger
        passenger.facing = -self.toward
        # With the face up, the rear leg starts closer to the floor.
        self.leg = min((0, 1), key=lambda side: passenger.rig.grip_point(LEG, side).x())

    def passenger_anchor(self):
        """返回被拖拽脚踝的桌面坐标。"""
        return world_anchor(self.passenger, "leg", self.leg)

    def hand_driver(self):
        """返回发起者拖拽用手的桌面坐标。"""
        return world_anchor(self.actor, "hand", self.hand)

    def pose_passenger(self, dt, weight):
        """在接触求解前摆出被拖拽角色的身体和腿部姿态。"""
        passenger = self.passenger
        passenger.rig.step(dt, self.leg, 0., passenger.angle*passenger.facing,
                           face=passenger.face_override if passenger.face_override is not None else 2,
                           grip=LEG, redraw=False)
        # Keep the held leg extended and lift just that ankle. The free
        # knee folds toward the chest with a little slack in the boot.
        sway = 4.*math.sin(8.*self.elapsed)
        passenger.rig.rotate_leg(self.leg, -22., -29., -10., weight, redraw=False)
        passenger.rig.rotate_leg(1-self.leg, -60.+sway, 33.+sway, 13., weight, redraw=False)
        passenger.rig.rotate_joint("head", 5.+2.*math.sin(5.*self.elapsed), weight, redraw=False)
        passenger.rig.rotate_joint("tail", passenger.rig.profile.drag_tail_turn, weight, redraw=False)
        passenger.rig.draw()

    def drag_trunk(self, region):
        """截取乘员躯干的轮廓，作为判断贴地位置的参考。"""
        passenger = self.passenger
        collar, hip = passenger.rig.grip_point(CHEST, 0), passenger.rig.hip()
        half_width = .14*passenger.rig.standing_height
        left = math.floor(min(collar.x(), hip.x())-half_width)
        right = math.ceil(max(collar.x(), hip.x())+half_width)
        top = math.floor(collar.y())
        return region.intersected(QRect(left, top, right-left, math.ceil(hip.y())-top+1))

    def drag_support(self, basis, region, trunk, give):
        """根据身体变换、轮廓和腿部让位量估算拖行支撑高度。"""
        silhouette = basis.map(region).boundingRect().bottom()
        if trunk.isEmpty():
            return silhouette
        # Cloth and loose limbs may dip, but never lower the torso through the floor.
        torso = basis.map(trunk).boundingRect().bottom()
        return max(torso, silhouette-give)

    def settle_drag_body(self, dt, weight, region, trunk, give):
        """搜索能支撑躯干且让脸朝上的拖行倾角。"""
        passenger = self.passenger
        blend = ease((weight-.63)/.37)
        if blend <= 0. or trunk.isEmpty():
            return

        def torso_clearance(angle):
            """计算候选倾角下躯干与拖行支撑位置的差值。"""
            scale = self.scale
            basis = QTransform().rotateRadians(self.toward*angle).scale(passenger.facing*scale, scale)
            silhouette = basis.map(region).boundingRect().bottom()
            trunk_bottom = basis.map(trunk).boundingRect().bottom()
            return max(0., silhouette-trunk_bottom-give)+.14*abs(math.degrees(angle)-88.)

        preferred = min(map(math.radians, (78., 83., 88., 93., 98.)), key=torso_clearance)
        self.drag_lean += (preferred-self.drag_lean)*(1.-math.exp(-9.*dt))
        passenger.angle += (self.toward*self.drag_lean-passenger.angle)*blend

    def adjust_drag_ankle(self, basis, offset, raise_by, weight):
        """优先让被抓住的腿从髋部让位，再调整发起者的屈膝。"""
        if abs(raise_by) <= .5 or weight <= .35:
            return False
        passenger = self.passenger
        radial = offset-basis.map(passenger.rig.leg_pivot(self.leg))
        along = -self.toward*radial.x()
        length = math.hypot(along, radial.y())
        if along <= .25*length:
            return False
        old_angle = math.atan2(radial.y(), along)
        desired = math.asin(max(-1., min(1., (radial.y()-raise_by)/length)))
        blend = ease((weight-.35)/.65)
        turn = max(-46.*blend, min(25.*blend, math.degrees(desired-old_angle)))
        if abs(turn) < .35:
            return False
        passenger.rig.rotate_leg(self.leg, turn, turn, turn, redraw=False)
        passenger.rig.draw()
        return True

    def apply_contact(self, dt, weight, base):
        """贴地放置乘员并求解手到脚踝的约束，保持拖拽接触。"""
        actor, passenger = self.actor, self.passenger
        scale = self.scale
        region = passenger.silhouette()
        trunk = self.drag_trunk(region)
        give = self.drag_floor_give*passenger.rig.standing_height*scale*ease((weight-.36)/.64)
        self.settle_drag_body(dt, weight, region, trunk, give)
        basis = passenger.basis()
        ground_y = self.floor-self.drag_support(basis, region, trunk, give)
        grip_offset = basis.map(passenger.rig.grip_point(LEG, self.leg))
        shoulder = world_anchor(actor, "shoulder", self.hand)
        span = .97*actor.rig.arm_span(self.hand)*scale
        reach_x = min(.22*self.height*scale, .43*span)
        # Leave a slight bend in the elbow instead of spending its whole reach.
        reach_y = math.sqrt(max(0., span**2-reach_x**2))
        ankle_y = ground_y+grip_offset.y()
        shoulder_drop = ankle_y-shoulder.y()
        raise_by = shoulder_drop-max(-reach_y, min(reach_y, shoulder_drop))
        if self.adjust_drag_ankle(basis, grip_offset, raise_by, weight):
            region = passenger.silhouette()
            ground_y = self.floor-self.drag_support(basis, region, self.drag_trunk(region), give)
            grip_offset = basis.map(passenger.rig.grip_point(LEG, self.leg))
        reach = ease(weight/.65)
        ankle_y = ground_y+grip_offset.y()
        bend = min(self.drag_crouch_limit*self.height, max(0., ankle_y-shoulder.y()-reach_y)/scale)
        actor.rig.crouch(bend*reach, redraw=False)
        actor.root.setY(self.floor+actor.rig.support()[2]*scale)
        shoulder = world_anchor(actor, "shoulder", self.hand)
        elbow_room = math.sqrt(max(0., span**2-(ankle_y-shoulder.y())**2))
        goal = QPointF(shoulder.x()+self.toward*min(reach_x, max(.20*reach_x, elbow_room)), ankle_y)
        reach_hand(actor, self.hand, goal, reach, redraw=False)
        coupled_x = self.hand_driver().x()-grip_offset.x()
        passenger.root = QPointF(base.x()+(coupled_x-base.x())*weight, ground_y)
