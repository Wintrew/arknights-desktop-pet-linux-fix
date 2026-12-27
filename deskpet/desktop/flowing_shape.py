"""Muelsyse's summon, sampled directly from the two local battle skeletons."""
import math

from PySide6.QtCore import QPointF, QRectF

from deskpet.animation.role_assets import ASSET_ROOT, FLOWING_SHAPES
from deskpet.animation.summon import Summon
from deskpet.desktop.cameos import _Scene, _pose, _wave


class FlowingShape(_Scene):
    def __init__(self, owner, form, neighbors):
        # The local game dump has two complete skins. Use the green New
        # Branches summon for the default outfit, whose token is avatar-only.
        fallback = FLOWING_SHAPES["build_char_249_mlyss_boc#8"]
        stem = FLOWING_SHAPES.get(owner.rig.outfit, fallback)
        token = Summon(ASSET_ROOT / stem)
        tracks = ("Start", "Idle_1", "Change_"+form, form+"_Idle",
                  form+"_Attack", form+"_Idle", form+"_Die")
        timeline = []
        end = 0.
        for name in tracks:
            length = token.sample(name, 0.)
            if length <= 0.:
                token.close()
                raise ValueError(f"流形动作时长无效 {name}")
            timeline.append((end, name))
            end += length
        super().__init__(owner)
        self.token, self.timeline, self.duration = token, timeline, end
        self.track = None
        self.next_paint = 0.
        self.scale = min(self.h/420., self.area.height()/595., self.area.width()/760.)
        self.image = None
        margin = 242.*self.scale
        left, right = self.area.left()+margin, self.area.right()-margin
        x = owner.root.x()
        near = [p.root.x() for p in neighbors if p is not owner and p.isVisible()
                and p.display == owner.display]
        spots = [min(right, max(left, x+sign*step*self.h))
                 for step in (1.02, 1.5) for sign in (owner.facing, -owner.facing)]

        def room(candidate):
            return min([self.h, abs(candidate-x), *(abs(candidate-p) for p in near)])

        point = max(spots, key=room)
        self.origin = QPointF(point, self.floor)
        # On very narrow screens put the token above the operator.
        if abs(point-x) < .58*self.h:
            self.origin.setY(max(self.area.top()+560*self.scale, self.floor-1.05*self.h))
        owner.facing = 1 if point >= x else -1
        self.facing = -owner.facing

    def pose(self, dt):
        t = self.elapsed
        _pose(self.owner, dt, face=1 if self.track and "Attack" in self.track else 0)
        _wave(self.owner, t*4., min(1., t/.32, max(0., (3.8-t)/.45)))
        if t < self.next_paint:
            return
        self.next_paint = (math.floor(t*30.)+1)/30.
        start, self.track = next(key for key in reversed(self.timeline) if key[0] <= t)
        self.image, self.local = self.token.render(self.track, t-start, self.scale)
        if self.image.isNull():
            self.hide()
            return
        bounds = QRectF(self.local)
        if self.facing < 0:
            bounds.moveLeft(-bounds.right())
        self.present(bounds.translated(self.origin).toAlignedRect().intersected(self.area))

    def paint_effect(self, painter):
        if self.image is not None:
            painter.translate(self.origin-QPointF(self.pos()))
            painter.scale(self.facing, 1.)
            painter.drawImage(self.local.topLeft(), self.image)

    def close(self):
        self.token.close()
        return super().close()
