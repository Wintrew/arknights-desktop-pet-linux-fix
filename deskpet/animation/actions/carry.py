"""Carry a partner on the actor's shoulder and lower them to the floor."""
from functools import lru_cache
import math

from PySide6.QtCore import QPointF
from PySide6.QtGui import QTransform

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._pair import TransportAction
from deskpet.animation.contacts import Attachment, reach_hand, world_anchor
from deskpet.animation.recovery import CARRY_RISE
from deskpet.animation.rig import CHEST
from deskpet.desktop.window_edges import raise_overlay
from deskpet.social.cards import load_roster_cards


@lru_cache(maxsize=1)
def _restless_passengers():
    """只读取本地角色卡的性格描述，缺卡时保持放松。"""
    try:
        cards = load_roster_cards()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return frozenset()
    cues = ("冲动", "好动", "调皮", "戏谑", "窘迫")
    return frozenset(name for name, card in cards.items()
                     if isinstance(card.get("traits"), str) and any(cue in card["traits"] for cue in cues))


class Carry(TransportAction):
    """将搭档的髋部约束到发起者肩部，并处理扛起时的图层遮挡。"""

    action = "carry"
    front_index = 0
    passenger_tilt = 1.33
    release_spacing = .55
    rise_keys = CARRY_RISE

    def __init__(self, actor, passenger):
        """初始化扛起动作所需的乘员位置与接触覆盖层状态。"""
        super().__init__(actor, passenger)
        self.overlay = None
        self.shoulder_height = None
        self.lean = 0.
        taller = max(0., passenger.rig.standing_height-self.height)
        self.base_lift = min(.13*self.height, .28*taller)
        self.extra_lift = 0.
        self.support_constraint = Attachment(self.shoulder_driver, self.passenger_anchor, self.translate_passenger)

    def prepare_passenger(self):
        self.struggles = self.passenger.rig.name in _restless_passengers()

    def passenger_anchor(self):
        """返回乘员在桌面坐标中的当前抓持锚点。"""
        return world_anchor(self.passenger, "hip")

    def shoulder_driver(self):
        """返回支撑乘员的肩部在桌面上的位置。"""
        shoulder = world_anchor(self.actor, "shoulder", self.hand)
        # A single free arm can originate across the chest. Keep the load
        # to one side of the neck, within reach of that arm.
        x = self.toward*(shoulder.x()-self.actor.root.x())/self.scale
        offset = min(.80*self.actor.rig.arm_span(self.hand), max(.11*self.height-x, .03*self.height))
        lift = .04*self.height+self.base_lift+self.extra_lift
        return shoulder + QPointF(self.toward*offset, -lift)*self.scale

    def translate_passenger(self, offset):
        """按桌面坐标中的偏移移动乘员根节点。"""
        self.passenger.root += offset

    def clear_floor_about_grip(self, driver, local_grip, weight, dt):
        """保持抓持点不动，调整乘员倾角以获得离地间隙。"""
        blend = ease((weight-.72)/.28)
        if blend <= 0. or self.release_at is not None:
            return
        pet = self.passenger
        region = pet.silhouette()

        def cost(lean):
            """优先留出地面间隙，限制长尾和饰品对躯干倾角的影响。"""
            angle = self.angle+self.toward*lean
            transform = QTransform().rotateRadians(angle).scale(pet.facing*self.scale, self.scale)
            sole = transform.map(region).boundingRect().bottom()
            gap = self.floor-driver.y()-sole+transform.map(local_grip).y()
            shortfall = max(0., (2.-gap)/self.scale+self.extra_lift)
            return shortfall+.10*self.height*abs(lean), shortfall, lean

        # The lowest visible point can swap between a boot and a trailing
        # accessory. Follow the correction gradually, even when it vanishes.
        best = cost(0.)
        if best[1] > 0.:
            best = min(best, *(cost(lean) for lean in (.08, -.08, .17, -.17, .29, -.29)))
        _, shortfall, preferred = best
        follow = 1.-math.exp(-10.*dt)
        self.lean += (preferred-self.lean)*follow
        self.extra_lift += (min(.13*self.height-self.base_lift, shortfall)-self.extra_lift)*follow
        pet.angle += self.toward*self.lean*blend

    def pose_passenger(self, dt, weight):
        """让腰、肘和双膝随肩膀起伏，刚扛稳时按性格短暂挣动。"""
        passenger = self.passenger
        rig = passenger.rig
        # The shoulder rises before the suspended limbs catch up. Measure
        # its motion relative to the floor so depth changes don't jar the pose.
        shoulder = world_anchor(self.actor, "shoulder", self.hand)
        height = (self.floor-shoulder.y())/(self.height*self.scale)
        if self.shoulder_height is None:
            self.shoulder_height = height
        self.shoulder_height += (height-self.shoulder_height)*(1.-math.exp(-9.*dt))
        lag = math.tanh((height-self.shoulder_height)*65.)
        kick = 0.
        t = (self.elapsed-self.lift_time)/.86
        if self.struggles and 0. < t < 1. and (self.release_at is None or self.release_at >= self.lift_time):
            kick = math.sin(math.pi*t)**2*math.sin(4.*math.pi*t)

        # Keep gravity pointing down when either rig is mirrored. The hips
        # remain attached while the back folds and the forearms hang loose.
        side = self.toward*passenger.facing
        fold = side*(26.+5.*lag-8.*kick)*weight
        arm, elbow = side*(70.+10.*kick), side*(92.+5.*lag+22.*kick)
        rig.step(dt, 0, 0., passenger.angle*passenger.facing, face=passenger.face_override or 0,
                 flip=(fold, 0., 0., arm, elbow, .82*weight), grip=CHEST, redraw=False)
        for leg in (0, 1):
            bend = -13.-4.*lag+(1.-2.*leg)*18.*kick
            rig.rotate_leg(leg, side*bend, side*(1.7*bend-9.), side*(bend-7.), weight, redraw=False)
        rig.draw()

    def apply_contact(self, dt, weight, base):
        """将乘员锚点约束到发起者的肩部，并调整发起者的手臂。"""
        actor, passenger = self.actor, self.passenger
        actor.rig.crouch(.12*self.height*4.*weight*(1.-weight), redraw=False)
        actor.root.setY(self.floor+actor.rig.support()[2]*self.scale)
        self.clear_floor_about_grip(self.shoulder_driver(), passenger.rig.hip(), weight, dt)
        if weight < 1.:
            passenger.root = QPointF(base.x(), min(base.y(), self.ground_passenger(passenger.angle)))
        self.support_constraint.solve(weight)
        if weight <= 0.:
            return
        support = self.passenger_anchor()+QPointF(self.toward*.075, .055)*passenger.rig.standing_height*self.scale
        reach_hand(actor, self.hand, support, weight, elbow_down=True, redraw=False)

    def after_draw(self, weight):
        """使用当前绘图位置更新遮挡重叠区域的手臂覆盖层。"""
        if weight > .60:
            if self.overlay is None:
                from deskpet.desktop.contact_overlay import ContactOverlay
                raise_overlay(self.actor)
                self.overlay = ContactOverlay()
                from deskpet.animation.contact_layers import contact_layers
                self.overlay.layers = contact_layers(self)
            self.overlay.refresh(self.passenger, self.actor, self.hand)
        elif self.overlay is not None:
            self.overlay.hide()

    def release(self, interruptor=None, *, interrupted=False):
        """清理扛起动作的覆盖层并还原两名参与者。"""
        if self.overlay is not None:
            self.overlay.close()
            self.overlay.deleteLater()
        super().release(interruptor, interrupted=interrupted)
