"""A mouse-transparent glow along the exposed portion of a prospective seat."""
import math
import sys

from PySide6.QtCore import QEasingCurve, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget


class WindowHighlight(QWidget):
    def __init__(self, parent, flags):
        """创建不接收输入的窗沿高亮层，并设置淡入淡出动画。"""
        super().__init__(parent, flags | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.target = None
        self.target_screen = None
        self.strength = 0.
        self.fade = QVariantAnimation(self)
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.setDuration(160)
        self.fade.setEasingCurve(QEasingCurve.OutCubic)
        self.fade.valueChanged.connect(lambda value: self.update())

    def set_target(self, seat, screen, strength):
        """根据 Qt 全局逻辑坐标定位高亮窗沿，并更新显示强度。"""
        left, right = math.ceil(seat.edge_left), math.floor(seat.edge_right)
        y = round(seat.point.y())
        rect = QRect(left, y-8, right-left+1, 17).intersected(screen.geometry())
        if rect.isEmpty():
            self.clear()
            return
        changed = self.target != seat.window_id or self.target_screen is not screen
        self.target = seat.window_id
        self.strength = min(1., max(0., strength))
        if self.target_screen is not screen:
            self.setScreen(screen)
            self.target_screen = screen
        if self.geometry() != rect:
            self.setGeometry(rect)
        if changed or not self.isVisible():
            self.fade.stop()
            self.fade.start()
            self.show()
        self.update()

    def clear(self):
        """停止高亮过渡，清空目标窗沿并隐藏覆盖层。"""
        self.target = None
        self.fade.stop()
        self.hide()

    def paintEvent(self, event):
        """用渐变柔光描绘可坐窗体的上边缘。"""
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
