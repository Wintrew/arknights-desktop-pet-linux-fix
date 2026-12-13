"""Play a handheld prop interaction using its image-space contact points."""
from functools import lru_cache, partial

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter, QTransform

from deskpet.animation.actions._base import ease
from deskpet.animation.actions._gesture import GestureAction
from deskpet.animation.contacts import free_hands, reach_hand
from deskpet.animation.interaction_props import INTERACTION_PROPS
from deskpet.animation.rig import Rig
from deskpet.animation.role_assets import role_available


CLIPBOARD = INTERACTION_PROPS["clipboard"]


@lru_cache(maxsize=1)
def clipboard_image(role):
    """Use the same atlas attachment as a physical clipboard dropped on the floor."""
    rig = Rig(role)
    try:
        return rig.clipboard_image
    finally:
        rig.close()


class UseItem(GestureAction):
    action = "use_item"

    @classmethod
    def can_start(cls, actor, target=None):
        rig = actor.rig
        if not super().can_start(actor, target):
            return False
        if rig.name == CLIPBOARD.source_role:
            return not (rig.clipboard_dropped or rig.carrying or rig.clipboard_image.isNull())
        return bool(free_hands(rig)) and role_available(CLIPBOARD.source_role)

    @classmethod
    def prepare(cls, desktop, node, actor, target):
        prop = INTERACTION_PROPS[node["item"]]
        if not desktop.gesture_available(actor, cls.action):
            return None
        try:
            image = (actor.rig.clipboard_image if actor.rig.name == prop.source_role
                     else clipboard_image(prop.source_role))
        except (OSError, RuntimeError):
            return None
        if image.isNull():
            return None
        return partial(desktop._begin_gesture, cls, actor, node["duration_s"], 1., None, prop=prop, image=image)

    def __init__(self, actor, *, duration, intensity, target, prop, image):
        super().__init__(actor, duration=duration, intensity=intensity, target=target)
        self.prop = prop
        self.hand = None  # Muelsyse reads the board already in her native pose.
        if self.rig.name != prop.source_role:
            self.hand = max(free_hands(self.rig), key=lambda side: self.rig.shoulder(side).x())
        self.image = image
        scale = prop.size_ratio*self.rig.standing_height/max(self.image.width(), self.image.height())
        width, height = self.image.width()*scale, self.image.height()*scale
        # The origin stays on the palm when the wrist tips the prop.
        self.rect = QRectF(-width*prop.grip[0], -height*prop.grip[1], width, height)
        self.angle = 0.
        self.opacity = 0.

    def pose(self):
        phase = self.elapsed/self.duration
        lift = ease(phase/.36)*ease((1.-phase)/.32)
        self.opacity = ease(phase/.12)*ease((1.-phase)/.14)
        rig = self.rig
        if self.actor.face_override is None and .34 < phase < .82:
            rig.set_action_face(8)
        scan = ease((phase-.36)/.29)
        rig.rotate_joint("head", (11.+4.*scan)*lift, redraw=False)
        if self.hand is None:
            return
        shoulder = rig.shoulder(self.hand)
        goal = shoulder + QPointF(.78, -.20-.10*scan)*rig.arm_span(self.hand)
        self.angle = -9.*lift
        top = QTransform().rotate(self.angle).mapRect(self.rect).top()
        goal.setY(max(goal.y(), rig.mouth().y()-top))
        reach_hand(self.actor, self.hand, self.actor.root+self.actor.basis().map(goal), lift, redraw=False)

    def paint_item(self, painter):
        """Draw in the actor's local coordinates and return the painted bounds."""
        if self.hand is None or self.elapsed >= self.duration or self.opacity <= 0.:
            return QRectF()
        hand = self.rig.palm(self.hand)
        transform = QTransform().translate(hand.x(), hand.y()).rotate(self.angle)
        painter.save()
        painter.setTransform(transform, True)
        painter.setOpacity(painter.opacity()*self.opacity)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(self.rect, self.image)
        painter.restore()
        return transform.mapRect(self.rect)
