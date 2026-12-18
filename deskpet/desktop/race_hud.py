"""A compact race director's board. The controller owns focus and the race clock."""
from functools import lru_cache
import math
import sys
from time import perf_counter

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from deskpet.desktop.race_model import LAPS


_WIDTH = 480
_GRID = 88
_ROW = 32
_FOOT = 106
_GOLD = "#ffd05a"
_BLUE = "#72deff"
_WHITE = "#f5f8fc"
_MUTED = "#afbecf"
_DARK = "#121824"
_RED = "#ff897b"
_LEFT = Qt.AlignLeft | Qt.AlignVCenter
_RIGHT = Qt.AlignRight | Qt.AlignVCenter


@lru_cache(maxsize=48)
def _font(size, digits, bold):
    font = QFont()
    if digits:
        font.setFamilies(["Bahnschrift", "Avenir Next", "DejaVu Sans"])
        font.setFeature(QFont.Tag("tnum"), 1)
    else:
        font.setFamilies(["Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC"])
    font.setBold(bold)
    font.setPixelSize(size)
    return font


def _label(p, x, y, width, text, size, color=_WHITE, *, align=_LEFT, bold=True, digits=False, elide=False):
    p.setFont(_font(size, digits, bold))
    p.setPen(QColor(color))
    if elide:
        text = p.fontMetrics().elidedText(text, Qt.ElideRight, width)
    p.drawText(QRectF(x, y-size, width, 2*size), align, text)


def _poly(p, points, fill):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(fill) if isinstance(fill, str) else fill)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


def _stripe(p, x, y, width, height, cut, fill):
    _poly(p, ((x+cut, y), (x+width, y), (x+width-cut, y+height), (x, y+height)), fill)


def _fade(x1, x2, left, right):
    gradient = QLinearGradient(x1, 0, x2, 0)
    gradient.setColorAt(0, QColor(left))
    gradient.setColorAt(1, QColor(right))
    return gradient


def _time(seconds):
    centis = max(0, round(seconds * 100))
    return f"{centis//6000:02}:{centis//100%60:02}.{centis%100:02}"


def _key(p, x, y, key, text, color=_WHITE, *, lit=False):
    width = 23 if len(key) == 1 else 36
    if lit:
        _stripe(p, x-6, y-14, 102, 28, 9, _GOLD)
        color = _DARK
    p.setPen(QPen(QColor(color), 1))
    p.setBrush(QColor(255, 255, 255, 16))
    p.drawRoundedRect(QRectF(x+.5, y-9.5, width-1, 19), 3, 3)
    _label(p, x, y, width, key, 13, color, align=Qt.AlignCenter)
    if text:
        _label(p, x+width+6, y, _WIDTH-x-width-10, text, 13, color)


def _flag(p):
    """A swept checkered pennant with three contrasting speed streaks."""
    p.save()
    p.translate(32, 14)
    p.shear(-.29, 0)
    for i in range(4):
        for j in range(5):
            if (i+j) % 2 == 0:
                p.fillRect(j*7, i*7, 7, 7, QColor(_DARK))
    for n in range(3):
        p.fillRect(-6-n*3, 9+n*7, 5+n*3, 3, QColor(_DARK))
    p.restore()


def _trophy(p, x, y):
    p.save()
    p.translate(x, y)
    p.setPen(QPen(QColor(_GOLD), 3))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(-17, -10, 34, 16, 7, 7)
    _poly(p, ((-12, -14), (12, -14), (10, 1), (2, 9), (2, 13), (9, 15),
              (9, 17), (-9, 17), (-9, 15), (-2, 13), (-2, 9), (-10, 1)), _GOLD)
    _poly(p, ((0, -11), (2, -7), (7, -6), (3, -3), (4, 2), (0, 0),
              (-4, 2), (-3, -3), (-7, -6), (-2, -7)), _DARK)
    p.restore()


def _items(p, y, snow, peel):
    """A snowflake and peeled banana double as cooldown indicators."""
    _key(p, 193, y, "Q", "", _MUTED if snow else _WHITE)
    _key(p, 339, y, "E", "", _MUTED if peel else _WHITE)
    p.save()
    p.translate(233, y)
    p.setPen(QPen(QColor(_MUTED if snow else _BLUE), 1.6, Qt.SolidLine, Qt.RoundCap))
    for _ in range(6):
        p.drawLine(0, 0, 0, -9)
        p.drawLine(-3, -7, 0, -4)
        p.drawLine(3, -7, 0, -4)
        p.rotate(60)
    p.restore()
    skin = QPainterPath(QPointF(376, y-9))
    skin.lineTo(380, y-9)
    skin.quadTo(381, y+1, 389, y)
    skin.quadTo(389, y+6, 381, y+3)
    skin.quadTo(383, y+8, 376, y+8)
    skin.lineTo(376, y+3)
    skin.quadTo(367, y+7, 368, y+1)
    skin.quadTo(378, y+1, 376, y-9)
    p.fillPath(skin, QColor(_MUTED if peel else _GOLD))
    _label(p, 248, y, 83, f"雪球 {max(.1, snow):.1f}s" if snow else "瞄准雪球", 13,
           _MUTED if snow else _WHITE)
    _label(p, 394, y, 81, f"香蕉皮 {max(.1, peel):.1f}s" if peel else "放香蕉皮", 13,
           _MUTED if peel else _WHITE)


class RaceHud(QWidget):
    """中央排名、计时与驾驶提示。按画面上显示的名次接管，避免超车时点错人。"""

    takeOver = Signal(int)

    def __init__(self, race):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.NoDropShadowWindowHint)
        self.setWindowTitle("圆凳竞赛")
        self.setAttribute(Qt.WA_TranslucentBackground)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.race = race
        self.aiming = False
        self._order = tuple(race.ranking())
        self._pressed = self._hover = None
        self._next_update = 0.
        self._last_state = None
        self._plate_key = self._backdrop = None
        self.resize(self.sizeHint())

    def sizeHint(self):
        return QSize(_WIDTH, _GRID + _ROW*len(self.race.racers) + _FOOT)

    def fit(self, area: QRect):
        """Keep the board clear of the perimeter and on just one display."""
        width = max(1, area.width()-min(240, area.width()//3))
        height = max(1, area.height()-min(240, area.height()//2))
        base = self.sizeHint()
        size = base.scaled(base.boundedTo(QSize(width, height)), Qt.KeepAspectRatio)
        rect = QRect(area.topLeft(), size.expandedTo(QSize(1, 1)))
        # QRect.center() rounds toward zero, which offsets negative virtual origins.
        rect.moveTo(area.x()+(area.width()-rect.width())//2, area.y()+(area.height()-rect.height())//2)
        if rect != self.geometry():
            self.setGeometry(rect)

    def refresh(self, aiming=False):
        """Decouple the scoreboard from a potentially 120 Hz simulation clock."""
        now = perf_counter()
        race = self.race
        # Timing the F input is more sensitive than ordinary speed/gap readouts.
        driver = race.racers[race.player] if race.player is not None else None
        state = (aiming, race.done, race.player, math.ceil(race.countdown), race.go_time > 0,
                 driver and driver.sp, driver and race.near_turn(race.player))
        if state == self._last_state and (race.done or now < self._next_update):
            return
        if aiming or race.done:
            self._pressed = None
            if self._hover is not None:
                self._hover = None
                self.unsetCursor()
        self.aiming = aiming
        self._last_state = state
        self._next_update = now + 1/24
        self.update()

    def _row_at(self, pos):
        if self.aiming or self.race.done or not self.rect().contains(pos.toPoint()):
            return None
        y = pos.y()*self.sizeHint().height()/self.height()
        row = math.floor((y-_GRID)/_ROW)
        if 0 <= row < len(self._order) and self.race.racers[self._order[row]].finish is None:
            return row
        return None

    def mouseMoveEvent(self, event):
        row = self._row_at(event.position())
        if row != self._hover:
            self._hover = row
            self.setCursor(Qt.PointingHandCursor if row is not None else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.unsetCursor()
        self.update()

    def mousePressEvent(self, event):
        row = self._row_at(event.position())
        if event.button() == Qt.LeftButton and row is not None:
            self._pressed = row, self._order[row]

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed is not None:
            row, index = self._pressed
            self._pressed = None
            if row == self._row_at(event.position()):
                self.takeOver.emit(index)

    def _plate(self, size):
        """Cache the field and lettering. Only a pass, takeover or resize moves names."""
        pixels = self.size()*self.devicePixelRatioF()
        key = pixels, self._order, self.race.player, self.race.done
        if self._plate_key == key:
            return self._backdrop
        image = QImage(pixels, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.Antialiasing)
        p.setWindow(0, 0, _WIDTH, size.height())
        h = size.height()
        y = h-_FOOT
        _poly(p, ((1, 14), (14, 1), (479, 1), (479, h-15), (465, h-1), (1, h-1)),
              _fade(0, 480, "#ec141b28", "#f00a0f18"))
        p.fillRect(1, 58, 478, 29, QColor("#28313f"))
        for j in range(1, len(self.race.racers), 2):
            p.fillRect(1, _GRID+j*_ROW, 478, _ROW, QColor("#10ffffff"))
        p.fillRect(1, y+1, 478, _FOOT-33, QColor("#181f2c"))
        p.fillRect(1, y+1, 478, 1, QColor("#506070"))
        p.fillRect(1, y+41, 478, 1, QColor("#2d3847"))
        p.fillRect(14, 1, 465, 2, QColor(_GOLD))
        for row in range(4):
            for col in range(6):
                if (row+col) % 2:
                    _stripe(p, 366+col*16-row*6, 3+row*13, 22, 13, 6, "#08ffffff")
        _poly(p, ((1, 14), (14, 1), (213, 1), (187, 56), (1, 56)), _fade(0, 195, "#ffdc77", "#f9b537"))
        for j in range(3):
            _stripe(p, 191+j*8, 3, 30, 53, 25, ("#ffe077", "#c39139", "#856632")[j])
        _flag(p)
        p.save()
        p.shear(-.13, 0)
        _label(p, 80, 23, 114, "圆凳竞赛", 23, _DARK)
        p.restore()
        _label(p, 79, 44, 110, "STOOL  GRAND  PRIX", 10, _DARK, digits=True)
        for x, w, text in ((9, 49, "名次"), (67, 144, "参赛干员"), (230, 60, "速度"),
                           (307, 49, "圈数"), (366, 96, "与头名差距")):
            align = _LEFT if x == 67 else _RIGHT if x == 366 else Qt.AlignCenter
            _label(p, x, 73, w, text, 12, _MUTED, align=align)
        for j in range(3):
            _stripe(p, 436+8*j, h-7, 10, 6, 4, _GOLD)
        self._names(p)
        if not self.race.done:
            _key(p, 18, y+88, "Tab", "接管 / 换人", _MUTED)
            _key(p, 193, y+88, "T", "AI 托管", _MUTED)
            _key(p, 385, y+88, "Esc", "退出", _MUTED)
        p.end()
        self._plate_key, self._backdrop = key, image
        return image

    def _header(self, p, racer):
        race = self.race
        if race.countdown or race.go_time > 0:
            lights = min(3, math.ceil(race.countdown))
            color = _RED if lights else "#6dffb3"
            for i in range(3):
                x = 266+i*34
                p.setPen(Qt.NoPen)
                active = not lights or i < lights
                p.setBrush(QColor("#3a"+color[1:]) if active else QColor("#101522"))
                p.drawEllipse(QPointF(x, 30), 14, 14)
                p.setBrush(QColor(color if active else "#313c4d"))
                p.drawEllipse(QPointF(x, 30), 10, 10)
            _label(p, 363, 30, 97, str(lights) if lights else "GO!", 39, color,
                   align=Qt.AlignCenter, digits=True)
            return
        if race.done:
            _label(p, 244, 30, 90, "最终成绩", 16, _GOLD)
        else:
            lap = min(LAPS, 1+int(racer.distance / race.track.length))
            _label(p, 237, 31, 35, "LAP", 13, _MUTED, digits=True)
            _label(p, 274, 29, 28, str(lap), 32, _WHITE, digits=True)
            _label(p, 298, 32, 42, f"/ {LAPS}", 17, _MUTED, digits=True)
            progress = max(0., racer.distance / race.track.length)
            fraction = 1. if progress >= LAPS else progress % 1
            p.fillRect(QRectF(1, 56, 478*fraction, 2), QColor(_BLUE))
        clock = race.racers[self._order[0]].finish if race.done else None
        _label(p, 330, 30, 132, _time(clock if clock is not None else race.elapsed), 27, _GOLD,
               digits=True, align=_RIGHT)

    def _names(self, p):
        race = self.race
        for pos, idx in enumerate(self._order):
            racer = race.racers[idx]
            y = _GRID + _ROW*pos + _ROW//2
            player = idx == race.player
            if player:
                p.fillRect(1, y-16, 478, 32, _fade(1, 480, "#155075", "#13273c"))
                p.fillRect(1, y-16, 3, 32, QColor(_BLUE))
            if pos < 3:
                _stripe(p, 15, y-11, 38, 22, 6, (_GOLD, "#c0cedc", "#ecaa83")[pos])
            _label(p, 14, y, 40, f"{pos+1:02}", 17, _DARK if pos < 3 else _MUTED,
                   digits=True, align=Qt.AlignCenter)
            _label(p, 67, y, 119, racer.name, 15, _BLUE if player else _WHITE, elide=True)
            if player:
                _stripe(p, 185, y-9, 30, 18, 6, _BLUE)
            _label(p, 186, y, 28, "你" if player else "AI", 12, _DARK if player else _MUTED,
                   digits=not player, align=Qt.AlignCenter)

    def _standings(self, p):
        race = self.race
        for pos, idx in enumerate(self._order):
            racer = race.racers[idx]
            y = _GRID + _ROW*pos + _ROW//2
            if pos == self._hover:
                p.fillRect(1, y-16, 478, 32, QColor("#25ffffff"))
            if racer.finish is not None:
                status, color = "完赛", _GOLD
            elif race.done:
                status, color = "未完赛", _MUTED
            elif racer.slow:
                status, color = "减速", _RED
            elif racer.boost:
                status, color = "加速", _BLUE
            else:
                status, color = f"{round(racer.speed/race.max_speed*100)}%", _MUTED
            _label(p, 225, y, 70, status, 14, color, align=Qt.AlignCenter, digits=status.endswith("%"))
            lap = min(LAPS, 1+int(racer.distance/race.track.length))
            _label(p, 306, y, 52, f"{lap} / {LAPS}", 15, align=Qt.AlignCenter, digits=True)
            if pos == 0:
                if racer.finish is not None:
                    _label(p, 364, y, 98, _time(racer.finish), 16, _GOLD, align=_RIGHT, digits=True)
                else:
                    _label(p, 364, y, 98, "领跑" if not race.countdown else "—", 13, _GOLD, align=_RIGHT)
            else:
                gap = max(0., race.gap(idx))
                text = f"+{gap:.2f} s" if not race.countdown else "—"
                _label(p, 364, y, 98, text, 16, _BLUE if race.player == idx else _WHITE,
                       align=_RIGHT, digits=True)

    def _driver(self, p, y, index, racer):
        if self.race.player is None:
            _label(p, 18, y+21, 145, "全员 AI 驾驶", 16, _GOLD)
            _label(p, 142, y+21, 320, "点击选手或按 Tab 接管", 14, _WHITE, align=_RIGHT)
        elif racer.finish is not None:
            _label(p, 18, y+21, 170, "已冲线", 16, _GOLD)
            _label(p, 142, y+21, 320, _time(racer.finish), 19, _WHITE, align=_RIGHT, digits=True)
        else:
            full = racer.sp >= 100
            color = _GOLD if full else _BLUE
            _poly(p, ((26, y+10), (19, y+23), (25, y+23), (23, y+34),
                      (35, y+18), (29, y+18), (33, y+10)), color)
            _label(p, 42, y+22, 70, f"SP {int(racer.sp):02}", 16, color, digits=True)
            for j in range(10):
                t = min(1., max(0., racer.sp/10-j))
                _stripe(p, 106+j*11, y+15, 14, 13, 5, "#38475b")
                if t > 0:
                    _stripe(p, 106+j*11, y+15, 5+9*t, 13, 5, color)
            ready = not full and self.race.near_turn(index)
            eta = self.race.next_turn(index)
            cue = "过弯充能" if not 0 < eta < 2 or full else f"过弯 {eta:.1f}s"
            _key(p, 237, y+21, "F", "立即按下" if ready else cue, _MUTED if full else _WHITE, lit=ready)
            if 0 < eta < 2 and not ready and not full:
                p.fillRect(QRectF(237, y+34, 90*(1-eta/2), 2), QColor(_GOLD))
            _key(p, 370, y+21, "R", "立即加速" if full else "满能加速", _MUTED, lit=full)

    def _footer(self, p, index, racer):
        y = self.sizeHint().height()-_FOOT
        if self.race.done:
            p.fillRect(1, y+2, 478, 47, _fade(1, 479, "#624621", "#27212a"))
            _trophy(p, 40, y+25)
            _label(p, 77, y+26, 52, "冠军", 16, _GOLD)
            _label(p, 130, y+26, 330, self.race.racers[self._order[0]].name, 22, elide=True)
            p.fillRect(1, y+49, 478, 41, QColor(_DARK))
            _key(p, 20, y+75, "回车", "再来一场", _GOLD)
            _key(p, 391, y+75, "Esc", "退出")
            return
        self._driver(p, y, index, racer)
        p.save()
        if self.race.player is None or racer.finish is not None:
            p.setOpacity(.5)
        _key(p, 18, y+60, "W/D", "加速")
        _key(p, 106, y+60, "A/S", "刹车")
        if self.aiming:
            _key(p, 193, y+60, "Q", "取消瞄准", _BLUE)
            _label(p, 285, y+60, 177, "移动调力 · 左键发射", 13, _BLUE, align=_RIGHT)
        else:
            _items(p, y+60, racer.snow_cd, racer.banana_cd)
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            size = self.sizeHint()
            p.setRenderHint(QPainter.Antialiasing)
            p.setWindow(0, 0, _WIDTH, size.height())
            self._order = tuple(self.race.ranking())
            p.drawImage(QRectF(0, 0, _WIDTH, size.height()), self._plate(size))
            index = self._order[0] if self.race.player is None else self.race.player
            racer = self.race.racers[index]
            self._header(p, racer)
            self._standings(p)
            self._footer(p, index, racer)
        finally:
            p.end()
