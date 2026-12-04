"""A mouse-transparent glow along the exposed portion of a prospective seat."""
import math
import sys

from PySide6.QtCore import QEasingCurve, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget


class WindowHighlight(QWidget):
    def __init__(self, parent, flags):
        super().__init__(parent, flags | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.target = None
        self.strength = 0.
        self.fade = QVariantAnimation(self)
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.setDuration(160)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)
        self.fade.valueChanged.connect(lambda value: self.update())

    def set_target(self, seat, screen, strength):
        """The seat and screen use Qt's global logical desktop coordinates."""
        left, right = math.ceil(seat.edge_left), math.floor(seat.edge_right)
        y = round(seat.point.y())
        rect = QRect(left, y-8, right-left+1, 17).intersected(screen.geometry())
        if rect.isEmpty():
            self.clear()
            return
        changed = self.target != seat.window_id or self.screen() != screen
        self.target = seat.window_id
        self.strength = min(1., max(0., strength))
        if self.screen() != screen:
            self.setScreen(screen)
        if self.geometry() != rect:
            self.setGeometry(rect)
        if changed or not self.isVisible():
            self.fade.stop()
            self.fade.start()
            self.show()
        self.update()

    def clear(self):
        self.target = None
        self.fade.stop()
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        glow = QLinearGradient(0., 0., 0., self.height())
        for offset, color in ((0., (96, 186, 238, 0)), (.29, (96, 186, 238, 28)),
                              (.44, (130, 211, 251, 105)), (.5, (215, 245, 255, 220)),
                              (.56, (130, 211, 251, 105)), (.71, (96, 186, 238, 28)),
                              (1., (96, 186, 238, 0))):
            glow.setColorAt(offset, QColor(*color))
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.setOpacity((.35 + .65*self.strength)*self.fade.currentValue())
        painter.fillRect(self.rect(), glow)
        painter.setOpacity(1.)
        painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        ends = QLinearGradient(0., 0., self.width(), 0.)
        taper = min(.45, 22./self.width())
        for offset, color in ((0., Qt.transparent), (taper, Qt.white),
                              (1.-taper, Qt.white), (1., Qt.transparent)):
            ends.setColorAt(offset, color)
        painter.fillRect(self.rect(), ends)
        # A transient tool window stacks above its owner. Let the moving
        # silhouette occlude the light, including its antialiased contours.
        owner = self.parentWidget()
        painter.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        painter.drawImage(owner.pos()-self.pos(), owner.frame)
        painter.end()
