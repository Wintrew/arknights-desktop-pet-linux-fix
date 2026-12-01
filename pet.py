import math
import sys
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QBitmap, QColor, QCursor, QImage, QPainter, QRegion, QTransform
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QLabel, QMenu, QMessageBox, QPushButton, QWidget

from rig import DENSITY, Rig
from roster import ROSTER


def clamp(value, low, high):
    return min(high, max(low, value))


class Amiya(QWidget):
    # Keep space around the skeleton origin for ears and swinging arms.
    window_anchor = QPointF(240, 248)
    grip_radius = 32

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setWindowTitle("阿米娅")
        self.setAttribute(Qt.WA_TranslucentBackground)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.resize(480, 320)
        self.rig = Rig()
        self.hover_area = QRegion()
        self.hover_time = self.leave_time = 0.
        self.menu_open = False
        self.picker = self.make_picker()
        self.rig.step(0, 0, 0, 0)
        area = QApplication.primaryScreen().availableGeometry()
        self.root = QPointF(area.center().x(), area.bottom() - 6)
        self.mode = "walk"
        self.side, self.facing = 1, 1
        self.air = self.leg_lag = self.leg_rate = 0.
        self.land_time = self.land_strength = self.startle = 0.
        self.face_override = None
        self.angle = self.spin = self.weight = self.grip_speed = 0.
        self.velocity = QPointF()
        self.last_cursor = self.grip_offset = QPointF()
        self.frame = QImage(self.size(), QImage.Format_ARGB32_Premultiplied)
        self.redraw()
        self.last_time = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

    def basis(self):
        transform = QTransform()
        transform.rotate(math.degrees(self.angle))
        transform.scale(self.facing, 1)
        return transform

    def hand_offset(self, side):
        return self.basis().map(self.rig.palm(side))

    def nearest(self, local):
        distances = []
        for side in (1, 0):
            delta = local - self.origin - self.hand_offset(side)
            distances.append((math.hypot(delta.x(), delta.y()), side))
        return min(distances)

    def redraw(self):
        corner = (self.root - self.window_anchor).toPoint()
        self.move(corner)
        self.origin = self.root - QPointF(corner)
        self.frame.fill(Qt.transparent)
        painter = QPainter(self.frame)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.translate(self.origin)
        painter.setTransform(self.basis(), True)
        painter.drawImage(QRectF(-self.rig.base.x()/DENSITY, -self.rig.base.y()/DENSITY,
                                 self.rig.size/DENSITY, self.rig.size/DENSITY), self.rig.frame)
        # Cocoa hit-tests composited pixels. Give the expanded targets a tiny
        # alpha as well as including them in the native window's input mask.
        handles = QRegion()
        if self.mode != "held":
            painter.resetTransform()
            painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 2))
            for side in (0, 1):
                center = (self.origin + self.hand_offset(side)).toPoint()
                r = self.grip_radius
                rect = QRect(center.x()-r, center.y()-r, 2*r+1, 2*r+1)
                handles |= QRegion(rect, QRegion.Ellipse)
                painter.drawEllipse(rect)
        painter.end()
        # Shape the native input region to the character, including on X11.
        mask = self.frame.createAlphaMask(Qt.ThresholdDither)
        self.setMask(QRegion(QBitmap.fromImage(mask)) | handles)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawImage(0, 0, self.frame)
        painter.end()

    def mouseMoveEvent(self, event):
        if self.mode != "held":
            close = self.nearest(event.position())[0] < self.grip_radius
            self.setCursor(Qt.OpenHandCursor if close else Qt.ArrowCursor)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        distance, side = self.nearest(event.position())
        if distance >= self.grip_radius:
            return
        self.side = side
        self.last_cursor = event.globalPosition()
        self.grip_offset = self.root + self.hand_offset(side) - self.last_cursor
        self.velocity = QPointF()
        self.grip_speed = 0.
        if self.mode == "walk":
            self.rig.walk(False)
        self.picker.hide()
        self.mode = "held"
        self.startle = .48
        self.setCursor(Qt.ClosedHandCursor)
        self.grabMouse()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.mode == "held":
            self.releaseMouse()
            self.unsetCursor()
            self.mode = "fall"

    def make_picker(self):
        picker = QFrame(self, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                        Qt.WindowDoesNotAcceptFocus)
        picker.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            picker.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        picker.setFrameShape(QFrame.StyledPanel)
        layout = QGridLayout(picker)
        layout.addWidget(QLabel("切换角色"), 0, 0, 1, 2)
        self.role_buttons = {}
        for index, name in enumerate(ROSTER):
            button = QPushButton(name)
            button.setCheckable(True)
            button.clicked.connect(lambda checked, role=name: self.switch_role(role))
            layout.addWidget(button, 1 + index // 2, index % 2)
            self.role_buttons[name] = button
        picker.adjustSize()
        return picker

    def open_picker(self, area):
        for name, button in self.role_buttons.items():
            button.setChecked(name == self.rig.name)
        body = self.mask().boundingRect().translated(self.pos())
        size = self.picker.size()
        x = body.right() + 3
        if x + size.width() > area.right():
            x = body.left() - size.width() - 3
        y = clamp(body.center().y() - size.height() // 2, area.top(), area.bottom()-size.height()+1)
        self.picker.move(QPoint(int(clamp(x, area.left(), area.right()-size.width()+1)), int(y)))
        self.picker.show()

    def switch_role(self, name):
        if name != self.rig.name:
            try:
                replacement = Rig(name)
            except (RuntimeError, OSError) as error:
                QMessageBox.warning(self, "角色切换失败", str(error))
                return
            if self.mode != "walk":
                replacement.walk(False)
            replacement.step(0, self.side, self.weight, self.angle*self.facing,
                             self.air, self.leg_lag, 0., self.face_override or 0)
            previous, self.rig = self.rig, replacement
            previous.close()
            self.setWindowTitle(name)
            self.redraw()
        self.picker.hide()
        self.hover_time = self.leave_time = 0.

    def update_hover(self, cursor, dt, area):
        if self.mode not in ("walk", "hover"):
            return
        local = self.mapFromGlobal(cursor.toPoint())
        over_body = self.mask().contains(local)
        if self.mode == "walk":
            if not (over_body or self.menu_open):
                return
            self.mode = "hover"
            self.rig.walk(False)
            self.hover_area = self.mask()
            self.hover_time = self.leave_time = 0.
        over_picker = self.picker.isVisible() and self.picker.geometry().contains(cursor.toPoint())
        if over_body or self.hover_area.contains(local) or over_picker or self.menu_open:
            self.leave_time = 0.
            self.hover_time += dt
            if self.hover_time >= .55 and not self.menu_open and not self.picker.isVisible():
                self.open_picker(area)
        else:
            self.leave_time += dt
            if self.leave_time >= .30:
                self.picker.hide()
                self.mode = "walk"
                self.rig.walk(True)

    def contextMenuEvent(self, event):
        self.picker.hide()
        self.menu_open = True
        menu = QMenu(self)
        roles = menu.addMenu("切换角色")
        for name in ROSTER:
            action = roles.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == self.rig.name)
            action.triggered.connect(lambda checked, role=name: self.switch_role(role))
        faces = menu.addMenu("表情")
        for label, value in (("随互动变化", None), ("微笑", 1), ("紧张", 2), ("闭眼", 3)):
            action = faces.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.face_override == value)
            action.triggered.connect(lambda checked, face=value: setattr(self, "face_override", face))
        quit_action = menu.addAction("退出桌宠")
        selected = menu.exec(event.globalPos())
        self.menu_open = False
        if selected == quit_action:
            QApplication.quit()

    def reaction(self, dt):
        held = self.mode == "held"
        self.startle = max(0., self.startle - dt)
        if held and abs(self.spin) > 2.8:
            self.startle = .28
        # A damped leg swing follows body rotation and horizontal pull with a delay.
        target = (self.grip_speed / 750. + self.angle * .75) * self.facing if held else 0.
        self.leg_rate += (42 * (clamp(target, -1., 1.) - self.leg_lag) - 6 * self.leg_rate) * dt
        self.leg_lag += self.leg_rate * dt
        air_target = 1. if held else .25 if self.mode == "fall" else 0.
        self.air += (air_target - self.air) * (1 - math.exp(-9 * dt))
        impact = 0.
        if self.mode == "land":
            self.land_time += dt
            phase = min(1., self.land_time / .36)
            impact = self.land_strength * math.sin(math.pi * phase) * (1. - .4 * phase)
            if phase >= 1.:
                self.mode = "walk"
                self.rig.walk(True)
        face = 0
        if self.mode == "land" and self.land_time < .16:
            face = 3
        elif self.mode == "fall" or (held and self.startle > 0.):
            face = 2
        elif held or self.mode == "land":
            face = 1
        return impact, face if self.face_override is None else self.face_override

    def tick(self):
        now = time.monotonic()
        dt = clamp(now - self.last_time, .001, .04)
        self.last_time = now
        cursor = QPointF(QCursor.pos())
        screen = QApplication.screenAt((cursor if self.mode == "held" else self.root).toPoint()) or self.screen()
        area = screen.availableGeometry()
        self.update_hover(cursor, dt, area)
        floor = area.bottom() - 6
        held = self.mode == "held"
        self.weight += ((1. if held else 0.) - self.weight) * (1 - math.exp(-10 * dt))
        if held:
            speed = (cursor - self.last_cursor) / dt
            previous = self.grip_speed
            self.grip_speed += (clamp(speed.x(), -1600, 1600)-previous)*(1-math.exp(-15*dt))
            self.velocity += (QPointF(self.grip_speed, clamp(speed.y(), -1200, 1200))
                              - self.velocity) * (1-math.exp(-14*dt))
            self.spin += (self.grip_speed-previous)/125.
            self.last_cursor = cursor
        rest_angle = (0.16 if self.side else -0.16)*self.facing*self.weight
        self.spin += (-32*math.sin(self.angle-rest_angle) - (3.6 if held else 7.)*self.spin)*dt
        self.angle = clamp(self.angle + self.spin*dt, -1., 1.)
        impact, face = self.reaction(dt)
        self.rig.step(dt, self.side, self.weight, self.angle*self.facing,
                      self.air, self.leg_lag, impact, face)
        ground_offset = self.rig.support(self.angle * self.facing)[2]
        ground_y = floor + ground_offset
        left, right = area.left()+60, area.right()-60
        if held:
            self.grip_offset *= math.exp(-12 * dt)
            self.root = cursor + self.grip_offset - self.hand_offset(self.side)
        elif self.mode == "fall":
            self.velocity.setY(self.velocity.y()+1450*dt)
            self.root += self.velocity*dt
            self.root.setX(clamp(self.root.x(), left, right))
            if self.root.y() >= ground_y:
                self.root.setY(ground_y)
                self.land_strength = clamp(self.velocity.y() / 750., .25, 1.)
                self.land_time = 0.
                self.mode = "land"
        elif self.mode in ("land", "hover"):
            self.root.setY(ground_y)
        else:
            self.root.setY(ground_y)
            x = self.root.x() + self.facing * self.rig.walk_speed * dt
            if x >= right or x <= left:
                self.facing = -1 if x >= right else 1
            self.root.setX(clamp(x, left, right))
        self.redraw()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if sys.argv[1:] == ["--check-assets"]:
        for role in ROSTER:
            model = Rig(role)
            try:
                for walking in (True, False):
                    model.walk(walking)
                    model.step(.3, 0, 0 if walking else 1, 0)
                    if not any(model.frame.constBits()[3::4]):
                        raise RuntimeError(f"{role} 渲染为空")
            finally:
                model.close()
        sys.exit(0)
    pet = Amiya()
    app.aboutToQuit.connect(lambda: pet.rig.close())
    pet.show()
    sys.exit(app.exec())
