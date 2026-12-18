"""16:9 broadcast graphics. The preview, OBS window and desktop share one posed stage."""
from collections import deque
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QRadialGradient)

from deskpet.animation.portraits import portrait

WIDTH, HEIGHT = 1280, 720
CHAT_RECT = (928, 96, 312, 584)
BACKGROUNDS = {"green": "#00ff00", "blue": "#0000ff", "magenta": "#ff00ff"}
# Art-directed colours, separate from the texture atlas (which also contains props).
ACCENTS = {
    "尤里卡": "#fa627f", "凯尔希": "#159a80", "阿米娅": "#448ad9", "新约能天使": "#e34d59",
    "缪尔赛思": "#17a694", "塞雷娅": "#728493", "淬羽赫默": "#d28854", "霍尔海雅": "#8577cc",
    "塔露拉（友方）": "#c5545c", "万顷": "#669ede", "复奏": "#a68ace", "贝洛内（德米特里）": "#ab614c",
    "逻各斯": "#7568bd", "缄默德克萨斯": "#676bb0", "Mon3tr": "#08a79c", "异客": "#bc8855",
    "维什戴尔": "#ce4557", "左乐": "#427e8c", "电弧": "#5e97c7", "纯烬艾雅法拉": "#e483a4",
    "旅骨": "#c49a53", "丰川祥子": "#7591d2", "刻俄柏": "#d89032", "赫拉格": "#99724d",
    "予愿安洁莉娜": "#d88170", "莫菲丝": "#a779b5", "水灯心": "#3ca7cd", "余": "#db6a51",
    "提丰": "#7b74b9", "莫斯提马": "#567bd9", "星极": "#6276c9", "圣约送葬人": "#b89354",
    "蕾缪安": "#df80ac", "玛恩纳": "#c2973e", "棘刺": "#cc9239", "烛煌": "#de6648",
    "妮芙": "#ae76c7", "伊芙利特": "#ef8046", "荒芜拉普兰德": "#8778b7", "酒神": "#b74e72",
    "锏": "#667691", "白金": "#d18e68", "望": "#429387", "可露希尔": "#cd5b7b",
    "凛御银灰": "#527599", "圣聆初雪": "#7c83be",
    "牙仙": "#728dab", "37": "#46a0c4", "十四行诗": "#df8654", "大肥鱼": "#5caad9",
}
INK = "#363449"
WHITE = "#ffffff"
LEFT = Qt.AlignLeft | Qt.AlignVCenter
RIGHT = Qt.AlignRight | Qt.AlignVCenter
CENTER = Qt.AlignCenter
DIGITS = "Consolas"


def tint(colour, amount):
    c = QColor(colour)
    end = 255 if amount >= 0 else 0
    return QColor(*(round(v + (end-v)*abs(amount)) for v in c.getRgb()[:3]))


def stamp(seconds):
    t = max(0, int(seconds))
    return f"{t//3600:02d}:{t//60%60:02d}:{t%60:02d}"


def _font(size, bold=True, family="Microsoft YaHei UI"):
    font = QFont(family)
    font.setPixelSize(size)
    font.setBold(bold)
    font.setStyleStrategy(QFont.PreferAntialias | QFont.NoSubpixelAntialias)
    return font


def label(p, x, y, width, height, value, size, colour=INK, align=LEFT, *, bold=True, family=None):
    font = _font(size, bold, family or "Microsoft YaHei UI")
    p.setFont(font)
    p.setPen(QColor(colour))
    value = QFontMetricsF(font).elidedText(value, Qt.ElideRight, width)
    p.drawText(QRectF(x, y, width, height), align | Qt.TextSingleLine, value)


def box(p, x, y, w, h, radius, fill, edge=None, weight=1.):
    p.setBrush(QColor(fill))
    p.setPen(QPen(QColor(edge), weight) if edge else Qt.NoPen)
    p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)


def star(p, x, y, radius, fill, stroke=None):
    p.setBrush(QColor(fill))
    p.setPen(QPen(QColor(stroke), 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin) if stroke else Qt.NoPen)
    p.drawPolygon(QPolygonF([QPointF(x+radius*a, y+radius*b) for a, b in
                             ((0, -1), (.26, -.26), (.78, 0), (.26, .26),
                              (0, 1), (-.26, .26), (-.78, 0), (-.26, -.26))]))


def heart(p, x, y, unit, fill):
    p.setPen(Qt.NoPen)
    for i, bits in enumerate(("01100110", "11111111", "11111111", "01111110", "00111100", "00011000")):
        for j, bit in enumerate(bits):
            if bit == "1":
                p.fillRect(QRectF(x+(j-4)*unit, y+(i-3)*unit, unit+.2, unit+.2), QColor(fill))


def signal(p, x, y, colour):
    p.setPen(QPen(QColor(colour), 2.8, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    for r in (9, 15):
        for angle in (-43, 137):
            p.drawArc(QRectF(x-r, y-r, r*2, r*2), angle*16, 86*16)
    p.setBrush(QColor(colour))
    p.drawEllipse(QPointF(x, y), 3, 3)


def _emblem(p, x, y, scale, colour):
    """Little studio monitor with a pixel heart and two antennae."""
    p.save()
    p.translate(x, y)
    p.scale(scale, scale)
    p.setPen(QPen(QColor(colour), 3.5, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(-8, -20, 0, -12)
    p.drawLine(10, -21, 0, -12)
    p.drawLine(-17, 15, -20, 20)
    p.drawLine(17, 15, 20, 20)
    box(p, -24, -13, 48, 30, 6, Qt.transparent, colour, 3)
    heart(p, 0, 3, 2.8, colour)
    p.restore()


def _wallpaper(p, accent):
    gradient = QLinearGradient(0, 0, 640, HEIGHT)
    gradient.setColorAt(0, tint(accent, .73))
    gradient.setColorAt(.58, tint(accent, .59))
    gradient.setColorAt(1, tint(accent, .4))
    p.fillRect(0, 0, WIDTH, HEIGHT, gradient)
    glow = QRadialGradient(394, 390, 536)
    glow.setColorAt(0., QColor(255, 255, 255, 212))
    glow.setColorAt(1., QColor(255, 255, 255, 0))
    p.fillRect(0, 0, WIDTH, HEIGHT, glow)
    p.setPen(QPen(QColor(255, 255, 255, 72), 1.7))
    for x in range(5, WIDTH, 48):
        p.drawLine(x, 0, x, HEIGHT)
    for y in range(6, HEIGHT, 48):
        p.drawLine(0, y, WIDTH, y)
    p.save()
    p.setOpacity(.2)
    p.rotate(12)
    for row in range(-1, 7):
        for col in range(-1, 7):
            x, y = col*223 + 90*(row%2), row*144
            _emblem(p, x, y, 1.24, accent)
            label(p, x+42, y-18, 112, 40, "ON AIR", 25, accent, family=DIGITS)
            star(p, x+155, y-10, 10, accent)
    p.restore()
    for x, y, size in [(93, 192, 21), (119, 171, 9), (801, 459, 28), (767, 481, 10),
                       (566, 101, 14), (52, 485, 18), (592, 552, 17), (823, 142, 12)]:
        star(p, x, y, size, "#ffcf56", WHITE)
    # The floor's radial rings keep the camera still even during a large gesture.
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 150), 3))
    for h in (49, 65):
        p.drawEllipse(QPointF(454, 544), h*6.3, h)


def _shadow(p, x, y, w, h, radius, accent):
    colour = tint(accent, -.52)
    for pad, alpha in ((8, 6), (5, 10), (2, 14), (0, 18)):
        colour.setAlpha(alpha)
        box(p, x-pad, y-pad+6, w+2*pad, h+2*pad, radius+pad, colour)


def _tab(p, x, y, w, h, accent):
    _shadow(p, x, y, w, h, 14, accent)
    box(p, x, y, w, h, 14, "#fffdfd")
    bar = tint(accent, -.32) if QColor(accent).lightnessF() > .75 else QColor(accent)
    box(p, x, y, w, 42, 13, bar)
    p.fillRect(x, y+25, w, 17, bar)
    for i in range(16):
        for j in range(5):
            if (i+j)%2:
                s = min(7, 1+i*.62)
                p.fillRect(QRectF(x+w-228+i*8, y+4+j*7, s, s), QColor(255, 255, 255, 60))


def _speaker(p, x, y, level, colour):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(colour))
    p.drawPolygon(QPolygonF([QPointF(x+a, y+b) for a, b in
                             ((-11, -4), (-6, -4), (2, -10), (2, 10), (-6, 4), (-11, 4))]))
    p.setPen(QPen(QColor(colour), 2, Qt.SolidLine, Qt.RoundCap))
    for r in (8, 13, 18)[:1+int(min(1., level)*2.99)]:
        p.drawArc(QRectF(x-r, y-r, 2*r, 2*r), -35*16, 70*16)


class BroadcastScene:
    """The OBS canvas has no settings widgets, desktop pixels or camera buffers."""

    def __init__(self, stage, role, outfit="", *, paired=False):
        self.stage, self.role, self.paired = stage, role, paired
        self.accent = ACCENTS.get(role, "#5c95c8")
        self.background = "theme"
        self.reserve_chat = False
        self.title = ""
        self.caption = ""
        self.source = "idle"
        self.elapsed = self.level = 0.
        self._latest = self._pending = None
        self._since = 0.
        self._contact = None
        self._contact_until = 0.
        self.activity = deque(maxlen=4)
        self._art = self._key = None
        self.cast = [("凯尔希", portrait("凯尔希"))] if paired else []
        self.cast.append((role, portrait(role, outfit)))
        self.height = max(pet.rig.standing_height for pet in self.stage.pets)
        # Frame once in neutral pose, never zoom in response to hair, hands or a prop.
        self.bounds = QRectF()
        for pet in stage.pets:
            self.bounds = self.bounds.united(pet.basis().mapRect(pet.rig.paint_rect()).translated(pet.root))

    def advance(self, dt, frame):
        self.stage.advance(dt, frame)
        self.elapsed += dt
        self.level = max(0., min(1., frame.mouth)) if frame and frame.tracked else 0.
        name = self.stage.action
        if name in ("high_five", "pat"):
            if self.stage.contact_confirmed:
                # A tap may last just one frame. Keep its response legible.
                self._contact, self._contact_until = name, self.elapsed + .75
            else:
                name = "idle"
        elif name == "idle" and frame and frame.tracked:
            if frame.left and frame.right and max(frame.left.y, frame.right.y) < -.2:
                name = "cheer"
            elif any(hand and hand.y < -.25 for hand in (frame.right, frame.left)):
                name = "lift"
            elif abs(frame.tilt) > 7.:
                name = "tilt"
            elif frame.smile > .55:
                name = "smile"
        if name != self._pending:
            self._pending, self._since = name, self.elapsed
        if name != self._latest and (self.stage.contact_confirmed or self.elapsed-self._since >= .15):
            self._latest = name
            if name != "idle" and (not self.activity or self.activity[0][1] != name or
                                   self.elapsed-self.activity[0][0] >= 4.):
                self.activity.appendleft((self.elapsed, name))

    def _base(self):
        key = self.accent, self.reserve_chat
        if self._key == key:
            return self._art
        image = QImage(WIDTH, HEIGHT, QImage.Format_RGB32)
        p = QPainter(image)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            _wallpaper(p, self.accent)
            _tab(p, 912, 24, 344, 672, self.accent)
            box(p, 932, 39, 20, 12, 6, WHITE)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(WHITE))
            p.drawPolygon(QPolygonF([QPointF(936, 48), QPointF(936, 55), QPointF(944, 48)]))
            label(p, 963, 26, 242, 38, "COMMENTS" if self.reserve_chat else "CHANNEL", 24, WHITE, family=DIGITS)
            for i in range(3):
                box(p, 1199+i*15, 42, 7, 7, 3.5, WHITE)
            _tab(p, 24, 591, 864, 105, self.accent)
            signal(p, 54, 612, WHITE)
            label(p, 82, 591, 240, 42, "LIVE STREAM", 23, WHITE, family=DIGITS)
            p.setPen(QPen(QColor(WHITE), 2))
            p.drawLine(794, 620, 809, 620)
            p.setBrush(Qt.NoBrush)
            p.drawRect(823, 605, 15, 15)
            p.drawLine(853, 605, 868, 620)
            p.drawLine(853, 620, 868, 605)
        finally:
            p.end()
        self._key, self._art = key, image
        return image

    def _sidebar(self, p, dark):
        if self.reserve_chat:
            return
        accent = self.accent
        label(p, 936, 80, 294, 36, self.title or f"{self.role}的直播间", 20, dark)
        for i, (name, pix) in enumerate(self.cast):
            y = 125 + 82*i
            box(p, 936, y, 294, 70, 12, tint(accent, .9))
            p.save()
            clip = QPainterPath()
            clip.addEllipse(QRectF(945, y+7, 56, 56))
            p.setClipPath(clip)
            p.fillRect(945, y+7, 56, 56, tint(accent, .71))
            p.drawPixmap(QRectF(945, y+7, 56, 56), pix, QRectF(pix.rect()))
            p.restore()
            label(p, 1016, y+4, 201, 35, name, 21)
            role = ("动捕主控" if not i else "互动搭档") if self.paired else "本场主播"
            label(p, 1016, y+37, 194, 23, role, 15, dark, bold=False)
        top = 134+82*len(self.cast)
        p.setPen(QPen(tint(accent, .72), 1.5, Qt.DashLine))
        p.drawLine(936, top, 1230, top)
        label(p, 936, top+13, 285, 32, "动作动态", 17, dark)
        actions = {"wave": "挥了挥手", "high_five": "击掌！", "pat": "摸摸头", "sniff": "闻了闻手腕", "cheer": "举起了双手",
                   "lift": "抬起了手", "tilt": "歪了歪头", "smile": "露出微笑"}
        if not self.activity:
            label(p, 936, top+54, 281, 40, "等待第一个动作…", 17, "#837d8d", bold=False)
        for i, (at, action) in enumerate(self.activity):
            y = top+54+i*51
            heart(p, 948, y+19, 2.5, accent if not i else tint(accent, .58))
            label(p, 973, y, 167, 38, actions.get(action, "打招呼"), 18, bold=False)
            label(p, 1136, y, 92, 38, stamp(at), 16, "#756f80", RIGHT, family=DIGITS)
        _emblem(p, 1084, 613, 1.48, tint(accent, .7))
        label(p, 946, 646, 276, 24, "D E S K P E T   T V", 15, tint(accent, .24), CENTER, family=DIGITS)

    def _bubble(self, p, dark):
        accent = self.accent
        x, y, w, h = (552, 230, 310, 146)
        _shadow(p, x, y, w, h, 20, accent)
        box(p, x, y, w, h, 20, WHITE)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(WHITE))
        p.drawPolygon(QPolygonF([QPointF(x+1, y+66), QPointF(x-30, y+66), QPointF(x+1, y+93)]))
        p.save()
        p.translate(x+12, y-17)
        p.rotate(-5)
        nick = "U-Official" if self.role == "尤里卡" else self.role
        font = _font(27, True, DIGITS if nick == "U-Official" else "Microsoft YaHei UI")
        path = QPainterPath()
        path.addText(0, 25, font, QFontMetricsF(font).elidedText(nick, Qt.ElideRight, 225))
        p.setPen(QPen(QColor(WHITE), 9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.setPen(QPen(QColor(dark), 3.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.fillPath(path, tint(accent, .44))
        p.restore()
        heart(p, x+w-33, y+2, 4.5, accent)
        text = self.caption or "欢迎来到我的直播间！"
        font = _font(22)
        metrics = QFontMetricsF(font)
        lines = [text]
        if metrics.horizontalAdvance(text) > 264:
            cut = max(i for i in range(len(text)) if metrics.horizontalAdvance(text[:i]) <= 264)
            lines = [text[:cut], text[cut:]]
        for i, line in enumerate(lines):
            label(p, x+24, y+(30 if len(lines) > 1 else 46)+i*34, 264, 36, line, 22)
        _speaker(p, x+w-103, y+h-25, self.level, accent)
        label(p, x+w-76, y+h-39, 74, 27, "VOICE", 19, dark, family=DIGITS)

    def paint_stage(self, p, area, *, floor=True):
        factor = min(area.width()/max(self.bounds.width()*1.08, self.height*(2.08 if self.paired else 1.)),
                     area.height()/max(self.height, -self.bounds.top(), 1.))
        cx = area.center().x()
        if not self.paired:
            cx -= self.bounds.center().x()*factor
        p.save()
        p.translate(cx, area.bottom())
        p.scale(factor, factor)
        if floor:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(73, 39, 61, 39))
            for pet in self.stage.pets:
                p.drawEllipse(QPointF(pet.root.x(), 0), self.height*.32, self.height*.041)
        self.stage.paint(p)
        p.restore()

    def paint(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        if self.background in BACKGROUNDS:
            p.fillRect(0, 0, WIDTH, HEIGHT, QColor(BACKGROUNDS[self.background]))
            self.paint_stage(p, QRectF(42, 47, 1196, 619), floor=False)
            return
        accent = self.accent
        dark = tint(accent, -.38)
        p.drawImage(0, 0, self._base())
        box(p, 24, 24, 172, 50, 14, "#41384b", WHITE, 3)
        signal(p, 52, 49, accent)
        status = {"camera": "ON AIR", "demo": "DEMO", "idle": "PREVIEW"}
        label(p, 78, 26, 110, 46, status[self.source], 23, WHITE, CENTER, family=DIGITS)
        box(p, 624, 24, 264, 50, 14, "#eeffffff")
        _emblem(p, 655, 49, .7, accent)
        label(p, 686, 24, 178, 50, "隔空互动" if self.paired else "小人开播", 21, dark)
        heart(p, 856, 49, 3.5, accent)
        if self.paired:
            self.paint_stage(p, QRectF(37, 116, 838, 437))
            action = self._contact if self.elapsed < self._contact_until else self.stage.action
            if action == "wave" or self.elapsed < self._contact_until:
                phrase = {"high_five": "击掌！", "pat": "摸摸头", "wave": "嗨，你好呀！"}[action]
                box(p, 350, 70, 211, 47, 22, WHITE, tint(accent, .25), 2)
                label(p, 350, 70, 211, 47, self.caption or phrase, 21, dark, CENTER)
        else:
            self.paint_stage(p, QRectF(43, 85, 493, 472))
            self._bubble(p, dark)
        self._sidebar(p, dark)
        # Transport strip is pure illustration. It reports session time, never OBS state.
        p.setBrush(QColor(accent))
        p.setPen(Qt.NoPen)
        for x in (47, 64):
            p.drawPolygon(QPolygonF([QPointF(x, 653), QPointF(x+17, 665), QPointF(x, 677)]))
        banner = "  ×  ".join(name for name, _ in self.cast)
        if self.reserve_chat:
            banner = self.title or f"{self.role}的直播间"
        elif not self.paired:
            banner += "   /   小人开播"
        label(p, 100, 635, 482, 58, banner, 24)
        for i in range(20):
            h = 3+round((5+self.level*22)*abs(math.sin(i*.75+self.elapsed*4)))
            box(p, 597+i*6, 665-h/2, 3, h, 1.5, tint(accent, .12))
        box(p, 740, 645, 130, 39, 19, dark)
        label(p, 740, 645, 130, 39, stamp(self.elapsed), 22, WHITE, CENTER, family=DIGITS)
