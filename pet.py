from functools import lru_cache
import math
import os
from pathlib import Path
import random
import sys
import time

from PySide6.QtCore import QPointF, QRect, QRectF, QSettings, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QBitmap, QColor, QCursor, QImage, QPainter, QRegion, QTransform
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QToolTip, QWidget

from deskpet.desktop import autostart
from deskpet.animation.operator_effects import OperatorEffects
from deskpet.desktop.displays import display_neighbor
from deskpet.network.file_portal import FilePortal
from deskpet.network.file_hand import draw_packet, packet_rect
from deskpet.desktop.media_controls import MEDIA_BUTTON_SIZE, MEDIA_LABELS, MediaButton, send_media
from deskpet.animation.music import EIGHT_BEAT_MOVES, FOOTWORK_MOVES, MusicInput, Rhythm, REFERENCE_MOVES, SOFT_MOVES, REAR_MOVES, STAGE_MOVES, WEIGHTED_MOVES, schedule_move
from deskpet.animation.rig import CHEST, DANCE_AUTO_FACE, DENSITY, HAND, LEG, ROOT, Rig
from deskpet.animation.roster import ROSTER
from deskpet.desktop.role_picker import RolePicker
from deskpet.desktop.window_edges import (HostLayer, reveal_windows_overlay, start_window_tracking,
                                          visible_windows, window_exists)
from deskpet.desktop.window_highlight import WindowHighlight
from deskpet.desktop.window_descent import WindowDescent
from deskpet.desktop.window_seat import find_seat


@lru_cache(maxsize=1)
def bench_image():
    image = QImage(str(ROOT / "assets/rest_bench.png"))
    if image.isNull() or not image.hasAlphaChannel():
        raise RuntimeError("无法读取透明板凳素材")
    return image


def clamp(value, low, high):
    return min(high, max(low, value))


def configure_linux_display(env, check_assets=False):
    if env.get("QT_QPA_PLATFORM"):
        return
    if env.get("DISPLAY"):
        env["QT_QPA_PLATFORM"] = "xcb"
    elif check_assets:
        env["QT_QPA_PLATFORM"] = "offscreen"
    elif env.get("WAYLAND_DISPLAY") or env.get("WAYLAND_SOCKET"):
        env["QT_QPA_PLATFORM"] = "wayland"
    else:
        raise SystemExit("未找到图形桌面。请在 X11 或启用了 XWayland 的 Wayland 桌面启动明日方舟桌宠。")


# QBitmap treats black as covered and white as transparent.
ALPHA_MASK_COLORS = [0xffffffff] + [0xff000000] * 255
COVERAGE_COLORS = [0xff000000] + [0xffffffff] * 255


def visible_region(image, logical_size=None):
    alpha = image.convertToFormat(QImage.Format_Alpha8)
    alpha.setDevicePixelRatio(1.)
    alpha.reinterpretAsFormat(QImage.Format_Indexed8)
    if logical_size is not None and image.size() != logical_size:
        # Average coverage, not alpha, so a single faint Retina hair pixel
        # preserves its logical cell. Extract only one byte per physical pixel.
        alpha.setColorTable(COVERAGE_COLORS)
        alpha = alpha.convertToFormat(QImage.Format_Grayscale8).scaled(
            logical_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        alpha.reinterpretAsFormat(QImage.Format_Indexed8)
    alpha.setColorTable(ALPHA_MASK_COLORS)
    return QRegion(QBitmap.fromImage(alpha, Qt.ThresholdDither))


def set_visible_shape(widget, pixels):
    # An empty mask resets a QWidget to its full rectangle. Park the mask
    # outside the surface when a pet is completely behind a portal or edge.
    widget.setMask(pixels if not pixels.isEmpty() else QRegion(-1, -1, 1, 1))


def pet_window_flags():
    kind = Qt.Tool
    if (sys.platform.startswith("linux") and QApplication.platformName() == "xcb"
            and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("WAYLAND_SOCKET")
                 or os.environ.get("XDG_SESSION_TYPE") == "wayland")):
        # On XWayland, a managed tool window can be repositioned by the
        # compositor even after move(). The pet needs its own desktop coordinates.
        kind = Qt.Window | Qt.X11BypassWindowManagerHint
    return kind | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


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


def smooth(t):
    t = clamp(t, 0., 1.)
    return t*t*(3.-2.*t)


# Grounded recovery, sampled from first contact through standing. Each key
# gives trunk flexion, hip/knee turns, and upper/lower arm reach in degrees.
CHEST_RECOVERY = (
    (0.,  (0, 0, 0, 0, 0, 0.)),
    (.17, (35, 46, -36, 40, 64, .82)),
    (.45, (13, 18, -12, 27, 35, .52)),
    (.67, (0, 0, 0, 0, 0, 0.)),
)
LEG_RECOVERY = (
    (0.,  (0, 0, 0, 0, 0, 0.)),
    (.20, (52, 64, -43, 58, 72, .90)),
    (.50, (43, 71, -53, 29, 18, .97)),
    (.75, (24, 32, -27, 14, 24, .75)),
    (1.,  (0, 0, 0, 0, 0, 0.)),
)


def recovery_pose(keys, elapsed, contact):
    for (start, a), (end, b) in zip(keys, keys[1:]):
        if start == 0.:
            a = contact
        if elapsed < end:
            t = smooth((elapsed-start)/(end-start))
            return tuple(x+(y-x)*t for x, y in zip(a, b))
    return keys[-1][1]


SIZE_OPTIONS = {"大": 100, "中": 80, "小": 60}


class Bench:
    def __init__(self, pet, area):
        factor = pet.size_percent/100
        height = max(18.*factor, pet.rig.seated_height-6.*factor)/.90
        width = max(height*bench_image().width()/bench_image().height(), 150.*factor)
        self.occupants = {}
        half = width/2
        margin = max(half, 62 + .21*width)
        cx = clamp(pet.root.x()-pet.facing*.21*width, area.left()+margin, area.right()-margin)
        self.rect = QRectF(cx-half, area.bottom()-6-height, width, height)

    def seat_x(self, facing):
        return self.rect.center().x() + facing*.21*self.rect.width()

    def vacancy(self):
        if len(self.occupants) == 1:
            side, sitter = next(iter(self.occupants.items()))
            if sitter.mode == "rest":
                return -side
        return None


class EdgeView(QWidget):
    """Second viewport onto the same animated rig during a local crossing."""
    def __init__(self, pet):
        super().__init__(None, pet_window_flags() | Qt.WindowTransparentForInput)
        self.pet = pet
        self.setAttribute(Qt.WA_TranslucentBackground)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.origin = QPointF()
        self.frame = QImage()

    def paintEvent(self, event):
        self.pet.blit_frame(self)


class Amiya(QWidget):
    # Keep space around the skeleton origin for ears and swinging arms.
    window_anchor = QPointF(240, 298)

    wallHit = Signal(int)
    sendHome = Signal()
    walkedOut = Signal()
    interactionStarted = Signal()

    def __init__(self, role=None, size=None, owner=""):
        super().__init__(None, pet_window_flags())
        self.settings = QSettings("ArknightsDesktopPet", "ArknightsDesktopPet")
        self._window_seating_enabled = self.settings.value("windowSeatingEnabled", True, type=bool)
        if role is None:
            saved_role = self.settings.value("role", "") if not owner else ""
            role = saved_role if isinstance(saved_role, str) and saved_role in ROSTER else "阿米娅"
        self.setWindowTitle(role)
        self.owner = owner
        self.effects = OperatorEffects()
        self.desktop = None
        self.file_press = None
        self.file_drag_over = False
        self.setAcceptDrops(True)
        self.music = None
        self.dance_blend = self.dance_steps = self.dance_accent = 0.
        self.dance_phrase = None
        self.dance_target = 0.
        self.move_start = 0.
        self.footwork_phase = 0.
        self.turn_start = -math.inf
        self.dance_beats = 0.
        self.waiting_for_duet = False
        self.dance_choice = "自动编舞"
        self.dance_move = "点步摆臂"
        self.rear_move, self.rear_depth = None, 0.
        self.move_weights = [0.]*len(WEIGHTED_MOVES)
        self.bench = None
        self.window_seat = None
        self.host_layer = HostLayer()
        self.perch_suspended = False
        self.window_highlight = None
        self.descent = None
        self.join_after = 0.
        self.next_rest = time.monotonic()+random.uniform(120, 240)
        self.rest_until = None
        self.name_rect = QRect()
        self.native_shape = QApplication.platformName() == "cocoa" or sys.platform not in ("darwin", "win32")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.resize(480, 370)
        saved = str(self.settings.value("sizePercent", 100))
        self.size_percent = next((v for v in SIZE_OPTIONS.values() if str(v) == saved), 100)
        if size in SIZE_OPTIONS.values():
            self.size_percent = size
        self.rig = Rig(role, factor=self.size_percent/100)
        self.hover_area = QRegion()
        self.media_hover_bridge = QRect()
        self.leave_time = 0.
        self._menu_open = False
        self.role_picker = None
        self.hover_time = self.hands = 0.
        self.buttons = [MediaButton(i, self) for i in range(len(MEDIA_LABELS))]
        for i, button in enumerate(self.buttons):
            button.clicked.connect(lambda checked=False, index=i: self.activate_media(index))
        self.rig.step(0, 0, 0, 0)
        self.display = QApplication.primaryScreen()
        QApplication.instance().screenRemoved.connect(self.display_removed)
        area = self.display.availableGeometry()
        self.root = QPointF(area.center().x(), area.bottom() - 6)
        self.mode = "walk"
        self.rest_progress = 0.
        self.rest_press = None
        self.skip_hover = False
        self.side, self.facing = 1, 1
        self.grip = HAND
        self.turn_sign = 1
        self.fall_time = self.touch_angle = 0.
        self.air = self.leg_lag = self.leg_rate = 0.
        self.land_time = self.land_strength = self.startle = 0.
        self.face_override = None
        self.angle = self.spin = self.weight = self.grip_speed = 0.
        self.velocity = QPointF()
        self.last_cursor = self.grip_offset = QPointF()
        self.grab_start = None
        self.edge_view = None
        self.portal = None
        self.return_portal_x = None
        self.cross_target = None
        self.wall_attempt = 0
        self.frame = QImage()
        self.redraw()
        self.last_time = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

    def enter_screen(self, direction, phase=0., distance=None):
        self.cancel_pointer_interaction()
        self.clear_window_highlight()
        self.clear_crossing()
        self.return_portal_x = None
        self.detach_window()
        self.descent = None
        self.waiting_for_duet = False
        self.wall_attempt = 0
        self.leave_bench()
        self.join_after = 0.
        self.next_rest = time.monotonic()+random.uniform(120, 240)
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self.display = screen
        area = screen.availableGeometry()
        x = area.center().x()
        if direction:
            edge = area.left() if direction == 1 else area.right()+1
            x = edge-direction*(self.edge_span() if distance is None else distance)
            self.facing = direction
        self.mode = "walk"
        self.rest_progress = 0.
        self.skip_hover = False
        self.angle = self.spin = self.weight = self.air = self.hands = self.hover_time = 0.
        self.leg_lag = self.leg_rate = self.leave_time = 0.
        self.rig.walk(True)
        self.rig.step(0, self.side, 0., 0.)
        if direction:
            self.mode = "enter"
            self.rig.set_walk_phase(phase)
            self.rig.step(0, self.side, 0., 0.)
        self.root = QPointF(x, area.bottom()-6+self.rig.support()[2])
        self.last_time = time.monotonic()
        self.redraw()
        self.reveal_on_desktop()
        self.timer.start(16)

    def reveal_on_desktop(self):
        if self.owner:
            self.show()
            return
        platform = QApplication.platformName()
        if platform == "windows" and self.isVisible() and not self.windowHandle().isExposed():
            # A native hide can unexpose a layered HWND while Qt still marks
            # its widget visible. A Qt show transition resubmits the full frame.
            self.hide()
        self.showNormal()
        self.raise_()
        if platform == "cocoa":
            self.rig.api.pet_reveal_here(int(self.winId()))
        elif platform == "windows":
            reveal_windows_overlay(int(self.winId()))

    def set_character_size(self, percent):
        if percent not in SIZE_OPTIONS.values() or percent == self.size_percent:
            return
        ratio = percent / self.size_percent
        self.size_percent = percent
        self.rig.set_scale(percent/100)
        self.rig.draw()
        floor = self.display.availableGeometry().bottom() - 6
        if self.mode == "held":
            self.place_held(QPointF(QCursor.pos()) + self.grip_offset, floor)
        elif self.mode == "perch":
            self.refresh_perch()
            if self.window_seat:
                self.place_on_window()
        elif self.mode in ("rest", "rise"):
            self.refit_solo_bench()
            self.place_on_bench(self.rest_area())
        elif self.mode == "flip":
            anchor = QPointF(self.flip_start.x(), floor)
            self.root = anchor + (self.root - anchor)*ratio
            self.flip_launch_center = anchor + (self.flip_launch_center - anchor)*ratio
            self.flip_foot_x = anchor.x() + (self.flip_foot_x-anchor.x())*ratio
            if self.flip_landing_foot_x is not None:
                self.flip_landing_foot_x = anchor.x() + (self.flip_landing_foot_x-anchor.x())*ratio
            self.flip_pivot = self.rig.flip_center()
        elif self.mode != "fall":
            self.root.setY(floor + self.ground_offset())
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

    def held_offset(self):
        return self.basis().map(self.rig.grip_point(self.grip, self.side))

    def grip_targets(self):
        basis = self.basis()
        factor = self.size_percent/100
        for kind, side, radius in ((CHEST, 0, 19), (LEG, 0, 18), (LEG, 1, 18),
                                   (HAND, 0, 32), (HAND, 1, 32)):
            if kind == HAND and side not in ROSTER[self.rig.name].hand_sides:
                continue
            center = self.origin + basis.map(self.rig.grip_point(kind, side))
            yield kind, side, center, round(radius*factor)

    def pick_grip(self, local):
        candidates = []
        for kind, side, center, radius in self.grip_targets():
            delta = local-center
            distance = math.hypot(delta.x(), delta.y())
            if distance <= radius:
                candidates.append((distance, kind, side))
        nearest = min(candidates) if candidates else None
        # An actual palm or boot over the face remains grabbable. Its wider
        # proximity radius should not take a cheek click away from the head.
        if nearest and nearest[0] <= 10*self.size_percent/100:
            return nearest[1:]
        if self.body_region.contains(local.toPoint()):
            inverse, _ = self.basis().inverted()
            if self.rig.head_bounds().contains(inverse.map(local-self.origin)):
                return CHEST, 0
        return nearest[1:] if nearest else None

    def ground_offset(self):
        sole = self.rig.support(self.angle*self.facing)[2]
        if self.grip != LEG or abs(self.angle) < .12:
            return sole
        # Find the lowest opaque pixel, including the head or shoulder when
        # sideways. Work in logical pixels and disregard empty atlas margins.
        body = self.silhouette()
        bottom = self.basis().map(body).boundingRect().bottom()
        return sole + (min(sole, -bottom)-sole)*smooth((abs(self.angle)-.12)/.40)

    def silhouette(self):
        size = self.rig.size // DENSITY
        mask = self.rig.frame.scaled(size, size).createAlphaMask(Qt.ThresholdDither)
        body = QRegion(QBitmap.fromImage(mask))
        return body.translated(round(-self.rig.base.x()/DENSITY), round(-self.rig.base.y()/DENSITY))

    def place_held(self, anchor, floor):
        if self.grip == LEG and abs(self.angle) > .12:
            # Roll on the silhouette until the mouse is high enough for the
            # head to clear the floor. Keep the ankle pinned during contact.
            body = self.silhouette()
            ankle = self.rig.grip_point(LEG, self.side)

            def bottom_at(angle):
                transform = QTransform().rotate(math.degrees(angle)).scale(self.facing, 1.)
                return anchor.y() - transform.map(ankle).y() + transform.map(body).boundingRect().bottom()

            if bottom_at(self.angle) > floor + 1.:
                lo, hi = 0., self.angle
                for _ in range(8):
                    mid = (lo+hi)*.5
                    if bottom_at(mid) <= floor + 1.:
                        lo = mid
                    else:
                        hi = mid
                self.angle = lo
                if self.spin*hi > 0.:
                    self.spin = 0.
        self.root = anchor - self.held_offset()

    @staticmethod
    def begin_frame(widget):
        ratio = widget.devicePixelRatioF()
        physical_size = widget.size() * ratio
        if widget.frame.size() != physical_size or widget.frame.devicePixelRatio() != ratio:
            widget.frame = QImage(physical_size, QImage.Format_ARGB32_Premultiplied)
            widget.frame.setDevicePixelRatio(ratio)
            widget._painted_bounds = widget.rect()
        clear_all = widget._painted_bounds == widget.rect()
        if clear_all:
            widget.frame.fill(Qt.transparent)
        painter = QPainter(widget.frame)
        if not clear_all:
            painter.setCompositionMode(QPainter.CompositionMode_Source)
            painter.fillRect(widget._painted_bounds, Qt.transparent)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        return painter

    def logical_hit_image(self):
        if self.frame.size() == self.size():
            return self.frame
        if self._logical_hit_image is None:
            self._logical_hit_image = self.frame.scaled(self.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        return self._logical_hit_image

    def capture_body_region(self):
        if self._body_region is not None:
            return self._body_region
        self._body_region = QRegion()
        if not self._body_bounds.isEmpty():
            image = self.logical_hit_image()
            if self._body_bounds != self.rect():
                image = image.copy(self._body_bounds)
            mask = image.createAlphaMask(Qt.ThresholdDither)
            mask.setDevicePixelRatio(1.)
            self._body_region = QRegion(QBitmap.fromImage(mask)).translated(self._body_bounds.topLeft())
        return self._body_region

    body_region = property(capture_body_region)

    def overlay_painter(self):
        # Preserve the character silhouette before painting into the same frame.
        self.capture_body_region()
        return QPainter(self.frame)

    @property
    def input_region(self):
        if self._input_extras is None:
            return QRegion()
        return self.body_region | self._input_extras

    def input_contains(self, point):
        if self._input_extras is None:
            return False
        if self._input_extras.contains(point):
            return True
        if not self._body_bounds.contains(point):
            return False
        if self._body_region is not None:
            return self._body_region.contains(point)
        # Qt.ThresholdDither includes alpha values from 128 through 255.
        return self.logical_hit_image().pixel(point) >> 24 >= 128

    def redraw(self, refresh_hover_area=False):
        if self.mode in ("cross", "enter", "exit"):
            self.effects.clear(self)
            self.draw_crossing()
            return
        corner = self.root - self.window_anchor
        if self.portal:
            corner = QPointF(self.portal.corner(self))
        if self.mode in ("held", "fall", "land") or (self.mode == "perch" and self.perch_progress < 1.):
            center = self.rig.flip_center()
            corner += self.basis().map(center) - QPointF(self.facing*center.x(), center.y())
        if self.mode in ("rest", "rise"):
            corner.setY(self.rest_floor - self.window_anchor.y())
        if self.mode in ("walk", "hover", "perch", "unperch"):
            area = self.display.availableGeometry()
            corner.setX(clamp(corner.x(), area.left(), area.right()+1-self.width()))
            corner.setY(clamp(corner.y(), area.top(), area.bottom()+1-self.height()))
        corner = corner.toPoint()
        self.move(corner)
        self.origin = self.root - QPointF(corner)
        ratio = self.devicePixelRatioF()
        if self.rig.set_render_density(ratio):
            self.rig.draw()
        painter = self.begin_frame(self)
        previous_bounds = self._painted_bounds
        if self.bench and next(iter(self.bench.occupants.values())) is self:
            opacity = max(p.rest_progress for p in self.bench.occupants.values())
            painter.setOpacity(smooth(min(1., opacity*2.5)))
            painter.drawImage(self.bench_rect.translated(-QPointF(corner)), bench_image())
            painter.setOpacity(1.)
        body_bounds = self.rect()
        if self.portal:
            painter.save()
            painter.setClipRect(self.portal.clip(self))
            self.paint_front(painter)
            painter.restore()
        elif self.descent is None:
            front = self.paint_front(painter)
            if not self.bench:
                body_bounds = front
        else:
            self.descent.paint(painter, self, corner)
        painter.end()
        self._body_bounds = body_bounds
        self._logical_hit_image = None
        self._body_region = None
        if refresh_hover_area and self.mode == "hover":
            self.hover_area = self.body_region
        self.effects.layout(self)
        area = self.display.availableGeometry().translated(-self.pos()).intersected(self.rect())
        media_region = self.layout_media(area)
        if self.owner:
            width = min(180, self.fontMetrics().horizontalAdvance(self.owner)+16)
            cx = clamp(self.origin.x(), area.left()+width/2, area.right()-width/2)
            anchor = self.media_hover_bridge.top() if not self.media_hover_bridge.isEmpty() else self.body_region.boundingRect().top()
            if not self.effects.target.isEmpty():
                anchor = min(anchor, self.effects.target.top())
            if self.portal:
                anchor = round(area.bottom()-6-self.rig.standing_height)
            top = max(1, area.top()+1, anchor-25)
            self.name_rect = QRect(round(cx-width/2), top, width, 22)
        self._input_extras = None if self.portal else (
            QRegion(self.name_rect) | QRegion(self.effects.target.toAlignedRect()) | media_region)
        if self.owner or self.portal:
            painter = self.overlay_painter()
            self.paint_overlays(painter)
            painter.end()
        painted = body_bounds.united(self.effects.target.toAlignedRect())
        if self.owner:
            painted = painted.united(self.name_rect.adjusted(-1, -1, 1, 1))
        self._painted_bounds = painted.intersected(self.rect())
        # Windows layered windows already pass through zero-alpha pixels.
        # Cocoa and X11 need an explicit shape for native pointer routing.
        if self.native_shape:
            set_visible_shape(self, visible_region(self.frame, self.size()) | media_region)
            self.update()
        else:
            self.update(previous_bounds.united(self._painted_bounds))

    def paint_front(self, painter):
        painter.save()
        painter.translate(self.origin)
        painter.setTransform(self.basis(), True)
        sprite = self.rig.paint(painter)
        bounds = painter.worldTransform().mapRect(sprite).toAlignedRect().adjusted(-1, -1, 1, 1)
        if self.rig.carrying:
            draw_packet(painter, self)
            bounds = self.rect()
        painter.restore()
        return bounds.intersected(self.rect())

    def carry_files(self, carrying):
        if self.rig.carrying == carrying:
            return
        self.rig.carrying = carrying
        if carrying:
            self.rig.carry_side = max(ROSTER[self.rig.name].hand_sides, key=lambda i: self.rig.palm(i).x())
            if self.desktop:
                self.desktop.drop_duet(self)
            if self.mode in ("dance", "hover"):
                self.mode = "walk"
                self.rig.walk(True)
            self.waiting_for_duet = False
        self.file_press = None
        self.redraw()

    @staticmethod
    def dropped_paths(mime):
        if mime.hasFormat("application/x-ark-desktop-pet-file-shelf") or not mime.hasUrls():
            return []
        urls = mime.urls()
        return [url.toLocalFile() for url in urls] if all(url.isLocalFile() for url in urls) else []

    def dragEnterEvent(self, event):
        if self.desktop and not self.portal and self.dropped_paths(event.mimeData()):
            self.file_drag_over = self.input_contains(event.position().toPoint())
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dragMoveEvent(self, event):
        self.file_drag_over = not self.portal and self.input_contains(event.position().toPoint())
        if self.file_drag_over and self.desktop and self.dropped_paths(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.file_drag_over = False
        event.accept()

    def dropEvent(self, event):
        self.file_drag_over = False
        paths = self.dropped_paths(event.mimeData())
        if (self.desktop and not self.portal and self.input_contains(event.position().toPoint())
                and paths and self.desktop.files.drop(self, paths)):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def activate_media(self, index):
        message = send_media(index, self)
        if message:
            QToolTip.showText(QCursor.pos(), message, self.buttons[index])

    def layout_media(self, area):
        region = QRegion()
        self.media_hover_bridge = QRect()
        if self.mode != "hover" or self.menu_open or self.rig.carrying:
            for button in self.buttons:
                button.hide()
            return region
        # Anchor to the head as it was on hover entry. Moving ears and raised
        # hands then cannot shift the controls while the pointer approaches.
        body = self.hover_area.boundingRect()
        size = MEDIA_BUTTON_SIZE
        width = size*len(self.buttons)
        left = round(clamp(self.origin.x()-width/2, area.left(), area.right()+1-width))
        crown = body.top()+.10*body.height()-4
        if not self.effects.target.isEmpty():
            crown = max(crown, self.effects.target.bottom()+size/2+3)
        top = round(clamp(crown-size/2, area.top()+(26 if self.owner else 0), area.bottom()+1-size))
        # This corridor only keeps the row open. Desktop clicks between the
        # character and the buttons still pass through transparent pixels.
        bridge_bottom = max(top+size, body.top()+round(body.height()*.48))
        self.media_hover_bridge = QRect(left, top, width, bridge_bottom-top)
        for i, button in enumerate(self.buttons):
            t = clamp((self.hover_time - .28 - .075*i)/.19, 0., 1.)
            if t == 0.:
                button.hide()
                continue
            rect = QRect(left+i*size, top, size, size)
            button.setGeometry(rect)
            if button.pop_progress != t:
                button.pop_progress = t
                button.update()
            button.show()
            region |= QRegion(rect)
        return region

    def paintEvent(self, event):
        self.blit_frame(self)

    @staticmethod
    def blit_frame(widget):
        painter = QPainter(widget)
        # Replace the previous frame, including pixels that became transparent.
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.drawImage(0, 0, widget.frame)
        painter.end()

    def paint_overlays(self, painter):
        if self.portal:
            painter.save()
            painter.setClipRect(self.portal.clip(self))
            # Reveal the sender's whole name after the visitor crosses the plane.
            edge = self.name_rect.left() if self.portal.visible_side > 0 else self.name_rect.right()
            clearance = self.portal.visible_side*(self.x()+edge-self.portal.x)
            painter.setOpacity(smooth(clearance/12.))
            self.paint_badge(painter, self.name_rect)
            painter.restore()
            self.portal.paint(painter, self)
        else:
            self.paint_badge(painter, self.name_rect)

    def paint_badge(self, painter, rect):
        if self.owner:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(30, 30, 35, 218))
            painter.drawRoundedRect(rect, 9, 9)
            painter.setPen(Qt.white)
            name = self.fontMetrics().elidedText(self.owner, Qt.ElideRight, rect.width()-12)
            painter.drawText(rect, Qt.AlignCenter | Qt.TextSingleLine, name)

    def mouseMoveEvent(self, event):
        if self.portal or self.mode in ("cross", "exit", "enter"):
            return
        if self.file_press is not None:
            if not (event.buttons() & Qt.LeftButton):
                self.file_press = None
            elif (event.globalPosition()-self.file_press).manhattanLength() >= QApplication.startDragDistance():
                self.file_press = None
                self.desktop.files.take_from_hand(self)
            return
        if self.mode in ("rest", "perch"):
            if self.rest_press is not None and self.is_rest_drag(event.globalPosition()):
                self.rest_press = None
            self.setCursor(Qt.PointingHandCursor)
        elif self.mode not in ("held", "flip", "rise"):
            close = self.pick_grip(event.position()) is not None
            self.setCursor(Qt.OpenHandCursor if close else Qt.ArrowCursor)

    def over_packet(self, position):
        hit = self.basis().mapRect(packet_rect(self).adjusted(-6, -6, 6, 6)).translated(self.origin)
        return hit.contains(position)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.portal or self.mode in ("cross", "exit", "enter"):
            return
        if self.rig.carrying and self.desktop:
            if self.over_packet(event.position()):
                self.file_press = event.globalPosition()
                event.accept()
                return
        if self.descent or self.mode == "flip":
            return
        if self.effects.click(self, event.position()):
            event.accept()
            return
        if self.mode in ("rest", "perch"):
            self.rest_press = event.globalPosition()
            event.accept()
            return
        if self.mode == "rise":
            return
        target = self.pick_grip(event.position())
        if target is None:
            return
        self.interactionStarted.emit()
        self.grip, self.side = target
        if self.window_seating_enabled:
            visible_windows(screen=self.display)  # Start the native query before the first drag frame.
        if self.grip == LEG:
            lever = self.rig.flip_center() - self.rig.grip_point(LEG, self.side)
            self.turn_sign = 1 if self.facing*lever.x() >= 0 else -1
            if abs(self.angle) > .6:
                self.turn_sign = math.copysign(1., self.angle)
        self.last_cursor = event.globalPosition()
        self.grab_start = QPointF(self.last_cursor)
        self.grip_offset = self.root + self.held_offset() - self.last_cursor
        self.velocity = QPointF()
        self.grip_speed = 0.
        if self.mode == "walk":
            self.rig.walk(False)
        self.mode = "held"
        self.startle = .48
        self.setCursor(Qt.ClosedHandCursor)
        self.grabMouse()

    def cancel_pointer_interaction(self):
        self.grab_start = self.rest_press = self.file_press = None
        self.file_drag_over = False
        if self.mouseGrabber() is self:
            self.releaseMouse()
        self.unsetCursor()

    def is_rest_drag(self, position):
        return (position-self.rest_press).manhattanLength() >= QApplication.startDragDistance()

    def drop_lifted_files(self, cursor):
        if self.grip != LEG or not self.desktop:
            return
        has_board = not self.rig.clipboard_dropped and not self.rig.clipboard_image.isNull()
        lifted = self.grab_start is not None and self.grab_start.y()-cursor.y() >= 18*self.size_percent/100
        if (self.rig.carrying or has_board) and (lifted or abs(self.angle) >= math.pi/4):
            self.desktop.files.drop_from_hand(self)

    def mouseReleaseEvent(self, event):
        if self.file_press is not None:
            self.file_press = None
            event.accept()
            return
        if self.mode in ("rest", "perch") and event.button() == Qt.LeftButton:
            if self.rest_press is not None and not self.is_rest_drag(event.globalPosition()):
                if self.mode == "perch":
                    self.start_window_descent()
                else:
                    self.start_rise()
            self.rest_press = None
            event.accept()
            return
        if event.button() == Qt.LeftButton and self.mode == "held":
            self.releaseMouse()
            self.unsetCursor()
            cursor = event.globalPosition()
            if cursor != self.last_cursor:
                self.display = QApplication.screenAt(cursor.toPoint()) or self.display
                self.place_held(cursor + self.grip_offset, self.display.availableGeometry().bottom()-6)
            self.drop_lifted_files(cursor)
            offer = self.drag_window_offer(wait=True)
            self.clear_window_highlight()
            if offer:
                seat, self.display, _ = offer
                self.start_perch(seat)
                return
            self.mode = "fall"
            self.release_angle = self.angle
            self.fall_time = 0.

    def switch_role(self, name):
        if name != self.rig.name:
            try:
                replacement = Rig(name, self.size_percent/100)
            except (RuntimeError, OSError) as error:
                QMessageBox.warning(self, "角色切换失败", str(error))
                return
            if self.mode in ("rest", "perch"):
                replacement.sit()
            elif self.mode != "walk":
                replacement.walk(False)
            fallen = self.desktop.files.fallen_packets.get(self) if self.desktop else None
            if fallen and fallen.clipboard:
                self.desktop.files.clear_fallen_packet(self)
            elif fallen:
                replacement.clipboard_dropped = not replacement.clipboard_image.isNull()
            replacement.step(.30 if self.mode in ("rest", "perch") else 0., self.side, self.weight, self.angle*self.facing,
                             self.air, self.leg_lag, 0., self.face_override or 0, grip=self.grip)
            self.effects.clear(self)
            self.effects = OperatorEffects()
            previous, self.rig = self.rig, replacement
            if previous.carrying:
                self.rig.carrying = True
                self.rig.carry_side = max(ROSTER[name].hand_sides, key=lambda i: self.rig.palm(i).x())
            previous.close()
            if self.mode == "held":
                self.root = QPointF(QCursor.pos()) + self.grip_offset - self.held_offset()
            if self.mode == "perch":
                self.refresh_perch()
                if self.window_seat:
                    self.place_on_window()
            if self.mode == "rest":
                self.refit_solo_bench()
                self.place_on_bench(self.rest_area())
            self.setWindowTitle(name)
            if self.desktop and self is self.desktop.home:
                self.desktop.net.role = name
                self.desktop.net.refresh_profile()
            self.hands = self.hover_time = 0.
            self.redraw(refresh_hover_area=True)
        self.leave_time = 0.

    def select_home_role(self, name):
        self.switch_role(name)
        if self.rig.name == name:
            self.settings.setValue("role", name)

    @property
    def menu_open(self):
        return self._menu_open or self.role_picker is not None

    @property
    def can_switch_role(self):
        return self.descent is None and self.mode not in ("flip", "rise")

    def show_role_picker(self):
        if self.role_picker is not None or not self.can_switch_role:
            return
        picker = RolePicker(self.rig.name, self.display.availableGeometry(), self)
        self.role_picker = picker

        def finish(result):
            self.role_picker = None
            if result == QDialog.Accepted and self.can_switch_role:
                self.select_home_role(picker.role)
            picker.deleteLater()

        picker.finished.connect(finish)
        picker.show()

    def update_hover(self, cursor, dt):
        if self.mode not in ("walk", "hover"):
            return
        local = self.mapFromGlobal(cursor.toPoint())
        over_body = self.input_contains(local)
        if self.rig.carrying and self.desktop:
            over_body |= self.desktop.files.over_shelf(self, cursor.toPoint())
        if self.mode == "walk":
            if self.skip_hover:
                if over_body and not self.menu_open:
                    return
                self.skip_hover = False
            if not (over_body or self.menu_open):
                return
            self.mode = "hover"
            self.rig.walk(False)
            self.hover_area = self.body_region
            self.hover_time = 0.
            self.leave_time = 0.
        if (over_body or self.hover_area.contains(local) or self.media_hover_bridge.contains(local)
                or self.menu_open or any(b.isDown() for b in self.buttons)):
            self.leave_time = 0.
            if not self.menu_open:
                self.hover_time = min(1.2, self.hover_time + dt)
        else:
            self.leave_time += dt
            if self.leave_time >= .30:
                self.mode = "walk"
                self.rig.walk(True)

    def contextMenuEvent(self, event):
        if self.portal or self.mode in ("cross", "exit", "enter"):
            return
        if self.desktop and self.rig.carrying and self.over_packet(QPointF(event.pos())):
            parcel = self.desktop.files.parcel_in_hand(self)
            if parcel:
                menu = QMenu(self)
                if parcel.shelf.resume_action.isVisible():
                    menu.addAction(parcel.shelf.resume_action)
                menu.addAction(parcel.shelf.save_action)
                menu.exec(event.globalPos())
                menu.deleteLater()
                return
        self.interactionStarted.emit()
        if self.mode == "dance":
            self.mode = "hover"
            self.dance_blend = 0.
        self._menu_open = True
        menu = QMenu(self)
        rest = menu.addAction("坐下休息")
        flip = menu.addAction("后空翻")
        for action in (rest, flip):
            action.setEnabled(self.mode in ("walk", "hover"))
        send_home = None
        if self.owner:
            send_home = menu.addAction("送回主人身边")
        else:
            self.add_dance_actions(menu)
            if self.desktop:
                self.desktop.add_recall_action(menu)
            menu.addSeparator()
            self.add_pet_settings(menu.addMenu("设置"))
            menu.addAction("退出桌宠", QApplication.quit)
        selected = menu.exec(event.globalPos())
        self._menu_open = False
        if selected == rest:
            self.start_rest()
        elif selected == flip:
            self.start_flip()
        elif send_home is not None and selected == send_home:
            self.sendHome.emit()
        menu.deleteLater()

    def add_dance_actions(self, menu):
        if sys.platform in ("darwin", "win32") or sys.platform.startswith("linux"):
            dance = menu.addAction("随音乐起舞")
            dance.setCheckable(True)
            dance.setChecked(self.music is not None and not self.music.stop_event.is_set())
            dance.triggered.connect(self.toggle_music)
            if dance.isChecked():
                state = self.music.state
                recent = time.monotonic()-state.audible < 1.
                label = f"约 {60/state.period:.0f} BPM" if recent and state.locked else ("正在听节拍" if recent else "等待系统播放音乐")
                if recent:
                    label += f" · {state.mood} · {state.section}"
                menu.addAction(label).setEnabled(False)

    def add_pet_settings(self, menu):
        roles = menu.addAction("切换干员…")
        roles.setEnabled(self.can_switch_role)
        roles.triggered.connect(self.show_role_picker)
        sizes = menu.addMenu("人物大小")
        sizes.setEnabled(self.descent is None)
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
        moves = menu.addMenu("舞步")
        group = QActionGroup(moves)
        for name in ("自动编舞", *REFERENCE_MOVES, *SOFT_MOVES, *REAR_MOVES, *STAGE_MOVES, *FOOTWORK_MOVES, "应援跳", "交替挥手", "轻轻摇头", "点步摆臂", "乐句转身"):
            action = moves.addAction(name)
            group.addAction(action)
            action.setCheckable(True)
            action.setChecked(self.dance_choice == name)
            action.triggered.connect(lambda checked, move=name: setattr(self, "dance_choice", move))
        self.add_window_seating_action(menu)
        if self.desktop:
            self.desktop.add_network_settings(menu.addMenu("局域网穿屏"), settings_menu=menu)
        self.add_autostart_action(menu)

    @property
    def window_seating_enabled(self):
        home = self.desktop.home if self.desktop else self
        return home._window_seating_enabled

    def add_window_seating_action(self, menu):
        action = menu.addAction("允许坐上窗沿")
        action.setCheckable(True)
        action.setChecked(self.window_seating_enabled)
        action.triggered.connect(self.set_window_seating_enabled)

    def set_window_seating_enabled(self, enabled):
        self._window_seating_enabled = enabled
        self.settings.setValue("windowSeatingEnabled", enabled)
        if not enabled:
            pets = (self, *self.desktop.guests.values()) if self.desktop else (self,)
            for pet in pets:
                pet.clear_window_highlight()
                if pet.perch_suspended:
                    pet.leave_window()
                elif pet.mode == "perch":
                    pet.start_window_descent()

    def add_autostart_action(self, menu):
        action = menu.addAction("开机启动")
        action.setCheckable(True)
        try:
            action.setChecked(autostart.is_enabled())
        except (OSError, ValueError) as error:
            action.setText("开机启动（无法读取）")
            action.setEnabled(False)
            action.setToolTip(str(error))
            return
        action.triggered.connect(self.set_autostart)

    def set_autostart(self, enabled):
        try:
            autostart.set_enabled(enabled)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "无法更改开机启动", str(error))

    def stop_music(self):
        if self.music:
            self.music.stop_event.set()

    def toggle_music(self, enabled):
        if not enabled:
            self.stop_music()
            return
        if self.music and self.music.thread.is_alive():
            return
        self.music = MusicInput(self.rig.api)
        self.music.thread.start()

    def dance_travel_bounds(self, reach):
        area = self.display.availableGeometry()
        margin = min(self.edge_span(), area.width()*.5)
        # Reserve room for the silhouette without moving a dancer that
        # started inside the margin. Keep the entire routine near its start.
        home = self.dance_home_x
        left = max(home-reach, min(home, area.left()+margin))
        right = min(home+reach, max(home, area.right()+1-margin))
        return left, right

    def advance_dance_travel(self, previous, beat, weight, blend):
        if weight < .0001:
            return 0.
        start = self.rig.dance_travel(previous % 8.)
        delta = self.rig.dance_travel(beat)-start
        reach = self.rig.dance_travel(4.)
        left, right = self.dance_travel_bounds(reach)
        available = right-self.root.x() if delta*self.facing >= 0. else self.root.x()-left
        remaining = reach-start if delta >= 0. else start
        if remaining > .0001:
            weight *= clamp(available/remaining, 0., 1.)
        # Integrate only the moving step. Fading its weight, changing size or
        # resetting a phrase mid-dance therefore cannot spring back to home.
        self.root.setX(self.root.x()+self.facing*delta*weight*blend)
        return weight

    def approach_dance(self, target_x, dt, floor):
        if self.mode not in ("walk", "dance") or self.menu_open:
            return False
        if self.mode == "dance":
            period = self.music.state.period if self.music else .55
            if self.dance_tick(dt, self.last_time, floor, state=Rhythm(period=period), choice=self.dance_move):
                return False
        distance = target_x-self.root.x()
        stride = self.rig.walk_speed*dt
        arrived = abs(distance) <= stride
        if abs(distance) > .01:
            self.facing = 1 if distance > 0 else -1
        if self.waiting_for_duet != arrived:
            self.rig.walk(not arrived)
        self.waiting_for_duet = arrived
        self.root.setX(target_x if arrived else self.root.x()+self.facing*stride)
        face = self.face_override if self.face_override is not None else 0
        self.rig.step(dt, self.side, 0., 0., face=face)
        self.root.setY(floor+self.ground_offset())
        self.redraw()
        return arrived

    def dance_tick(self, dt, now, floor, *, state=None, beat=None, choice=None):
        if self.rig.carrying or self.file_drag_over:
            return False
        external = state is not None
        if not external and self.music is None and self.mode != "dance":
            return False
        if not external:
            state = self.music.state if self.music and not self.music.stop_event.is_set() else Rhythm()
        playing = now-state.audible < .85
        if self.mode != "dance":
            if self.mode != "walk" or not playing or self.menu_open:
                return False
            if not external:
                self.interactionStarted.emit()
            self.waiting_for_duet = False
            self.rig.walk(False)
            self.mode = "dance"
            self.dance_beats = state.beats(now) % 1 if beat is None else beat
            self.move_start = 0.
            self.rear_move, self.rear_depth = None, 0.
            self.dance_seed = random.getrandbits(32)
            self.footwork_phase = 0.
            self.dance_home_x = self.root.x()
            self.turn_start = -math.inf
            self.dance_move = "点步摆臂"
            self.dance_blend = self.dance_steps = self.dance_accent = 0.
            self.dance_phrase = None
            self.move_weights = [0.]*len(WEIGHTED_MOVES)
        finishing_turn = 0. < self.dance_beats-self.turn_start < 2.5
        self.dance_blend = clamp(self.dance_blend + (dt/.36 if playing or finishing_turn else -dt/.40), 0., 1.)
        if not self.dance_blend:
            self.mode = "walk"
            self.rig.walk(True)
            return False
        # Ease into the predicted phase instead of snapping the limbs when tempo locks.
        previous = self.dance_beats
        if beat is None:
            self.dance_beats += dt/state.period
            if playing and state.locked:
                error = math.remainder(state.beats(now)-self.dance_beats, 1.)
                self.dance_beats += error*(1.-math.exp(-5.*dt))
        else:
            self.dance_beats = beat
        phrase = math.floor(self.dance_beats/4.)
        requested = self.dance_choice if choice is None else choice
        shared_choice = choice is not None and choice != "自动编舞"
        auto = requested == "自动编舞"
        change = phrase != self.dance_phrase or (shared_choice and requested != self.dance_move)
        if change:
            self.dance_phrase = phrase
            downbeat = phrase*4
            selected, self.turn_start = schedule_move(state, phrase, requested, self.dance_move,
                                                       self.move_start, self.turn_start, playing, seed=self.dance_seed)
            if selected != self.dance_move:
                self.dance_move = selected
                self.move_start = downbeat
                if selected in EIGHT_BEAT_MOVES:
                    self.footwork_phase = 0.
                    if selected == "并步横移" and beat is None:
                        reach = self.rig.dance_travel(4.)
                        left, right = self.dance_travel_bounds(reach)
                        ahead = right-self.root.x() if self.facing > 0 else self.root.x()-left
                        behind = self.root.x()-left if self.facing > 0 else right-self.root.x()
                        if ahead < reach-.01 and behind > ahead:
                            self.footwork_phase = 4.
        if change or shared_choice:
            self.dance_target = float(state.locked and state.energy > .48)
            if (auto or shared_choice) and (state.lyrical or state.calm):
                self.dance_target *= .25
        self.dance_steps += (float(state.locked and playing)-self.dance_steps)*(1.-math.exp(-4.*dt))
        self.dance_accent += (self.dance_target-self.dance_accent)*(1.-math.exp(-4.*dt))
        for i, name in enumerate(WEIGHTED_MOVES):
            target = float(name == self.dance_move)
            self.move_weights[i] += (target-self.move_weights[i])*(1.-math.exp(-6.*dt))
        cheer, wave, forehead, diagonal, salute, quiet, travel, knee, curtsy, flower, *stage = self.move_weights
        tracks = (forehead, diagonal, salute)
        start = self.move_start-self.footwork_phase
        pose = ((self.dance_beats-start) % 8, smooth(self.dance_blend),
                self.dance_steps, self.dance_accent, cheer, wave)
        face = self.face_override if self.face_override is not None else DANCE_AUTO_FACE
        # Finish the weight transfer and unwind to the same facing before
        # the next phrase. A hand-picked dance never acquires surprise turns.
        # Turn in during the first beat and out during the last. Keep the
        # reverse pose moving on the shared clock while a manual switch fades.
        rear_target = 0.
        if self.dance_move in REAR_MOVES:
            self.rear_move = self.dance_move
            count = (self.dance_beats-self.move_start) % 8.
            rear_target = min(1., count, 8.-count)*self.dance_blend
        self.rear_depth += clamp(rear_target-self.rear_depth, -4.*dt, 4.*dt)
        rear_pose = None
        if self.rear_depth > .0001:
            cycle = 2. if self.rear_move == "背身踏拍" else 4.
            rear_pose = (self.rear_move, self.dance_beats/cycle, .5*self.rear_depth)
        turn = (self.dance_beats-self.turn_start)/2.5
        travel = self.advance_dance_travel(previous-start, pose[0], travel, pose[1]*(1.-quiet))
        lift = self.rig.step(dt, self.side, 0., 0., face=face, dance=pose, tracks=tracks,
                             turn=turn if 0. < turn < 1. else None, quiet=quiet, footwork=(travel, knee),
                             soft=(curtsy, flower), stage=stage, rear_pose=rear_pose)
        self.root.setY(floor+self.ground_offset()-lift)
        self.redraw()
        return True

    def leave_bench(self):
        if self.bench:
            del self.bench.occupants[self.facing]
            self.bench = None
        self.rest_until = None

    def seat_margins(self):
        left, right, above, below = self.rig.seat_bounds
        if self.facing < 0:
            left, right = right, left
        pad = 4.
        pelvis = 6.*self.size_percent/100
        if self.owner:
            half_badge = min(180, self.fontMetrics().horizontalAdvance(self.owner)+16)/2
            left, right = max(left, half_badge), max(right, half_badge)
            above += 25
        return left+pad, right+pad, above+pelvis+pad, max(0., below-pelvis)+pad

    def drag_window_offer(self, wait=False):
        if self.mode != "held" or not self.window_seating_enabled:
            return None
        hip = self.root + self.basis().map(self.rig.hip())
        screen = QApplication.screenAt(hip.toPoint())
        if screen is None:
            return None
        height_limit = screen.geometry().height() * .10
        seat = find_seat(visible_windows(wait=wait, screen=screen), screen.availableGeometry(),
                         self.seat_margins(), hip.x(), near_y=hip.y(), max_dy=height_limit,
                         max_dx=24.*self.size_percent/100)
        if seat:
            proximity = 1. - abs(hip.y()-seat.point.y())/height_limit
            return seat, screen, smooth(proximity)
        return None

    def update_window_highlight(self):
        offer = self.drag_window_offer()
        if offer is None:
            self.clear_window_highlight()
            return
        if self.window_highlight is None:
            self.window_highlight = WindowHighlight(self, pet_window_flags())
        self.window_highlight.set_target(*offer)

    def clear_window_highlight(self):
        if self.window_highlight is not None:
            self.window_highlight.clear()

    def hideEvent(self, event):
        self.effects.clear(self)
        self.clear_window_highlight()
        super().hideEvent(event)

    def start_perch(self, seat):
        self.interactionStarted.emit()
        self.window_seat = seat
        self.perch_fraction = (seat.point.x()-seat.rect.left())/seat.rect.width()
        self.perch_start = self.root + self.basis().map(self.rig.hip())
        self.perch_angle = math.remainder(self.angle, math.tau)
        self.perch_hold = self.weight, self.air, self.leg_lag, self.hands
        travel = seat.point-self.perch_start
        distance = math.hypot(travel.x(), travel.y())/self.rig.standing_height
        self.perch_duration = .34 + .14*min(1., distance) + .24*abs(self.perch_angle)/math.pi
        self.perch_progress = self.perch_beat = self.perch_amplitude = 0.
        self.perch_release_pending = False
        self.perch_poll = time.monotonic()+.10
        self.rest_press = None
        self.mode = "perch"
        self.host_layer.sync(self, seat.window_id)
        self.hover_time = self.spin = self.leg_rate = 0.
        self.rig.sit(self.perch_duration)
        self.setCursor(Qt.PointingHandCursor)
        self.redraw()

    def refresh_perch(self):
        # Other windows matter when choosing a new seat. Once attached, only
        # the host geometry decides where the pet sits; the OS handles cover.
        window_id = self.window_seat.window_id
        margins = self.seat_margins()
        best = None
        seen = False
        filled_screen = None
        for screen in (self.display, *(s for s in self.display.virtualSiblings() if s != self.display)):
            host = next((w for w in visible_windows(screen=screen) if w.id == window_id), None)
            if host is None:
                continue
            seen = True
            area = screen.availableGeometry()
            # A full-screen or maximized host replaces the perch. Allow a
            # couple of logical pixels for frame insets and DPI rounding.
            if filled_screen is None and host.rect.contains(area.adjusted(2, 2, -2, -2)):
                filled_screen = screen
            x = host.rect.left()+host.rect.width()*self.perch_fraction
            seat = find_seat([host], area, margins, x)
            if seat:
                distance = abs(seat.point.x()-x)
                if best is None or distance < best[0]:
                    best = distance, seat, screen
                if distance == 0:
                    break
        if best:
            _, seat, self.display = best
            self.perch_start += seat.point - self.window_seat.point
            self.window_seat = seat
            if self.perch_suspended:
                self.perch_suspended = False
                self.place_on_window()
                self.redraw()
                self.show()
            self.host_layer.sync(self, window_id)
        elif filled_screen is not None:
            self.display = filled_screen
            self.leave_window()
        elif seen or window_exists(window_id):
            if not self.perch_suspended:
                self.perch_suspended = True
                self.hide()
        else:
            self.leave_window()

    def detach_window(self):
        self.window_seat = None
        self.host_layer.sync(self, 0)
        if self.perch_suspended:
            self.perch_suspended = False
            self.show()

    def place_on_window(self):
        p = self.perch_progress
        t = smooth(p/.80)
        hip = self.window_seat.point - QPointF(0., 6.*self.size_percent/100)
        pos = self.perch_start*(1.-t) + hip*t
        if p < 1.:
            # Clear the lip, take the weight on the seat, then release the small compression.
            factor = self.size_percent/100
            clearance = self.window_seat.point.y()-self.display.availableGeometry().top()-self.seat_margins()[2]
            lift = min(8.*factor, max(0., clearance))
            pos.setY(pos.y() - lift*smooth(p/.56)*(1.-smooth((p-.56)/.23))
                     + 2.8*factor*self.perch_contact())
        self.root = pos - self.basis().map(self.rig.hip())

    def perch_contact(self):
        p = self.perch_progress
        return smooth((p-.65)/.16)*(1.-smooth((p-.81)/.19))

    def advance_perch(self, dt, now):
        if now >= self.perch_poll:
            self.perch_poll = now+.10
            self.refresh_perch()
        if self.mode != "perch" or self.perch_suspended:
            return
        self.perch_progress = min(1., self.perch_progress+dt/self.perch_duration)
        source = self.desktop.home.music if self.owner and self.desktop else self.music
        state = source.state if source and not source.stop_event.is_set() else Rhythm()
        audible = now-state.audible < .85
        target = (.45+.55*clamp(state.energy, 0., 1.)) if audible else 0.
        self.perch_amplitude += (target-self.perch_amplitude)*(1.-math.exp(-6.*dt))
        self.perch_beat += dt/state.period
        if audible and state.locked:
            error = math.remainder(state.beats(now)-self.perch_beat, 1.)
            self.perch_beat += error*(1.-math.exp(-5.*dt))
        p = self.perch_progress
        swing = math.sin(math.pi*self.perch_beat)*self.perch_amplitude*smooth((p-.68)/.32)
        face = self.face_override if self.face_override is not None else (4 if self.rig.name == "阿米娅" else 0)
        release = 1.-smooth(p/.74)
        weight, air, lag, hands = self.perch_hold
        self.weight, self.air, self.leg_lag, self.hands = weight*release, air*release, lag*release, hands*release
        self.angle = self.perch_angle*(1.-smooth(p/.80))
        self.rig.step(dt, self.side, self.weight, self.angle*self.facing, self.air, self.leg_lag,
                      face=face, hands=smooth(self.hands)*(1.-self.weight),
                      grip=self.grip, seat_swing=swing)
        self.place_on_window()
        if self.perch_release_pending and self.perch_progress == 1.:
            self.start_window_descent()

    def leave_window(self, jump=False):
        if self.descent:
            self.descent.release(self)
        self.detach_window()
        self.rest_press = None
        self.unsetCursor()
        self.mode, self.grip, self.side = "fall", CHEST, 0
        self.release_angle = self.angle
        self.fall_time = self.spin = self.grip_speed = self.leg_lag = self.leg_rate = 0.
        self.weight = self.air = .9
        self.velocity = QPointF(90.*self.facing, -175.)*(self.size_percent/100) if jump else QPointF()
        self.rig.walk(False)
        self.skip_hover = True
        self.next_rest = time.monotonic()+random.uniform(120, 240)

    def start_window_descent(self):
        if self.perch_progress < 1.:
            self.perch_release_pending = True
            return
        self.descent = WindowDescent(self)
        self.mode, self.grip, self.side = "unperch", CHEST, 0
        self.hands = self.angle = 0.
        self.unsetCursor()

    def advance_window_descent(self, dt, now):
        if now >= self.perch_poll:
            self.perch_poll = now+.10
            self.refresh_perch()
        if self.mode != "unperch" or self.perch_suspended:
            return
        self.descent.advance(self, dt)
        if self.descent.time >= self.descent.jump_time:
            self.leave_window(jump=True)

    def start_rise(self):
        self.mode = "rise"
        self.rest_until = None
        self.rig.walk(True)
        self.skip_hover = True
        self.unsetCursor()

    def walk_to_rest(self, now, area, stride):
        if self.desktop and now >= self.join_after:
            vacancy = self.desktop.nearest_seat(self, area)
            if vacancy:
                bench, side = vacancy
                distance = bench.seat_x(side)-self.root.x()
                if abs(distance) <= stride+1:
                    self.start_rest(bench, automatic=True)
                    return True
                self.facing = 1 if distance > 0 else -1
                return False
        if now >= self.next_rest:
            self.start_rest(automatic=True)
            return True
        return False

    def start_rest(self, bench=None, automatic=False):
        if self.mode not in ("walk", "hover"):
            return
        area = self.display.availableGeometry()
        if bench is None:
            bench = Bench(self, area)
        else:
            side = bench.vacancy()
            if side is None:
                return
            self.facing = side
            self.raise_()
        self.bench = bench
        bench.occupants[self.facing] = self
        self.rest_until = time.monotonic()+random.uniform(60, 300) if automatic or self.owner else None
        self.interactionStarted.emit()
        self.mode = "rest"
        self.rest_progress = 0.
        self.rest_press = None
        self.angle = self.spin = self.hover_time = 0.
        self.sit_start_x = self.root.x()
        self.rest_x = bench.seat_x(self.facing)
        self.rig.sit()
        self.setCursor(Qt.PointingHandCursor)
        self.advance_rest(0., area)
        self.redraw()

    def rest_area(self):
        # A seated rig origin may sit below the display; the bench stays on its floor.
        return self.display.availableGeometry()

    def refit_solo_bench(self):
        if len(self.bench.occupants) == 1:
            replacement = Bench(self, self.rest_area())
            self.bench.rect = replacement.rect
            self.rest_x = self.bench.seat_x(self.facing)

    def place_on_bench(self, area):
        floor = self.rest_floor = area.bottom()-6
        factor = self.size_percent/100
        # The seat contacts the underside of the pelvis; its centre is about
        # a tenth of the way down the transparent sprite.
        self.bench_rect = self.bench.rect
        self.bench_rect.moveLeft(clamp(self.bench_rect.left(), area.left(), area.right()+1-self.bench_rect.width()))
        self.rest_x = self.bench.seat_x(self.facing)
        self.bench_rect.moveBottom(floor)
        seat_height = .90*self.bench_rect.height()
        blend = smooth(self.rest_progress)
        hip = self.rig.hip()
        grounded = floor+self.rig.support()[2]
        seated = floor-seat_height-6.*factor-hip.y()
        start_x = self.sit_start_x if self.mode == "rest" else self.rest_x
        x = start_x + (self.rest_x-start_x-self.facing*hip.x())*blend
        self.root = QPointF(x, grounded+(seated-grounded)*blend)

    def advance_rest(self, dt, area):
        delta = dt/.26
        self.rest_progress = clamp(self.rest_progress + (delta if self.mode == "rest" else -delta), 0., 1.)
        self.hands = max(0., self.hands-delta)
        face = self.face_override if self.face_override is not None else (4 if self.rig.name == "阿米娅" else 0)
        self.rig.step(dt, self.side, 0., 0., face=face, hands=smooth(self.hands))
        self.place_on_bench(area)
        if self.mode == "rise" and self.rest_progress == 0.:
            self.leave_bench()
            self.mode = "walk"
            now = time.monotonic()
            self.join_after = now+30
            self.next_rest = now+random.uniform(120, 240)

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
        face = self.face_override
        if face is None:
            face = 4 if self.rig.name == "阿米娅" else 1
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
        target = (self.grip_speed / 750. + math.sin(self.angle) * .75) * self.facing if held else 0.
        self.leg_rate += (42 * (clamp(target, -1., 1.) - self.leg_lag) - 6 * self.leg_rate) * dt
        self.leg_lag += self.leg_rate * dt
        air_target = 1. if held else .25 if self.mode == "fall" else 0.
        self.air += (air_target - self.air) * (1 - math.exp(-9 * dt))
        impact = 0.
        if self.mode == "land":
            self.land_time += dt
            phase = min(1., self.land_time / .36)
            impact = self.land_strength * math.sin(math.pi * phase) * (1. - .4 * phase)
            duration = (LEG_RECOVERY[-1][0] if self.grip == LEG else
                        CHEST_RECOVERY[-1][0] if self.grip == CHEST else .36)
            if self.land_time >= duration:
                self.mode = "walk"
                self.rig.walk(True)
        if self.face_override is not None:
            return impact, self.face_override
        if self.rig.name == "阿米娅":
            if self.mode == "land" and self.land_time < .12:
                return impact, 6  # Soft blink on contact.
            if held and self.startle > .32:
                return impact, 5  # A brief upward glance at pickup.
            return impact, 4      # Relaxed smile with the authored eye animation.
        face = 0
        if self.mode == "land" and self.land_time < .16:
            face = 3
        elif self.mode == "fall" or (held and self.startle > 0.):
            face = 2
        elif held or self.mode == "land":
            face = 1
        return impact, face

    def advance_swing(self, dt, held):
        previous_angle = self.angle
        if self.grip == LEG and held:
            lever = self.rig.flip_center() - self.rig.grip_point(LEG, self.side)
            rest = math.atan2(lever.x()*self.facing, lever.y())
            rest = self.turn_sign*math.pi + math.remainder(rest-self.turn_sign*math.pi, 2*math.pi)
            self.spin += (23.*(rest-self.angle) - 6.8*self.spin)*dt
        elif self.grip == LEG and self.mode == "fall":
            rest = clamp(self.release_angle, -1.30, 1.30)
            self.spin += (22.*(rest-self.angle) - 6.*self.spin)*dt
        elif self.grip == LEG and self.mode == "land":
            self.angle = self.touch_angle*(1.-smooth((self.land_time+dt)/.78))
            self.spin = 0.
        else:
            rest = (.16 if self.side else -.16)*self.facing*self.weight if self.grip == HAND else 0.
            displacement = self.angle-rest
            torque = math.sin(displacement) if abs(displacement) < 1. else displacement
            self.spin += (-32*torque - (3.6 if held else 7.)*self.spin)*dt
        if not (self.grip == LEG and self.mode == "land"):
            self.angle += self.spin*dt
            if self.grip != LEG and abs(previous_angle) <= 1.:
                self.angle = clamp(self.angle, -1., 1.)

    def release_pose(self, dt):
        if self.grip == HAND or self.mode not in ("fall", "land"):
            return None
        if self.mode == "fall":
            self.fall_time += dt
        reach = smooth(self.fall_time/.26)
        if self.grip == LEG:
            contact = (25*reach, 33*reach, -24*reach, 9., 4., .82*reach)
            keys = LEG_RECOVERY
        else:
            contact = (7*reach, 10*reach, -6*reach, 26., 42., .38*reach)
            keys = CHEST_RECOVERY
        pose = recovery_pose(keys, self.land_time, contact) if self.mode == "land" else contact
        if self.grip == LEG:
            # Reach toward the floor throughout the fall and the sideways roll.
            fold, hip, knee, arm, elbow, mix = pose
            tilt = math.degrees(self.angle*self.facing)
            return fold, hip, knee, arm+tilt, elbow+tilt, mix
        return pose

    def edge_span(self):
        # Includes long hair, carried weapons and the widest visitor badge.
        return max(100., 165.*self.size_percent/100)

    def clear_crossing(self):
        self.portal = None
        if self.edge_view:
            self.edge_view.hide()
            self.edge_view.deleteLater()
            self.edge_view = None
        self.cross_target = None

    def portal_direction(self):
        """Prefer facing forward, with space for a door inside this screen."""
        area = self.display.availableGeometry()
        room = area.right()-self.root.x() if self.facing > 0 else self.root.x()-area.left()
        return self.facing if room > self.portal_span()+20. else -self.facing

    def portal_span(self):
        return 150.*self.size_percent/100

    def start_portal_exit(self, direction=None):
        direction = direction or self.portal_direction()
        self.start_portal(direction, self.root.x()+direction*self.portal_span(), False)
        self.return_portal_x = self.portal.x

    def start_portal_entry(self, direction=1, phase=0., screen=None, door=None):
        screen = screen or QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        if door is None and screen == self.display:
            door = self.return_portal_x
        self.return_portal_x = None
        self.display = screen
        if door is None:
            door = area.center().x()-direction*min(area.width()*.15, self.portal_span())
        # Place the end of the stride inside even when returning to a door
        # the pet opened close to a screen boundary.
        span = self.portal_span()
        margin = min(area.width()*.4, span+20.)
        door = max(area.left()+margin, min(area.right()-margin, door))
        if not self.owner:
            # Leave room to patrol after arriving. A stride inside edge_span
            # immediately offers another visit or crosses to a neighboring screen.
            room = min((area.width()-1)*.5, self.edge_span()+2.*self.rig.walk_speed)
            wall = area.right() if direction > 0 else area.left()
            if direction*(wall-door) < span+room:
                door = wall-direction*(span+room)
        self.start_portal(direction, door, True, phase)

    def start_portal(self, direction, door, entering, phase=None):
        self.cancel_pointer_interaction()
        self.clear_crossing()
        self.clear_window_highlight()
        self.leave_bench()
        self.detach_window()
        self.descent = None
        self.rest_progress = 0.
        self.waiting_for_duet = False
        self.weight = self.angle = self.spin = self.air = self.hands = self.hover_time = 0.
        self.wall_attempt = 0
        self.facing = direction
        self.mode = "portal-enter" if entering else "portal-exit"
        area = self.display.availableGeometry()
        self.portal = FilePortal(area, door, direction, self.rig.standing_height, entering)
        self.rig.walk(True)
        if phase is not None:
            self.rig.set_walk_phase(phase)
        self.rig.step(0., self.side, 0., 0.)
        if entering:
            self.root = QPointF(self.portal.x-direction*self.portal_span(), area.bottom()-6+self.ground_offset())
        self.portal_floor_delta = self.root.y()-(area.bottom()-6+self.ground_offset())
        self.last_time = time.monotonic()
        self.timer.start(16)
        self.redraw()
        if entering:
            self.reveal_on_desktop()
        else:
            self.show()

    def advance_portal(self, dt):
        portal = self.portal
        # Use the same stride multiplier for the feet and root translation.
        stride_time = dt*1.45
        self.rig.step(stride_time, self.side, 0., 0., face=self.face_override or 0)
        speed = self.rig.walk_speed
        target = portal.x+self.facing*self.portal_span()
        remaining = max(0., self.facing*(target-self.root.x()))
        travel = min(remaining, speed*stride_time)
        self.root.setX(self.root.x()+self.facing*travel)
        portal.elapsed += dt
        portal.remaining = (remaining-travel)/max(1., speed*1.45)
        floor = self.display.availableGeometry().bottom()-6
        self.root.setY(floor+self.ground_offset() + self.portal_floor_delta*(1.-smooth(portal.elapsed/.4)))
        if travel < remaining:
            self.redraw()
            return
        self.portal = None
        if portal.entering:
            self.mode = "walk"
            self.skip_hover = True
            self.next_rest = time.monotonic()+random.uniform(120, 240)
            self.redraw()
            if not self.owner:
                # The first entry frame is fully masked. Present the walking
                # window again once the pet has completely cleared the portal.
                self.reveal_on_desktop()
        else:
            self.mode = "exit"
            self.timer.stop()
            self.hide()
            self.walkedOut.emit()

    def start_exit(self, direction):
        self.cancel_pointer_interaction()
        self.clear_window_highlight()
        self.clear_crossing()
        self.detach_window()
        self.descent = None
        self.mode = "exit"
        self.facing = direction
        self.rig.walk(True)
        self.last_time = time.monotonic()
        self.timer.start(16)
        self.redraw()

    def draw_edge_frame(self, widget, origin):
        painter = self.begin_frame(widget)
        painter.save()
        painter.translate(origin)
        painter.scale(self.facing, 1)
        self.rig.paint(painter)
        if self.rig.carrying:
            draw_packet(painter, self)
        painter.restore()
        skill = self.effects.skill_rect(self, origin)
        if not skill.isEmpty():
            self.effects.paint_skill(painter, skill)
        if self.owner:
            self.paint_badge(painter, self.edge_badge.translated(origin.toPoint()))
        painter.end()
        if self.native_shape:
            set_visible_shape(widget, visible_region(widget.frame, widget.size()))
        widget.update()

    @staticmethod
    def place_view(widget, area, root, edge):
        width = min(480, area.width())
        height = min(370, area.height())
        x = area.left() if edge < 0 else area.right()+1-width
        widget.setGeometry(x, area.bottom()+1-height, width, height)
        return root-QPointF(widget.pos())

    def draw_crossing(self):
        area = self.display.availableGeometry()
        side = -self.facing if self.mode == "enter" else self.facing
        self.origin = self.place_view(self, area, self.root, side)
        if self.owner:
            width = min(180, self.fontMetrics().horizontalAdvance(self.owner)+16)
            top = self.silhouette().boundingRect().top()
            skill = self.effects.skill_rect(self, QPointF())
            if not skill.isEmpty():
                top = min(top, math.floor(skill.top()))
            self.edge_badge = QRect(-width//2, top-25, width, 22)
            self.name_rect = self.edge_badge.translated(self.origin.toPoint())
        # The crossing has no interaction. Keep the last body silhouette for
        # any file shelf still positioned from the departing pet.
        self.capture_body_region()
        self._input_extras = None
        self._painted_bounds = self.rect()
        self.draw_edge_frame(self, self.origin)
        for button in self.buttons:
            button.hide()
        if self.cross_target:
            target = self.cross_target.availableGeometry()
            if not self.edge_view:
                self.edge_view = EdgeView(self)
            root = self.project_root(area, target)
            self.edge_view.origin = self.place_view(self.edge_view, target, root, -side)
            self.draw_edge_frame(self.edge_view, self.edge_view.origin)
            self.edge_view.show()

    def project_root(self, area, target):
        exit_x = area.right()+1 if self.facing > 0 else area.left()
        entry_x = target.left() if self.facing > 0 else target.right()+1
        return self.root + QPointF(entry_x-exit_x, target.bottom()-area.bottom())

    def advance_crossing(self, dt):
        area = self.display.availableGeometry()
        self.rig.step(dt, self.side, 0., 0., face=self.face_override or 0)
        self.root += QPointF(self.facing*self.rig.walk_speed*dt, 0)
        self.root.setY(area.bottom()-6+self.ground_offset())
        side = -self.facing if self.mode == "enter" else self.facing
        edge = area.right()+1 if side > 0 else area.left()
        if self.facing*(self.root.x()-edge) < self.edge_span():
            self.draw_crossing()
            return
        if self.mode == "exit":
            self.timer.stop()
            self.hide()
            self.walkedOut.emit()
            return
        if self.cross_target:
            self.hide()
            self.root = self.project_root(area, self.cross_target.availableGeometry())
            self.display = self.cross_target
        self.mode = "walk"
        self.wall_attempt = 0
        self.redraw()
        self.show()
        self.repaint()
        self.clear_crossing()

    def display_removed(self, removed):
        self.clear_window_highlight()
        if self.cross_target == removed:
            self.clear_crossing()
            self.facing *= -1
            self.mode = "enter"
        if self.display == removed:
            self.return_portal_x = None
            replacement = next((s for s in QApplication.screens() if s != removed), None)
            if replacement:
                if self.portal:
                    self.display = replacement
                    self.root.setX(replacement.availableGeometry().center().x())
                    if self.portal.entering:
                        self.start_portal_entry(self.facing, self.rig.walk_phase(), replacement)
                    else:
                        self.start_portal_exit(self.facing)
                    return
                self.clear_crossing()
                if self.mode in ("cross", "enter"):
                    self.mode = "walk"
                self.display = replacement
                area = replacement.availableGeometry()
                if self.mode in ("perch", "unperch"):
                    self.refresh_perch()
                    if self.window_seat:
                        return
                self.root.setX(area.center().x())
                if self.mode == "dance":
                    self.dance_home_x = self.root.x()
                self.root.setY(area.bottom()-6)

    def walk_across_displays(self, area, stride):
        direction = self.facing
        x = self.root.x() + direction*stride
        edge = area.right()+1 if direction > 0 else area.left()
        remaining = direction*(edge-x)
        if remaining > self.edge_span():
            self.wall_attempt = 0
        elif display := display_neighbor(self.display, direction):
            self.cross_target = display
            self.mode = "cross"
        else:
            if self.wall_attempt != direction:
                self.wall_attempt = direction
                self.wallHit.emit(direction)
            if remaining <= 60:
                if self.desktop and self.desktop.waiting_at_wall(self):
                    x = edge-direction*60
                else:
                    self.facing = -direction
                    self.wall_attempt = 0
        self.root.setX(x)

    def tick(self):
        now = time.monotonic()
        dt = clamp(now - self.last_time, .001, .04)
        self.last_time = now
        if self.portal:
            self.advance_portal(dt)
            return
        if self.music and self.music.stop_event.is_set() and not self.music.thread.is_alive():
            self.music = None
        if self.music and self.music.error:
            error = self.music.error
            self.music = None
            QMessageBox.warning(self, "随音乐起舞", error)
        if self.mode in ("cross", "enter", "exit"):
            self.advance_crossing(dt)
            return
        if self.mode == "perch":
            self.advance_perch(dt, now)
            if not self.perch_suspended:
                self.redraw()
            return
        if self.mode == "unperch":
            self.advance_window_descent(dt, now)
            if not self.perch_suspended:
                self.redraw()
            return
        if self.mode == "rest" and self.rest_until is not None and now >= self.rest_until:
            self.start_rise()
        if self.mode in ("rest", "rise"):
            self.advance_rest(dt, self.rest_area())
            self.redraw()
            return
        cursor = QPointF(QCursor.pos())
        if self.mode == "held":
            self.display = QApplication.screenAt(cursor.toPoint()) or self.display
        area = self.display.availableGeometry()
        if self.mode == "flip":
            self.advance_flip(dt, area)
            self.redraw()
            return
        if self.mode == "walk" and self.desktop and self.desktop.files.recover_packet(self, dt, area):
            return
        if self.mode == "dance" and self.input_contains(self.mapFromGlobal(cursor.toPoint())):
            self.mode = "walk"
        self.update_hover(cursor, dt)
        if self.desktop and self.desktop.duet_tick(self, dt, now, area):
            return
        if self.waiting_for_duet:
            self.waiting_for_duet = False
            if self.mode == "walk":
                self.rig.walk(True)
        if self.dance_tick(dt, now, area.bottom()-6):
            return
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
        old_angle = self.angle
        recovering = self.mode in ("fall", "land") and self.grip == LEG
        old_center = self.basis().map(self.rig.flip_center()) if recovering else QPointF()
        self.advance_swing(dt, held)
        impact, face = self.reaction(dt)
        greeting = self.mode == "hover" and not self.menu_open and not self.rig.carrying and self.hover_time < .66
        speed = dt / (.24 if greeting else .30)
        self.hands = clamp(self.hands + (speed if greeting else -speed), 0., 1.)
        reach = self.hands*self.hands*(3. - 2.*self.hands)
        pose = self.release_pose(dt)
        self.rig.step(dt, self.side, self.weight, self.angle*self.facing,
                      self.air, self.leg_lag, impact, face, flip=pose,
                      hands=reach*(1.-self.weight), grip=self.grip)
        if recovering:
            # In flight the center of mass carries its momentum. On contact
            # it travels along the floor as the body rolls onto its feet.
            self.root += old_center - self.basis().map(self.rig.flip_center())
            if self.mode == "land":
                radius = abs(old_center.y())*.6
                self.root.setX(clamp(self.root.x() + (self.angle-old_angle)*radius,
                                     area.left()+60, area.right()-60))
        ground_y = floor + self.ground_offset() if not held else floor
        left, right = area.left()+60, area.right()-60
        if held:
            self.grip_offset *= math.exp(-12 * dt)
            self.place_held(cursor + self.grip_offset, floor)
            self.drop_lifted_files(cursor)
            self.update_window_highlight()
        elif self.mode == "fall":
            self.velocity.setY(self.velocity.y()+1450*dt)
            self.root += self.velocity*dt
            self.root.setX(clamp(self.root.x(), left, right))
            if self.root.y() >= ground_y:
                self.root.setY(ground_y)
                self.land_strength = clamp(self.velocity.y() / 750., .25, 1.)
                self.touch_angle = self.angle
                self.land_time = 0.
                self.mode = "land"
        elif self.mode in ("land", "hover"):
            self.root.setY(ground_y)
        else:
            self.root.setY(ground_y)
            stride = self.rig.walk_speed * dt
            if not self.file_drag_over and self.file_press is None:
                if not self.menu_open and self.walk_to_rest(now, area, stride):
                    return
                self.walk_across_displays(area, stride)
        if self.descent and not self.descent.airborne(self, dt):
            self.descent = None
        self.redraw()


def run_desktop(app, role=None):
    from deskpet.desktop.single_instance import acquire_instance

    directory = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    try:
        lock = acquire_instance(Path(directory) / "ArknightsDesktopPet")
    except OSError as error:
        QMessageBox.critical(None, "桌宠启动失败", f"无法检查桌宠运行状态。\n{error}")
        return 1
    if lock is None:
        print("桌宠已在运行。", file=sys.stderr)
        return 0

    with lock:
        from deskpet.network.roaming_ui import RoamingDesktop
        app.setQuitOnLastWindowClosed(False)
        start_window_tracking(app)
        pet = Amiya(role)
        desktop = RoamingDesktop(pet)
        app.aboutToQuit.connect(desktop.close)
        pet.show()
        return app.exec()


if __name__ == "__main__":
    wayland_message = ("原生 Wayland 桌面由合成器决定窗口位置，桌宠无法沿屏幕行走或跨屏。"
                       "请启用 XWayland 后重启桌宠，或登录 X11 桌面。"
                       "如果已启用 XWayland 并手动选择了 Qt 平台，请使用 QT_QPA_PLATFORM=xcb。")
    if sys.platform.startswith("linux"):
        configure_linux_display(os.environ, "--check-assets" in sys.argv)
        # Some minimal installations do not even ship Qt's Wayland plugin.
        if os.environ.get("QT_QPA_PLATFORM") == "wayland" and "--check-assets" not in sys.argv:
            print(wayland_message, file=sys.stderr, flush=True)
    app = QApplication(sys.argv)
    if sys.argv[1:] == ["--check-linux-desktop"]:
        from deskpet.desktop.linux_desktop_check import check_desktop
        sys.exit(check_desktop(app, Amiya))
    if (sys.platform.startswith("linux") and "--check-assets" not in sys.argv
            and app.platformName().startswith("wayland")):
        QMessageBox.information(None, "明日方舟桌宠 · 需要 X11 或 XWayland", wayland_message)
        sys.exit(1)
    if sys.argv[1:] == ["--check-assets"]:
        from deskpet.desktop.window_hang import WindowHang
        bench_image()
        for role in ROSTER:
            model = Rig(role)
            try:
                hanging = WindowHang(role)
                for extension in (0., .5, 1.):
                    frame, grip, soles = hanging.frame(extension, 160)
                    if frame.isNull() or not frame.rect().contains(grip.toPoint()) or soles.y() <= grip.y():
                        raise RuntimeError(f"{role} 扒窗动作或抓点缺失")
                for walking in (True, False):
                    model.walk(walking)
                    grips = ((HAND, 0),) if walking else ((HAND, 0), (CHEST, 0), (LEG, 0), (LEG, 1))
                    for grip, side in grips:
                        model.step(.3, side, 0 if walking else 1, math.pi if grip == LEG else 0, grip=grip)
                        if not any(model.frame.constBits()[3::4]):
                            raise RuntimeError(f"{role} 渲染为空")
                apex = model.step(.3, 0, 0., 0., face=DANCE_AUTO_FACE,
                                  dance=(6., 1., 1., .7, 0., 0.), tracks=(0., 0., 1.))
                if apex <= 0 or not any(model.frame.constBits()[3::4]):
                    raise RuntimeError(f"{role} 起跳渲染失败")
                model.step(.05, 0, 0., 0., dance=(1., 1., 1., .7, 0., 0.), turn=.5)
                if not model.turn_view.back.available:
                    raise RuntimeError(f"{role} 背面资源缺失")
                for i, step in enumerate(FOOTWORK_MOVES):
                    model.step(.05, 0, 0., 0., dance=(.5, 1., 1., .7, 0., 0.),
                               footwork=(float(i == 0), float(i == 1)))
                    if model.dance_travel(4.) <= 0. or not any(model.frame.constBits()[3::4]):
                        raise RuntimeError(f"{role}的{step}渲染失败")
                for move in REAR_MOVES:
                    model.step(.05, 0, 0., 0., dance=(2., 1., 1., .7, 0., 0.),
                               rear_pose=(move, .5, .5))
                    if not model.turn_view.rear_view.available:
                        raise RuntimeError(f"{role}的{move}资源缺失")
                for i, step in enumerate(SOFT_MOVES):
                    model.step(.05, 0, 0., 0., dance=(2., 1., 1., .4, 0., 0.),
                               soft=(float(i == 0), float(i == 1)))
                    if not any(model.frame.constBits()[3::4]):
                        raise RuntimeError(f"{role}的{step}渲染失败")
                for i, step in enumerate(STAGE_MOVES):
                    stage = tuple(float(j == i) for j in range(len(STAGE_MOVES)))
                    model.step(.05, 0, 0., 0., dance=(2., 1., 1., .4, 0., 0.), stage=stage)
                    if not any(model.frame.constBits()[3::4]):
                        raise RuntimeError(f"{role}的{step}渲染失败")
            finally:
                model.close()
        sys.exit(0)
    sys.exit(run_desktop(app))
