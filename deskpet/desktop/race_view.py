"""Desktop course, animated riders and pointer overlay for the five-lap race."""
import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen,
                           QPolygonF, QRegion)
from PySide6.QtWidgets import QWidget

from deskpet.animation.rig import Rig
from deskpet.desktop.race_model import THROW_RANGE
from deskpet.desktop.stool_race import Ride


GOLD = QColor("#ffda58")
BLUE = QColor("#59e0ff")
WHITE = QColor("#f7fcff")
INK = QColor(9, 17, 28, 236)
RED = QColor("#ff6256")
OVERLAY = (Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
           Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)


@lru_cache(maxsize=12)
def _font(px):
    font = QFont()
    font.setPixelSize(px)
    font.setWeight(QFont.Bold)
    return font


def _polygon(*points):
    return QPolygonF([QPointF(x, y) for x, y in points])


def _line(p, x, y, u, v):
    p.drawLine(QPointF(x, y), QPointF(u, v))


def _offset(point, distance):
    angle = math.radians(point.angle)
    return QPointF(point.x + math.sin(angle)*distance, point.y - math.cos(angle)*distance)


def _box(x, y, radius):
    return QRectF(x-radius, y-radius, radius*2, radius*2).toAlignedRect()


class Rider:
    """A separate Sit rig lets a visitor depart without invalidating this race."""

    def __init__(self, name, outfit):
        self.rig = Rig(name, factor=.48, outfit=outfit, separate_broom=True)
        try:
            self.rig.set_stool(Ride(1))
        except Exception:
            self.rig.close()
            raise
        bounds = self.rig.paint_rect()
        height = self.rig.stool.layout.ground.y() - bounds.top()
        self.scale = min(1., 104./max(height, 1.), 132./max(bounds.width(), 1.))
        self.height = min(110., height*self.scale)
        self.age = 0.

    def advance(self, dt, moving):
        # The seat moves at the display rate. Stagger skeleton updates across the
        # field and keep the premultiplied frame between passenger animation ticks.
        self.age += dt
        if self.age >= 1./16:
            self.rig.stool.turn(1, self.age, moving)
            self.rig.step(self.age, 1, 0., 0.)
            self.age = 0.

    def paint(self, p, at, racer, rank, controlled, near):
        tint = RED if racer.slow else BLUE if racer.boost else GOLD if controlled else WHITE
        p.save()
        p.translate(at.x, at.y)
        p.rotate(at.angle)
        if racer.speed > 2:
            p.setPen(Qt.NoPen)
            for i in range(3 if racer.boost else 2):
                y = -6-i*7
                trail = QColor(tint)
                trail.setAlpha(210-i*65)
                p.setBrush(trail)
                p.drawPolygon(_polygon((-10, y), (-128+i*22 if racer.boost else -57+i*12, y),
                                       (-12, y-3.4)))
        p.setBrush(tint)
        p.setPen(QPen(INK, 1.5))
        p.drawRoundedRect(QRectF(-16, 1, 32, 4), 2, 2)
        p.scale(self.scale, self.scale)
        p.rotate(-8 if racer.slow else 6 if racer.boost else 0)
        p.translate(-self.rig.stool.layout.ground)
        self.rig.paint(p)
        p.restore()

        # Numbers and the SP notification stay upright even on the ceiling.
        pt = _offset(at, self.height+16)
        p.save()
        p.translate(pt)
        if controlled:
            p.setPen(QPen(INK, 1.5))
            p.setBrush(tint)
            p.drawPolygon(_polygon((-30,-11), (34,-11), (28,11), (-36,11)))
            p.setPen(INK)
            p.setFont(_font(13))
            p.drawText(QRect(-34,-11,66,22), Qt.AlignCenter, f"#{rank}  " + ("F !" if near else "YOU"))
        else:
            p.setPen(QPen(tint, 1.2))
            p.setBrush(INK)
            p.drawPolygon(_polygon((-10,-9), (14,-9), (10,9), (-14,9)))
            p.setPen(tint)
            p.setFont(_font(12))
            p.drawText(QRect(-13,-10,26,20), Qt.AlignCenter, str(rank))
        p.restore()


def _banana(p, item, angle):
    p.save()
    p.translate(item.x, item.y)
    p.rotate(angle)
    p.setOpacity(min(1., item.life*4.))
    p.setPen(QPen(INK, 2.5))
    p.setBrush(GOLD)
    skin = QPainterPath(QPointF(-18, -4))
    skin.quadTo(-6, -1, -3, -18)
    skin.lineTo(-5, -24)
    skin.lineTo(1, -25)
    skin.cubicTo(2, -13, 10, -4, 18, -9)
    skin.quadTo(15, 2, 4, -5)
    skin.quadTo(4, 6, -4, 2)
    skin.lineTo(-4, -5)
    skin.quadTo(-14, 3, -18, -4)
    p.drawPath(skin)
    p.setPen(QPen(WHITE, 1.7))
    _line(p, -1, -15, 4, -9)
    p.restore()


def _snowball(p, ball):
    p.setPen(Qt.NoPen)
    for i in range(4, 0, -1):
        pt = QPointF(*ball.point(max(0., (ball.age-i*.012)/ball.duration)))
        p.setBrush(QColor(98, 212, 255, 190-35*i))
        p.drawEllipse(pt, 9-i, 9-i)
    p.setPen(QPen(QColor("#229fe5"), 2))
    p.setBrush(WHITE)
    p.drawEllipse(QPointF(ball.x, ball.y), 8, 8)


def _notice(p, pos, text, color, age):
    p.save()
    p.translate(pos)
    p.translate(0, -42.*age)
    p.setOpacity(min(1., max(0., (1.-age)*3.)))
    scale = 1.+.25*math.sin(min(1., age*4.)*math.pi)
    p.scale(scale, scale)
    p.shear(-.13, 0.)
    path = QPainterPath()
    path.addText(0., 0., _font(23), text)
    p.translate(-path.boundingRect().center().x(), 0.)
    p.setPen(QPen(QColor("#092842"), 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(color)
    p.drawPath(path)
    p.fillPath(path, color)
    p.restore()


class CourseView(QWidget):
    """One click-through surface per screen. Geometry is always in desktop units."""

    def __init__(self, area, race, riders):
        super().__init__(None, OVERLAY | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(area)
        self.setWindowTitle("圆凳竞赛 · 赛道")
        self.area, self.race, self.riders = area, race, riders
        self.dirty = QRegion()
        self.notices = []
        self.points = []
        self.rails = QPainterPath()
        track = race.track
        last = None
        for i in range(math.ceil(track.length/9.)+1):
            at = track.sample(min(track.length, 9.*i))
            pt = QPointF(at.x, at.y)
            if last is None or (last-pt).manhattanLength() > 24:
                self.rails.moveTo(pt)
            else:
                self.rails.lineTo(pt)
            last = pt
        self.arrows = [track.sample(d+offset) for d in track.turns for offset in (-22, 0, 22)]
        self.finish = track.sample(0)

    def refresh(self, points, notices):
        self.points, self.notices = points, notices
        dirty = QRegion()
        for point in points:
            # Both the label and the speed trail rotate around the wheel contact.
            dirty |= _box(point.x, point.y, 163)
        for item in self.race.bananas:
            dirty |= _box(item.x, item.y, 28)
        for ball in self.race.snowballs:
            dirty |= _box(ball.x, ball.y, 124)
        for pt, _, _, _ in notices:
            dirty |= _box(pt.x(), pt.y(), 110)
        dirty = dirty.intersected(self.area).translated(-self.area.topLeft())
        self.update(dirty.united(self.dirty))
        self.dirty = dirty

    def paintEvent(self, event):
        race = self.race
        with QPainter(self) as p:
            p.translate(-self.area.topLeft())
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            self._course(p)
            for item in race.bananas:
                _banana(p, item, race.track.sample(item.distance).angle)
            ranks = race.ranking()
            order = [i for i in reversed(ranks) if i != race.player]
            if race.player is not None:
                order.append(race.player)
            for i in order:
                if not self.points or race.racers[i].finish is not None:
                    continue
                at = self.points[i]
                if not self.area.intersects(_box(at.x, at.y, 163)):
                    continue
                self.riders[i].paint(p, at, race.racers[i], ranks.index(i)+1,
                                     race.player == i, race.player == i and race.near_turn(i))
            for ball in race.snowballs:
                _snowball(p, ball)
            for notice in self.notices:
                _notice(p, *notice)

    def _course(self, p):
        p.setPen(QPen(QColor(8, 16, 24, 190), 8))
        p.drawPath(self.rails)
        p.setPen(QPen(QColor("#f8cd4a"), 1.8))
        p.drawPath(self.rails)
        for at in self.arrows:
            p.save()
            p.translate(at.x, at.y)
            p.rotate(at.angle)
            p.setPen(QPen(INK, 1.5))
            p.setBrush(GOLD)
            p.drawPolygon(_polygon((-7,-8), (0,-8), (7,0), (0,8), (-7,8), (0,0)))
            p.restore()
        p.save()
        p.translate(self.finish.x, self.finish.y)
        p.rotate(self.finish.angle)
        p.fillRect(QRectF(-7,-68,14,78), INK)
        for j in range(12):
            p.fillRect(QRectF(-6+(j%2)*6, 8-j*6-6, 6, 6), WHITE)
        p.restore()


class AimView(QWidget):
    """Temporarily catch the launch click, including on an otherwise empty desktop."""
    clicked = Signal(QPointF)
    cancelled = Signal()

    def __init__(self, area):
        super().__init__(None, OVERLAY)
        self.setWindowTitle("圆凳竞赛 · 雪球瞄准")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setCursor(Qt.CrossCursor)
        self.setGeometry(area)
        self.area = area
        self.arc = QPolygonF()
        self.power = 0

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(event.globalPosition())
        elif event.button() == Qt.RightButton:
            self.cancelled.emit()
        event.accept()

    def refresh(self, arc):
        old = self.arc.boundingRect()
        self.arc = QPolygonF([QPointF(x, y) - self.area.topLeft() for x, y in arc])
        if arc:
            self.power = round(min(1., math.dist(arc[0], arc[-1])/THROW_RANGE)*100)
        self.update(old.united(self.arc.boundingRect()).adjusted(-200, -72, 200, 72).toAlignedRect())

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            # Fully transparent pixels don't receive mouse events on Windows.
            p.fillRect(self.rect(), QColor(4, 16, 34, 27))
            if self.arc.isEmpty():
                return
            p.setPen(QPen(INK, 3.5))
            p.drawPolyline(self.arc)
            p.setPen(QPen(BLUE, 1.8, Qt.DashLine))
            p.drawPolyline(self.arc)
            p.setPen(QPen(INK, 1.))
            p.setBrush(WHITE)
            for i in range(0, self.arc.size(), 3):
                p.drawEllipse(self.arc.at(i), 2.8, 2.8)
            if not QRectF(self.rect()).contains(self.arc.last()):
                return
            p.translate(self.arc.last())
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(BLUE, 2.))
            p.drawEllipse(QPointF(), 14., 14.)
            for _ in range(4):
                _line(p, 10, 0, 21, 0)
                p.rotate(90)
            y = 25 if self.arc.last().y() < 64 else -52
            width = 192
            x = min(max(-width/2, 3-self.arc.last().x()), self.width()-width-3-self.arc.last().x())
            box = QRectF(x, y, width, 24)
            p.fillRect(box, INK)
            p.fillRect(QRectF(x, y+23, self.power*width/100, 2), BLUE)
            p.setFont(_font(12))
            p.setPen(WHITE)
            p.drawText(box, Qt.AlignCenter, f"力度 {self.power}%   左键发射 · Q 取消")
