import math
import sys
import time

from PySide6.QtCore import QPointF, QRect, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QActionGroup, QBitmap, QColor, QCursor, QImage, QPainter, QRegion, QTransform
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QToolTip, QWidget

from media_controls import MEDIA_LABELS, MediaButton, send_media
from rig import DENSITY, Rig
from roster import ROSTER


def clamp(value, low, high):
    return min(high, max(low, value))


# Each key sets the time, relative angular speed and joint pose. The pose
# contains trunk flexion, thigh/shin turns, upper/lower arm directions and
# the arm blend. Angles are measured in degrees.
FLIP_TAKEOFF = .34
FLIP_TOUCHDOWN = 1.04
FLIP_POSES = (
    (0.,             0.,  ( 0,   0,   0,   0,   0, 0.)),
    (.22,            0.,  (41,  52, -38, -43, -24, .95)),  # deepest crouch
    (FLIP_TAKEOFF,   .64, (-7,   6,  -6, 136, 155, .96)),  # leaving the ground
    (.45,            .87, ( 9,  36, -27, 120, 105, .97)),
    (.57,           1.61, (63,  96, -40,  23,  65, .98)),  # knees toward chest
    (.76,           1.65, (65, 101, -39,  20,  62, .98)),
    (.91,            .62, (30,  44, -26,  68,  91, .90)),  # opening
    (FLIP_TOUCHDOWN, .28, (18,  20, -16,  83, 101, .90)),
    (1.15,           0.,  (45,  64, -46,  72,  90, .92)),  # impact absorbed
    (1.43,           0.,  ( 0,   0,   0,   0,   0, 0.)),
)
FLIP_SPEED_AREA = sum((end-start)*(u+v)*.5 for (start, u, _), (end, v, _)
                      in zip(FLIP_POSES, FLIP_POSES[1:]))


def sample_flip(elapsed):
    angle_area = 0.
    for (start, u, a), (end, v, b) in zip(FLIP_POSES, FLIP_POSES[1:]):
        duration = end - start
        if elapsed < end:
            t = clamp((elapsed-start)/duration, 0., 1.)
            blend = t*t*(3. - 2.*t)
            pose = tuple(x + (y-x)*blend for x, y in zip(a, b))
            # Integrate the same smoothstep used for the angular speed. This
            # keeps speed continuous across every key, independent of frame rate.
            angle_area += duration*(u*t + (v-u)*t**3*(1. - .5*t))
            return pose, 360.*angle_area/FLIP_SPEED_AREA
        angle_area += duration*(u+v)*.5
    return FLIP_POSES[-1][2], 360.


SIZE_OPTIONS = {"大": 100, "中": 80, "小": 60}


class Amiya(QWidget):
    # Keep space around the skeleton origin for ears and swinging arms.
    window_anchor = QPointF(240, 298)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setWindowTitle("阿米娅")
        self.setAttribute(Qt.WA_TranslucentBackground)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.resize(480, 370)
        self.settings = QSettings("ArknightsDesktopPet", "ArknightsDesktopPet")
        saved = str(self.settings.value("sizePercent", 100))
        self.size_percent = next((v for v in SIZE_OPTIONS.values() if str(v) == saved), 100)
        self.rig = Rig(factor=self.size_percent/100)
        self.hover_area = QRegion()
        self.leave_time = 0.
        self.menu_open = False
        self.hover_time = self.hands = 0.
        self.buttons = [MediaButton(i, self) for i in range(len(MEDIA_LABELS))]
        for i, button in enumerate(self.buttons):
            button.clicked.connect(lambda checked=False, index=i: self.activate_media(index))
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
        self.frame = QImage()
        self.redraw()
        self.last_time = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

    @property
    def grip_radius(self):
        return round(32*self.size_percent/100)

    def set_character_size(self, percent):
        if percent not in SIZE_OPTIONS.values() or percent == self.size_percent:
            return
        ratio = percent / self.size_percent
        self.size_percent = percent
        self.rig.set_scale(percent/100)
        self.rig.draw()
        screen = QApplication.screenAt(self.root.toPoint()) or self.screen()
        floor = screen.availableGeometry().bottom() - 6
        if self.mode == "held":
            self.root = QPointF(QCursor.pos()) + self.grip_offset - self.hand_offset(self.side)
        elif self.mode == "flip":
            anchor = QPointF(self.flip_start.x(), floor)
            self.root = anchor + (self.root - anchor)*ratio
            self.flip_launch_center = anchor + (self.flip_launch_center - anchor)*ratio
            self.flip_foot_x = anchor.x() + (self.flip_foot_x-anchor.x())*ratio
            if self.flip_landing_foot_x is not None:
                self.flip_landing_foot_x = anchor.x() + (self.flip_landing_foot_x-anchor.x())*ratio
            self.flip_pivot = self.rig.flip_center()
        elif self.mode != "fall":
            self.root.setY(floor + self.rig.support(self.angle*self.facing)[2])
        self.redraw(refresh_hover_area=True)
        self.settings.setValue("sizePercent", percent)

    def basis(self):
        transform = QTransform()
        if self.mode == "flip":
            transform.scale(self.facing, 1)
            transform.translate(self.flip_pivot.x(), self.flip_pivot.y())
            transform.rotate(-self.flip_degrees)
            transform.translate(-self.flip_pivot.x(), -self.flip_pivot.y())
            return transform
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

    def redraw(self, refresh_hover_area=False):
        corner = (self.root - self.window_anchor).toPoint()
        self.move(corner)
        self.origin = self.root - QPointF(corner)
        ratio = self.devicePixelRatioF()
        physical_size = self.size() * ratio
        if self.frame.size() != physical_size or self.frame.devicePixelRatio() != ratio:
            self.frame = QImage(physical_size, QImage.Format_ARGB32_Premultiplied)
            self.frame.setDevicePixelRatio(ratio)
        if self.rig.set_render_density(ratio):
            self.rig.draw()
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
        if self.mode not in ("held", "flip"):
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
        # Window masks use logical pixels. Downsample only the hit-test image.
        hit_image = self.frame.scaled(self.size()) if ratio != 1. else self.frame
        mask = hit_image.createAlphaMask(Qt.ThresholdDither)
        mask.setDevicePixelRatio(1.)
        self.body_region = QRegion(QBitmap.fromImage(mask)) | handles
        if refresh_hover_area and self.mode == "hover":
            self.hover_area = self.body_region
        self.setMask(self.body_region | self.layout_media())
        self.update()

    def activate_media(self, index):
        message = send_media(index, self)
        if message:
            QToolTip.showText(QCursor.pos(), message, self.buttons[index])

    def layout_media(self):
        region = QRegion()
        # All three controls stay within the available screen, even near a corner.
        screen = QApplication.screenAt(self.root.toPoint()) or self.screen()
        area = screen.availableGeometry().translated(-self.pos())
        cx = clamp(self.origin.x(), area.left()+65, area.right()-65)
        for i, button in enumerate(self.buttons):
            t = clamp((self.hover_time - .28 - .075*i)/.19, 0., 1.)
            if self.mode != "hover" or self.menu_open or t == 0.:
                button.hide()
                continue
            # Fast rise, slight overshoot, then settle into the row.
            u = t - 1.
            pop = 1. + 2.5*u**3 + 1.5*u**2
            size = max(1, round(38*pop))
            cy = max(22., self.hover_area.boundingRect().top() - 22., area.top()+22.)
            rect = QRect(0, 0, size, size)
            rect.moveCenter(QPointF(cx + (i-1)*43, cy + 12*(1.-t)**2).toPoint())
            button.setGeometry(rect)
            button.setEnabled(t >= .45)
            button.show()
            region |= QRegion(rect, QRegion.Ellipse)
        return region

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawImage(0, 0, self.frame)
        painter.end()

    def mouseMoveEvent(self, event):
        if self.mode not in ("held", "flip"):
            close = self.nearest(event.position())[0] < self.grip_radius
            self.setCursor(Qt.OpenHandCursor if close else Qt.ArrowCursor)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.mode == "flip":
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
        self.mode = "held"
        self.startle = .48
        self.setCursor(Qt.ClosedHandCursor)
        self.grabMouse()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.mode == "held":
            self.releaseMouse()
            self.unsetCursor()
            self.mode = "fall"

    def switch_role(self, name):
        if name != self.rig.name:
            try:
                replacement = Rig(name, self.size_percent/100)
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
            self.hands = self.hover_time = 0.
            self.redraw(refresh_hover_area=True)
        self.leave_time = 0.

    def update_hover(self, cursor, dt):
        if self.mode not in ("walk", "hover"):
            return
        local = self.mapFromGlobal(cursor.toPoint())
        over_body = self.mask().contains(local)
        if self.mode == "walk":
            if not (over_body or self.menu_open):
                return
            self.mode = "hover"
            self.rig.walk(False)
            self.hover_area = self.body_region
            self.hover_time = 0.
            self.leave_time = 0.
        if over_body or self.hover_area.contains(local) or self.menu_open or any(b.isDown() for b in self.buttons):
            self.leave_time = 0.
            if not self.menu_open:
                self.hover_time = min(1.2, self.hover_time + dt)
        else:
            self.leave_time += dt
            if self.leave_time >= .30:
                self.mode = "walk"
                self.rig.walk(True)

    def contextMenuEvent(self, event):
        self.menu_open = True
        menu = QMenu(self)
        flip = menu.addAction("后空翻")
        flip.setEnabled(self.mode in ("walk", "hover"))
        roles = menu.addMenu("切换角色")
        roles.setEnabled(self.mode != "flip")
        for name in ROSTER:
            action = roles.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == self.rig.name)
            action.triggered.connect(lambda checked, role=name: self.switch_role(role))
        sizes = menu.addMenu("人物大小")
        group = QActionGroup(sizes)
        for label, percent in SIZE_OPTIONS.items():
            action = sizes.addAction(f"{label}（{percent}%）")
            group.addAction(action)
            action.setCheckable(True)
            action.setChecked(self.size_percent == percent)
            action.triggered.connect(lambda checked, value=percent: self.set_character_size(value))
        faces = menu.addMenu("表情")
        for label, value in (("随互动变化", None), ("微笑", 1), ("紧张", 2), ("闭眼", 3)):
            action = faces.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.face_override == value)
            action.triggered.connect(lambda checked, face=value: setattr(self, "face_override", face))
        quit_action = menu.addAction("退出桌宠")
        selected = menu.exec(event.globalPos())
        self.menu_open = False
        if selected == flip:
            self.start_flip()
        elif selected == quit_action:
            QApplication.quit()
        menu.deleteLater()

    def start_flip(self):
        if self.mode not in ("walk", "hover"):
            return
        self.flip_pivot = self.rig.flip_center()
        self.flip_start = QPointF(self.root)
        left_foot, right_foot, _, _ = self.rig.support()
        self.flip_foot_x = self.root.x() + self.facing*(left_foot+right_foot)*.5
        self.flip_landing_foot_x = None
        self.flip_launch_center = self.root + QPointF(self.facing*self.flip_pivot.x(), self.flip_pivot.y())
        self.flip_time = self.flip_degrees = self.hands = 0.
        self.unsetCursor()
        self.rig.walk(False)
        self.mode = "flip"

    def advance_flip(self, dt, area):
        self.flip_time += dt
        t = clamp((self.flip_time - FLIP_TAKEOFF) / (FLIP_TOUCHDOWN - FLIP_TAKEOFF), 0., 1.)
        pose, self.flip_degrees = sample_flip(self.flip_time)
        face = 1 if self.face_override is None else self.face_override
        self.rig.step(dt, self.side, 0., 0., face=face, flip=pose)
        self.flip_pivot = self.rig.flip_center()
        pivot = QPointF(self.facing*self.flip_pivot.x(), self.flip_pivot.y())
        # Spine reports support about the origin. Include the translation
        # from rotating about the body center to plant the actual tilted soles.
        left_foot, right_foot, sole_y, _ = self.rig.support(-math.radians(self.flip_degrees))
        shift = self.basis().map(QPointF())
        sole_x = self.facing*(left_foot + right_foot)*.5 + shift.x()
        ground_y = area.bottom() - 6 + sole_y - shift.y()
        start_x = self.flip_start.x()
        factor = self.size_percent / 100
        end_x = clamp(start_x - self.facing*38.*factor, area.left()+60, area.right()-60)
        if t == 0.:
            self.root = QPointF(self.flip_foot_x - sole_x, ground_y)
            self.flip_launch_center = self.root + pivot
        elif t < 1.:
            height = min(115.*factor, max(0., self.flip_launch_center.y() - area.top() - 100.*factor))
            # Carry the body center along the jump arc while the limbs fold.
            lift = 4.*height*t*(1.-t)
            center = self.flip_launch_center + QPointF((end_x-start_x)*t, -lift)
            self.root = center - pivot
            blend = clamp((t-.83)/.17, 0., 1.)
            blend = blend*blend*(3.-2.*blend)
            self.root.setY(self.root.y() + (ground_y - lift - self.root.y())*blend)
        else:
            if self.flip_landing_foot_x is None:
                landing_x = self.flip_launch_center.x() + (end_x-start_x) - pivot.x()
                self.flip_landing_foot_x = clamp(landing_x, area.left()+60, area.right()-60) + sole_x
            self.root = QPointF(self.flip_landing_foot_x - sole_x, ground_y)
        self.root.setX(clamp(self.root.x(), area.left()+60, area.right()-60))
        if self.flip_time >= FLIP_POSES[-1][0]:
            self.mode = "walk"
            self.angle = self.spin = 0.
            self.rig.walk(True)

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
        if self.mode == "flip":
            self.advance_flip(dt, area)
            self.redraw()
            return
        self.update_hover(cursor, dt)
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
        greeting = self.mode == "hover" and not self.menu_open and self.hover_time < .66
        speed = dt / (.24 if greeting else .30)
        self.hands = clamp(self.hands + (speed if greeting else -speed), 0., 1.)
        reach = self.hands*self.hands*(3. - 2.*self.hands)
        self.rig.step(dt, self.side, self.weight, self.angle*self.facing,
                      self.air, self.leg_lag, impact, face, hands=reach*(1.-self.weight))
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
