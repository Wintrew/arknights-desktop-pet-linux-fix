"""Wis'adel leaves her outfit's revenant on the floor after a backflip."""
from PySide6.QtCore import QPointF, QRectF
from shiboken6 import isValid

from deskpet.animation.role_assets import ASSET_ROOT
from deskpet.animation.summon import Summon
from deskpet.desktop.effect_window import EffectWindow
from deskpet.desktop.screen_edges import DOWN, surface_floor


class SoulShadow(EffectWindow):
    duration = 8.

    def __init__(self, owner, stem):
        token = Summon(ASSET_ROOT / stem)
        self.start = token.sample("Start", 0.)
        self.cycle = token.sample("Idle", 0.)
        if min(self.start, self.cycle) <= 0.:
            token.close()
            raise ValueError("魂灵之影缺少入场或待机动作")
        super().__init__(owner)
        self.token, self.owner = token, owner
        area = owner.display.availableGeometry()
        self.h = owner.rig.standing_height
        self.scale = min(self.h/520., area.width()/400.)
        margin = 190*self.scale
        # Leave the shadow behind the walker so it won't cover her face and
        # body as she walks away. Use the forward side at a screen edge.
        spots = [max(area.left()+margin, min(area.right()-margin, owner.root.x()+sign*.78*self.h))
                 for sign in (-owner.facing, owner.facing)]
        x = spots[0] if abs(spots[0]-owner.root.x()) > .6*self.h else spots[1]
        self.origin = QPointF(x, surface_floor(area, DOWN))
        self.elapsed = self.next_frame = 0.
        self.applied = None
        self.image = None

    def _opacity(self, factor):
        # Affect just this window. Never write the user's opacity preference,
        # and restore their latest choice even if changed mid-effect.
        owner = self.owner
        if not isValid(owner):
            return
        opacity = round(owner.opacity_percent*factor)/100.
        if self.applied == (owner.opacity_percent, opacity):
            return
        self.applied = (owner.opacity_percent, opacity)
        if owner.gpu_display is None:
            owner.setWindowOpacity(opacity)
        else:
            owner.gpu_display.set_opacity(opacity)

    def advance(self, dt):
        self.elapsed += dt
        t = self.elapsed
        if t >= self.duration:
            return False
        if t < self.next_frame:
            return True
        self.next_frame = t+1./30.
        distance = abs(self.owner.root.x()-self.origin.x())/self.h
        fade = min(1., (self.duration-t)/.42)
        inside = min(1., max(0., (1.5-distance)/.55))
        self._opacity(1.-.62*inside*min(fade, t/.38))
        # This is a stationary deployment. Walking out of range breaks
        # camouflage, and walking back in before it expires restores it.
        intro = t < self.start
        track = "Start" if intro else "Idle"
        phase = t if intro else (t-self.start) % self.cycle
        self.image, self.local = self.token.render(track, phase, self.scale)
        self.fade = fade
        rect = QRectF(self.local).translated(self.origin).toAlignedRect()
        self.present(rect.intersected(self.owner.display.availableGeometry()))
        return True

    def paint_effect(self, painter):
        if self.image is not None:
            painter.setOpacity(self.fade)
            painter.drawImage(self.origin-QPointF(self.pos())+QPointF(self.local.topLeft()), self.image)

    def close(self):
        self._opacity(1.)
        self.token.close()
        return super().close()
