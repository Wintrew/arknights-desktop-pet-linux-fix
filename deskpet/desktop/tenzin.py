"""Let SilverAsh's own animated bird fly a circuit of the current screen."""
import math
import random

from PySide6.QtCore import QPointF, QRectF
from shiboken6 import isValid

from deskpet.animation.rig import Rig, TENZIN, TENZIN_FEET
from deskpet.desktop.effect_window import EffectWindow
from deskpet.desktop.screen_edges import DOWN


def _feet(rig):
    # The bounding box of the wings moves by a whole body length each beat.
    legs = rig.parts_bounds(TENZIN_FEET)
    return QPointF(legs.center().x(), legs.bottom())


def _crown(pet):
    # Measure the visible hair between the ears, excluding names and arrows.
    head = pet.basis().mapRect(pet.rig.head_bounds()).translated(pet.origin)
    band = QRectF(head.center().x()-4., 0., 8., head.center().y())
    hair = pet.body_region.intersected(band.toAlignedRect()).boundingRect()
    y = hair.top() if not hair.isEmpty() else head.top()
    return pet.root - pet.origin + QPointF(head.center().x(), y+3.)


class _BirdWindow(EffectWindow):
    def draw_bird(self, rig, position, facing, tilt, area):
        self.rig, self.position, self.facing, self.tilt = rig, position, facing, tilt
        # Keep the tile size stable across wing beats.
        bounds = QRectF(position.x()-86.*rig.scale, position.y()-104.*rig.scale,
                        172.*rig.scale, 157.*rig.scale)
        self.present(bounds.intersected(QRectF(area)))

    def paint_effect(self, painter):
        if self.rig.handle:
            painter.translate(self.position-QPointF(self.pos()))
            painter.scale(self.facing, 1.)
            painter.rotate(self.tilt)
            painter.translate(-_feet(self.rig))
            self.rig.paint_parts(painter, TENZIN)


class Tenzin:
    def __init__(self, owner, candidates):
        self.owner, self.rig, self.display = owner, owner.rig, owner.display
        self.target = random.choice(candidates) if candidates and random.random() < .7 else None
        self.target_rig = self.target.rig if self.target else None
        self.perched = None
        self.window = _BirdWindow(owner)
        self.position = self._home()
        self.facing = owner.facing
        area = self.display.availableGeometry()
        side = 1 if self.position.x() < area.center().x() else -1
        self.turn = QPointF(area.center().x()+side*area.width()*random.uniform(.24, .39),
                            area.top()+area.height()*random.uniform(.36, .54))
        self._start("out", self.turn)
        self.rig.set_tenzin_visible(False)

    def _home(self):
        return self.owner.root + self.owner.basis().map(_feet(self.rig))

    def _start(self, stage, destination):
        self.stage, self.start, self.elapsed = stage, self.position, 0.
        offset = destination-self.start
        self.duration = min(4., 1.15+math.hypot(offset.x(), offset.y())/660.)

    def _can_land(self):
        pet = self.target
        return (pet is not None and isValid(pet) and pet.isVisible() and pet.display == self.display
                and pet.rig is self.target_rig and pet.rig.handle and pet.mode == "walk"
                and pet.surface == DOWN and not pet.portal and pet.exit_direction is None
                and not pet.menu_open and not pet.control.active and not pet.descent)

    def _leave(self):
        if self.perched:
            if isValid(self.target):
                self.target.tenzin_tip = None
            self.perched.close()
            self.perched = None

    def advance(self, dt):
        if (self.window is None or not isValid(self.window) or not self.owner.isVisible()
                or self.owner.display != self.display or self.owner.rig is not self.rig or not self.rig.handle):
            self.close()
            return False
        area = self.display.availableGeometry()
        self.elapsed += dt
        if ((self.stage in ("approach", "perch") and not self._can_land())
                or (self.stage == "perch" and self.elapsed >= 2.6)):
            self._leave()
            self._start("return", self._home())
        if self.stage == "perch":
            self.position = _crown(self.target)
            self.perched.step(dt, 0, 0., 0., redraw=False)
            height = _feet(self.perched).y() - self.perched.parts_bounds(TENZIN).top()
            self.target.tenzin_tip = self.position.y() - height
            self.window.draw_bird(self.perched, self.position, self.target.facing, 0., area)
            return True

        if self.stage == "out":
            goal = self.turn
        elif self.stage == "approach":
            goal = _crown(self.target)
        else:
            goal = self._home()
        t = min(1., self.elapsed/self.duration)
        ease = t*t*(3.-2.*t)
        lift = min(.18*area.height(), max(0., min(self.start.y(), goal.y())-area.top()-100.*self.rig.scale))
        pos = self.start + (goal-self.start)*ease - QPointF(0., lift*math.sin(t*math.pi))
        velocity = (pos-self.position)/max(dt, .001)
        if abs(velocity.x()) > 10.:
            self.facing = 1 if velocity.x() > 0. else -1
        tilt = max(-14., min(14., velocity.y()*.045))
        self.position = pos
        self.window.draw_bird(self.rig, pos, self.facing, tilt, area)
        if t < 1.:
            return True
        if self.stage == "out":
            if self._can_land():
                self._start("approach", _crown(self.target))
            else:
                self._start("return", self._home())
        elif self.stage == "approach":
            # The Sit clip folds the wings and keeps the scarf fluttering.
            # Sample it separately so SilverAsh can continue his own walk.
            try:
                self.perched = Rig(self.rig.name, self.owner.size_percent/100., outfit=self.rig.outfit)
            except (OSError, RuntimeError):
                # The role pack may have been removed while SilverAsh was loaded.
                self._start("return", self._home())
                return True
            self.perched.sit()
            self.perched.step(.65, 0, 0., 0., redraw=False)
            self.stage, self.elapsed = "perch", 0.
        else:
            self.close()
            return False
        return True

    def close(self):
        if self.window is None:
            return
        if isValid(self.window):
            self.window.close()
        self.window = None
        self._leave()
        if self.rig.handle:
            self.rig.set_tenzin_visible(True)
