"""Carry a partner on the actor's shoulder and lower them to the floor."""
import math

from PySide6.QtCore import QPointF
from PySide6.QtGui import QTransform

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import TransportAction
from deskpet.animation.contacts import Attachment, reach_hand, world_anchor
from deskpet.animation.recovery import CARRY_RISE
from deskpet.animation.rig import CHEST
from deskpet.desktop.window_edges import raise_overlay


class Carry(TransportAction):
    """将搭档的髋部约束到发起者肩部，并处理扛起时的图层遮挡。"""

    action = "carry"
    front_index = 1
    passenger_tilt = 1.33
    release_spacing = .55
    rise_keys = CARRY_RISE

    def __init__(self, actor, passenger):
        """初始化扛起动作所需的乘员位置与接触覆盖层状态。"""
        super().__init__(actor, passenger)
        self.overlay = None
        self.support_constraint = Attachment(self.shoulder_driver, self.passenger_anchor, self.translate_passenger)

    def prepare_passenger(self):
        # Lock the near boot before swinging the passenger up. Its projected
        # coordinate can cross the far boot as the legs sway.
        self.near_leg = min((0, 1), key=lambda side: self.passenger.rig.sole_point(side).x())

    def passenger_anchor(self):
        """返回乘员在桌面坐标中的当前抓持锚点。"""
        return world_anchor(self.passenger, "hip")

    def shoulder_driver(self):
        """返回支撑乘员的肩部在桌面上的位置。"""
        return world_anchor(self.actor, "shoulder", self.hand) + QPointF(self.toward*3., -5.)*self.scale

    def translate_passenger(self, offset):
        """按桌面坐标中的偏移移动乘员根节点。"""
        self.passenger.root += offset

    def clear_floor_about_grip(self, driver, local_grip, weight):
        """保持抓持点不动，调整乘员倾角以获得离地间隙。"""
        blend = ease((weight-.72)/.28)
        if blend <= 0.:
            return
        pet = self.passenger
        region = pet.silhouette()

        def gap(angle):
            """计算给定倾角下，抓持点固定时乘员轮廓与地面的间隙。"""
            transform = QTransform().rotateRadians(angle).scale(pet.facing*self.scale, self.scale)
            sole = transform.map(region).boundingRect().bottom()
            return self.floor-driver.y()-sole+transform.map(local_grip).y()

        # Tilting about the shoulder rest clears the floor without shifting the load.
        start = pet.angle
        error = gap(start)
        if error >= -.8:
            return
        nearest = start
        nearest_error = abs(error)
        for direction in (-1., 1.):
            lo, hi = start, start+direction*.55
            end_error = gap(hi)
            if error * end_error < 0.:
                for _ in range(7):
                    mid = (lo+hi)*.5
                    if error*gap(mid) > 0.:
                        lo = mid
                    else:
                        hi = mid
                if nearest_error > .8 or abs(hi-start) < abs(nearest-start):
                    nearest, nearest_error = hi, 0.
            elif abs(end_error) < nearest_error:
                nearest, nearest_error = hi, abs(end_error)
        pet.angle += (nearest-start)*blend

    def pose_passenger(self, dt, weight):
        """采样乘员的站立基准并按扛起权重倾斜身体。"""
        passenger = self.passenger
        lag = .10*math.sin(11.*self.elapsed)*weight
        passenger.rig.step(dt, 0, 0., passenger.angle*passenger.facing,
                           air=.23*weight, lag=lag, face=passenger.face_override or 0, grip=CHEST)

    def apply_contact(self, dt, weight, base):
        """将乘员锚点约束到发起者的肩部，并调整发起者的手臂。"""
        actor, passenger = self.actor, self.passenger
        actor.rig.crouch(.12*self.height*4.*weight*(1.-weight), redraw=False)
        actor.root.setY(self.floor+actor.rig.support()[2]*self.scale)
        self.clear_floor_about_grip(self.shoulder_driver(), passenger.rig.hip(), weight)
        passenger.root = QPointF(base.x(), min(base.y(), self.ground_passenger(passenger.angle)))
        self.support_constraint.solve(weight)
        if weight <= 0.:
            return
        support = self.passenger_anchor()+QPointF(-self.toward*.09*passenger.rig.standing_height,
                                                  .07*passenger.rig.standing_height)*self.scale
        reach_hand(actor, self.hand, support, weight, redraw=False)

    def after_draw(self, weight):
        """使用当前绘图位置更新遮挡重叠区域的手臂覆盖层。"""
        if weight > .60:
            if self.overlay is None:
                from deskpet.desktop.contact_overlay import ContactOverlay
                raise_overlay(self.passenger)
                self.overlay = ContactOverlay()
                from deskpet.animation.contact_layers import contact_layers
                self.overlay.layers = contact_layers(self)
            self.overlay.refresh(self.actor, self.passenger, self.hand)
        elif self.overlay is not None:
            self.overlay.hide()

    def release(self, interruptor=None, *, interrupted=False):
        """清理扛起动作的覆盖层并还原两名参与者。"""
        if self.overlay is not None:
            self.overlay.close()
            self.overlay.deleteLater()
        super().release(interruptor, interrupted=interrupted)
