"""A local framing aid. Draw only observed camera landmarks, never stage IK."""

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton


MINT = "#73ead5"
BLUE = "#80baff"
AMBER = "#ffca73"
WHITE = "#eef9ff"
MARGIN = .07
FINGERS = ((0, 1, 2, 3, 4), (0, 5, 6, 7, 8), (5, 9, 10, 11, 12),
           (9, 13, 14, 15, 16), (13, 17, 18, 19, 20), (17, 0))


def _near_edge(point):
    x, y = point
    return min(x, y, 1.-x, 1.-y) < MARGIN


def _guide(outline):
    if not outline:
        return "等待关键点", WHITE
    a, b = outline.body[11:13]
    if a and b:
        mid = (a[0]+b[0])/2
        if mid < .35 or mid > .65:
            return ("向画面右侧移一点" if mid < .35 else "向画面左侧移一点"), AMBER
    else:
        return "请让双肩入镜", AMBER
    hands = [hand for hand in outline.hands if any(hand)]
    if any(not hand[i] or _near_edge(hand[i]) for hand in hands for i in (0, 8, 12, 16, 20)):
        return "手指靠近边缘，往里收", AMBER
    if not hands:
        if any(p and _near_edge(p) for p in outline.body[15:17]):
            return "手腕靠近边缘，往里收", AMBER
        return "双肩入镜，请抬手", WHITE
    return "双肩和手部已入镜", MINT


class OutlineView(QAbstractButton):
    """Clickable inset on the operator preview only. Keep the true sensor aspect."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("放大或收起人体描线")
        self.setToolTip("点击放大或收起。橙色表示靠近画面边缘。仅自己可见。")
        self.landmarks = None
        self.toggled.connect(self._place)
        parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self._place()
        return False

    def _place(self):
        bounds = self.parentWidget().rect()
        if self.isChecked():
            self.setGeometry(bounds)
        else:
            w = max(188, min(320, round(.27*bounds.width())))
            h = min(bounds.height()-16, round((w-16)/self.aspect)+64)
            self.setGeometry(bounds.width()-w-9, bounds.height()-h-8, w, h)

    @property
    def aspect(self):
        return self.landmarks.aspect if self.landmarks else 4./3.

    def set_outline(self, outline):
        self.landmarks = outline
        self._place()
        self.update()

    def sensor_rect(self):
        box = QRectF(self.rect()).adjusted(8., 32., -8., -32.)
        width = min(box.width(), box.height()*self.aspect)
        rect = QRectF(0., 0., width, width/self.aspect)
        rect.moveCenter(box.center())
        return rect

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor("#152630"))
            p.setPen(QPen(QColor(MINT if self.hasFocus() else "#476376"), 1.))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10., 10.)
            font = self.font()
            font.setPixelSize(14 if self.isChecked() else 12)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(WHITE))
            line = QRectF(13., 0., self.width()-26., 32.)
            p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, "人体描线")
            p.setPen(QColor(MINT))
            p.drawText(line, Qt.AlignRight | Qt.AlignVCenter, "收起 ↙" if self.isChecked() else "放大 ↗")
            hint, colour = _guide(self.landmarks)
            p.setPen(QColor(colour))
            p.drawText(line.translated(0, self.height()-32), Qt.AlignCenter, hint)
            self._draw_sensor(p, self.sensor_rect())

    def _draw_sensor(self, p, rect):
        p.fillRect(rect, QColor("#0a171f"))
        p.setClipRect(rect)
        p.setPen(QPen(QColor("#213746"), 1.))
        for fraction in (.25, .5, .75):
            x = rect.left()+fraction*rect.width()
            y = rect.top()+fraction*rect.height()
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        dx, dy = rect.width()*MARGIN, rect.height()*MARGIN
        p.setPen(QPen(QColor("#466277"), 1., Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(rect.adjusted(dx, dy, -dx, -dy))
        data = self.landmarks
        if not data:
            return
        scale = max(.85, min(2.2, rect.height()/165.))

        def pos(pt):
            return QPointF(rect.left()+pt[0]*rect.width(), rect.top()+pt[1]*rect.height())

        def chain(points, ids, colour, width):
            p.setPen(QPen(QColor(colour), width*scale, Qt.SolidLine, Qt.RoundCap))
            for i, j in zip(ids, ids[1:]):
                if points[i] and points[j]:
                    p.drawLine(pos(points[i]), pos(points[j]))

        def dot(point, radius, colour):
            if point:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(AMBER if _near_edge(point) else colour))
                p.drawEllipse(pos(point), radius*scale, radius*scale)

        body = data.body
        if body[2] and body[5]:
            a, b = pos(body[2]), pos(body[5])
            eye_span = math.hypot((b-a).x(), (b-a).y())
            if 1. < eye_span < .35*rect.width():
                p.setPen(QPen(QColor(BLUE), 1.5*scale))
                p.setBrush(QColor("#1b374b"))
                p.drawEllipse((a+b)*.5, eye_span*1.16, eye_span*1.48)
        for i in (0, 2, 5, 7, 8):
            dot(body[i], 1.5, WHITE)
        chain(body, (11, 12, 24, 23, 11), BLUE, 2.)
        for arm in ((11, 13, 15), (12, 14, 16)):
            chain(body, arm, MINT, 2.4)
            for i in arm:
                dot(body[i], 3.2, WHITE)
        for points in data.hands:
            for ids in FINGERS:
                chain(points, ids, MINT, 1.3)
            for i in (0, 4, 8, 12, 16, 20):
                dot(points[i], 1.55, MINT)
