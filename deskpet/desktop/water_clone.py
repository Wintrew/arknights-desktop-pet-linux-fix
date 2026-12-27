"""Muelsyse's water double borrows another operator's live pose."""
import math
import random

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from shiboken6 import isValid

from deskpet.desktop.effect_window import EffectWindow
from deskpet.desktop.pose_sprite import pose_sprite
from deskpet.desktop.screen_edges import DOWN, surface_floor


def _tint(image, elapsed):
    """Keep the source alpha and face detail underneath moving bands of light."""
    water = QLinearGradient(0., 0., 0., image.height())
    water.setColorAt(0., QColor(129, 255, 237, 175))
    water.setColorAt(.48, QColor(34, 206, 205, 142))
    water.setColorAt(1., QColor(6, 109, 169, 212))
    gleam = QLinearGradient(0., 0., .12*image.width(), .37*image.height())
    gleam.setSpread(QLinearGradient.RepeatSpread)
    gleam.setColorAt(0., QColor(217, 255, 252, 0))
    gleam.setColorAt(.38, QColor(217, 255, 252, 21))
    gleam.setColorAt(.49, QColor(217, 255, 252, 104))
    gleam.setColorAt(.54, QColor(217, 255, 252, 0))
    with QPainter(image) as painter:
        painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        painter.fillRect(image.rect(), water)
        shift = round(.37*image.height()*(elapsed % 1.8)/1.8)
        painter.translate(0, -shift)
        painter.fillRect(image.rect().translated(0, shift), gleam)


class WaterClone(EffectWindow):
    duration = 7.5

    def __init__(self, owner, candidates):
        super().__init__(owner)
        self.elapsed = 0.
        self.target = random.choice(candidates) if candidates else None
        if self.target is None:
            return
        self.rig = self.target.rig
        self.last_x = self.target.root.x()
        # Form next to Muelsyse on the less crowded side. From then on follow
        # the copied operator's displacements, including changes of direction.
        area = owner.display.availableGeometry()
        gap = .36*(owner.rig.standing_height+self.rig.standing_height)
        options = (owner.root.x()+gap, owner.root.x()-gap)
        self.x = max(options, key=lambda x: min(x-area.left(), area.right()-x, abs(x-self.last_x)))

    def _available(self):
        pet = self.target
        return (pet is not None and isValid(self) and isValid(pet) and pet.isVisible()
                and pet.rig is self.rig and self.rig.handle and pet.display == self.parentWidget().display
                and pet.surface == DOWN and not pet.portal and not pet.descent and not pet.control.room
                and pet.exit_direction is None and pet.mode not in ("enter", "exit", "cross", "corner"))

    def advance(self, dt):
        self.elapsed += dt
        if self.elapsed >= self.duration or not self._available():
            self.close()
            return False
        # The target may be scheduled later in this same frame.
        self.parentWidget().timer.compose(self._sample)
        return True

    def close(self):
        self.target = None
        if isValid(self):
            return super().close()
        return True

    def _sample(self):
        if not self._available():
            return
        pet = self.target
        self.image, self.local = pose_sprite(self.rig)
        if self.image.isNull():
            self.hide()
            return
        _tint(self.image, self.elapsed)
        self.basis = pet.basis()
        area = pet.display.availableGeometry()
        h = self.height_unit = self.rig.standing_height*pet.control.scale
        margin = min(.42*h, area.width()*.5)
        self.x = min(area.right()+1-margin, max(area.left()+margin, self.x+pet.root.x()-self.last_x))
        self.last_x = pet.root.x()
        self.root = QPointF(self.x, pet.root.y())
        self.pool = QPointF(self.x, min(pet.root.y(), surface_floor(area, DOWN)))
        body = self.basis.mapRect(self.local).translated(self.root)
        foam = QRectF(self.x-.5*h, self.pool.y()-1.15*h, h, 1.22*h)
        self.present(foam.united(body).toAlignedRect().intersected(area))

    def paint_effect(self, painter):
        h, t = self.height_unit, self.elapsed
        fill = min(1., t/.7, (self.duration-t)/.9)
        fill = fill*fill*(3.-2.*fill)
        painter.translate(self.pool-QPointF(self.pos()))
        for phase in (0., .5):
            u = (t*.94+phase) % 1.
            painter.setPen(QPen(QColor(115, 255, 236, round(210*(1-u))), .009*h))
            painter.setBrush(QColor(23, 185, 204, round(80*(1-u))))
            radius = (.13+.34*u)*h
            painter.drawEllipse(QPointF(0., -.015*h), radius, .11*radius)

        # Rise from a small pool and drain back into it at the end.
        painter.save()
        if fill < 1.:
            painter.setClipRect(QRectF(-h, -1.45*h*fill, 2*h, (1.45*fill+.12)*h))
        painter.setOpacity(.76*min(1., fill*3.))
        painter.translate(self.root-self.pool)
        painter.setTransform(self.basis, True)
        painter.drawImage(self.local, self.image)
        painter.restore()

        painter.setBrush(QColor(108, 249, 236, 114))
        painter.setPen(QPen(QColor(209, 255, 247, 225), .005*h))
        for i in range(9):
            u = (t*(.52+.07*(i % 3))+i*.37) % 1.
            x = (-1 if i % 2 else 1)*(.24+.11*math.sin(i+u*5.))
            r = h*(.009+.006*(i % 3))*math.sin(math.pi*u)
            painter.drawEllipse(QPointF(x*h, -h*u*fill), r, r)
