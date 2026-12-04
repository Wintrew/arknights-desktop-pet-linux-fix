"""Operator-specific desktop interactions and the short, click-through fire shower."""
import math
import time
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

ASSETS = Path(__file__).resolve().parent/"assets/effects"
ANGEL = "新约能天使"
TALULAH = "塔露拉（友方）"


@lru_cache(maxsize=2)
def sprite(name):
    return QImage(str(ASSETS/name)).convertToFormat(QImage.Format_ARGB32_Premultiplied)


class FireRain(QWidget):
    lanes = 6
    waves = 4
    interval = .85
    travel_time = 2.6

    def __init__(self, pet):
        super().__init__(pet, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setGeometry(pet.display.availableGeometry())
        self.started = time.monotonic()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.timer.start(33)
        self.show()
        self.setGeometry(pet.display.availableGeometry())

    def advance(self):
        if time.monotonic()-self.started >= (self.waves-1)*self.interval+self.travel_time:
            self.close()
        else:
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(event.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        elapsed = time.monotonic()-self.started
        width = min(190., self.height()/self.lanes*1.45, self.width()*.17)
        height = width*72/192
        image = sprite("oxi_fire.png")
        for wave in range(self.waves):
            age = elapsed-wave*self.interval
            if not 0 <= age < self.travel_time:
                continue
            left = -width+(self.width()+width)*age/self.travel_time
            for lane in range(self.lanes):
                center = (lane+.5)*self.height()/self.lanes
                frame = (int(age*24)+lane*5+wave*3)%16
                p.drawImage(QRectF(left, center-height/2, width, height), image,
                            QRectF(frame%4*192, frame//4*72, 192, 72))
        p.end()


class OperatorEffects:
    def __init__(self):
        self.halo = 0
        self.edr_active = False
        self.ready_at = time.monotonic()+45
        self.target = QRectF()
        self.rain = None

    def clear(self, pet):
        if self.edr_active:
            pet.rig.api.pet_halo_edr(int(pet.winId()), 0., 0., 0., 0.)
            self.edr_active = False
        if self.rain:
            self.rain.close()
            self.rain = None
        self.target = QRectF()

    def skill_rect(self, pet, origin, rear=False):
        if pet.rig.name != TALULAH or time.monotonic() < self.ready_at:
            return QRectF()
        if rear:
            # The baked rear frames have their own head pose. Measure the
            # crown from the rendered upper band in these frames.
            body = pet.body_region.boundingRect()
            band = QRect(body.x(), body.y(), body.width(), max(1, body.height()//5))
            head = QRectF(pet.body_region.intersected(band).boundingRect())
        else:
            head = pet.basis().mapRect(pet.rig.head_bounds()).translated(origin)
        size = 27*pet.size_percent/100
        return QRectF(head.center().x()-size/2, head.top()-size-3*pet.size_percent/100, size, size)

    @staticmethod
    def paint_skill(painter, rect):
        pulse = rect.width()*.04*(1+math.sin(4*time.monotonic()))
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(rect.adjusted(pulse,pulse,-pulse,-pulse), sprite("skill_ready.png"))

    def layout(self, pet):
        self.target = QRectF()
        role = pet.rig.name
        visible = (not pet.portal and not pet.descent and pet.mode in ("walk","hover","rest","perch","dance")
                   and not pet.rig.turn_projection)
        if visible and role == ANGEL:
            halo = pet.rig.halo_bounds(self.halo)
            if not halo.isEmpty():
                self.target = pet.basis().mapRect(halo).translated(pet.origin)
        elif role == TALULAH:
            self.target = self.skill_rect(pet, pet.origin, pet.descent or pet.rig.turn_projection)
            if not self.target.isEmpty():
                p = pet.overlay_painter()
                if pet.portal:
                    p.setClipRect(pet.portal.clip(pet))
                self.paint_skill(p, self.target)
                p.end()
        if QApplication.platformName()=="cocoa" and (self.edr_active or
                (role==ANGEL and self.halo==1 and pet.isVisible() and not self.target.isEmpty())):
            r = self.target if role==ANGEL and self.halo==1 else QRectF()
            self.edr_active = bool(pet.rig.api.pet_halo_edr(int(pet.winId()), r.x(),r.y(),r.width(),r.height()))

    def click(self, pet, pos):
        if self.target.isEmpty() or not self.target.contains(pos):
            return False
        if pet.rig.name == ANGEL:
            self.halo = -1 if self.halo == 1 else 1
            pet.rig.halo_bounds(self.halo)
            pet.rig.draw()
        else:
            self.ready_at = time.monotonic()+45
            self.rain = FireRain(pet)
            self.rain.destroyed.connect(self.rain_closed)
        pet.redraw()
        return True

    def rain_closed(self):
        self.rain = None
