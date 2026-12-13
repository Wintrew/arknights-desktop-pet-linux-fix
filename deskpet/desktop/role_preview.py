"""Live, local Spine preview for the operator wardrobe."""
from time import monotonic

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from deskpet.animation.rig import Rig


class RolePreview(QWidget):
    """Render a single idle rig, with a stationary camera for each costume."""

    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rig = None
        self.image = QPixmap()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.advance)
        self.setMinimumSize(90, 100)

    def release(self):
        self.timer.stop()
        if self.rig is not None:
            self.rig.close()
            self.rig = None

    def load(self, name, outfit, image, available):
        self.release()
        self.image = image
        self.update()
        if not available:
            return
        try:
            self.rig = Rig(name, factor=1.5, outfit=outfit)
            self.rig.set_render_density(self.devicePixelRatioF())
            self.rig.walk(False)
            self.rig.step(.36, 0, 0., 0.)
            # Keep the camera steady while the character breathes. Only widen
            # the framing if a sleeve, wing or trailing accessory needs it.
            self.bounds = self.rig.paint_rect()
            if self.rig.costume:
                height = self.rig.standing_height
                self.bounds = QRectF(-.5*height, -1.05*height, height, 1.1*height)
            self.last_frame = monotonic()
            self.timer.start()
        except (OSError, RuntimeError, ValueError) as error:
            self.release()
            self.failed.emit(str(error))

    def advance(self):
        if self.rig is None or not self.isVisible() or self.window().isMinimized():
            return
        now = monotonic()
        try:
            if self.rig.device_ratio != self.devicePixelRatioF():
                self.rig.set_render_density(self.devicePixelRatioF())
            self.rig.step(min(.1, now-self.last_frame), 0, 0., 0.)
        except (OSError, RuntimeError, ValueError) as error:
            self.release()
            self.failed.emit(str(error))
        if self.rig and not self.rig.costume:
            self.bounds = self.bounds.united(self.rig.paint_rect())
        self.last_frame = now
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        cx = w/2
        ground = .89*h
        if self.rig:
            zoom = min(.96*w/max(1., self.bounds.width()), .86*h/max(1., self.bounds.height()))
            ground = .52*h + .44*zoom*self.bounds.height()
        p.setPen(Qt.NoPen)
        p.translate(cx, ground)
        # A soft contact shadow and a pair of broken arcs mark the floor.
        p.save()
        p.scale(1., .17)
        radius = min(w*.43, h*.32)
        shade = QRadialGradient(0, 0, radius)
        shade.setColorAt(0., QColor(6, 10, 17, 180))
        shade.setColorAt(1., QColor(6, 10, 17, 0))
        p.setBrush(shade)
        p.drawEllipse(QPointF(), radius, radius)
        p.restore()
        ring = QRectF(-radius, -.17*radius, radius*2, .34*radius)
        p.setPen(QPen(QColor(186, 223, 232, 50), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(ring)
        p.setPen(QPen(QColor(186, 223, 232, 110), 2))
        for angle in (190, 300):
            p.drawArc(ring, angle*16, 50*16)
        if self.rig:
            p.scale(zoom, zoom)
            p.translate(-self.bounds.center().x(), 0)
            self.rig.paint(p)
        elif not self.image.isNull():
            size = min(w*.68, h*.6, 180.)
            p.drawPixmap(QRectF(-size/2, -size, size, size), self.image, QRectF(self.image.rect()))
        p.end()
