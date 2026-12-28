from functools import lru_cache, partial
import math
import os
from pathlib import Path
import random
import sys
import time

from PySide6.QtCore import QPointF, QRect, QRectF, QSettings, QSize, QStandardPaths, Qt, QTimer, Signal, qWarning
from PySide6.QtGui import QBitmap, QColor, QCursor, QIcon, QImage, QPainter, QPixmap, QRegion, QTransform
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QToolTip, QWidget
from shiboken6 import Shiboken

from deskpet import APP_ICON
from deskpet.animation.operator_effects import OperatorEffects, TALULAH
from deskpet.animation.actions.broom_ride import BroomRide
from deskpet.animation.actions.tickle import tickle_pose
from deskpet.animation.actions.use_item import UseItem
from deskpet.animation.blink import blink_phase
from deskpet.animation.interaction_props import INTERACTION_PROPS
from deskpet.animation.policy import TICKLE_DURATION
from deskpet.desktop.background import BackgroundLayer
from deskpet.desktop.displays import adjacent_display, display_neighbor
from deskpet.desktop.frame_rate import FrameTimer, log_render_error
from deskpet.desktop import head_badge
from deskpet.desktop.macos_pointer import cocoa_pointer_router
from deskpet.desktop.manual_control import ManualControl
from deskpet.network.file_portal import FilePortal
from deskpet.desktop.media_controls import MEDIA_BUTTON_SIZE, MEDIA_LABELS, MediaButton, send_media
from deskpet.desktop.pinned_pose import PinnedPose
from deskpet.desktop.pointer_buttons import left_button_pressed
from deskpet.desktop.residents import MAX_RESIDENTS
from deskpet.desktop.pointer_motion import PinHold, TickleMotion
from deskpet.desktop.screen_edges import (
    DOWN, RIGHT, UP, SURFACE_ANGLE, WALK_DIRECTION, along, edge_distance, edge_position, grounded_point,
    nearest_space, project, surface_floor, walking_surface,
)
from deskpet.animation.music import EIGHT_BEAT_MOVES, FOOTWORK_MOVES, MusicInput, Rhythm, SOFT_MOVES, REAR_MOVES, STAGE_MOVES, WEIGHTED_MOVES, schedule_move
from deskpet.animation.rig import (
    CHEST, DANCE_AUTO_FACE, DENSITY, HAND, LEG, ROOT, Rig, native_alpha_coverage, native_alpha_region,
    native_alpha_top, render_quality, set_render_quality,
)
from deskpet.animation.outfits import (
    default_outfit, outfit_available, outfit_choices, saved_outfit, set_default_outfit, valid_outfit,
)
from deskpet.animation.portraits import portrait, portrait_preview
from deskpet.animation.recovery import CHEST_RECOVERY, LEG_RECOVERY, recovery_pose
from deskpet.animation.role_assets import BUILTIN_ROLES, installed_roles, role_asset_root, role_available
from deskpet.animation.roster import ROSTER
from deskpet.animation.wheelchair import RUNNING_PUSHERS, UOFFICIAL, has_fixed_seat, pair_allowed, uses_seat, wheelchair_layers
from deskpet.desktop.sprint import Sprint
from deskpet.desktop import mostima, stool_race
# The Qt Quick composer only activates on Windows; importing it pulls in the
# whole QtQuick stack, so other platforms create plain widget frames instead.
if sys.platform == "win32":
    from deskpet.desktop.quick_display import PetFrameDisplay, enable_gpu_display
else:
    PetFrameDisplay = enable_gpu_display = None
from deskpet.desktop.window_edges import HostLayer, linux_session, raise_overlay, reveal_windows_overlay, visible_windows, window_exists
from deskpet.desktop.window_hang import WindowHang
from deskpet.desktop.window_highlight import WindowHighlight
from deskpet.desktop.window_descent import WindowDescent
from deskpet.desktop.window_seat import find_seat


@lru_cache(maxsize=1)
def bench_image():
    """载入并缓存带透明通道的板凳贴图。"""
    image = QImage(str(ROOT / "assets/rest_bench.png"))
    if image.isNull() or not image.hasAlphaChannel():
        raise RuntimeError("无法读取透明板凳素材")
    return image


def clamp(value, low, high):
    """将给定值限制在上下界之间。"""
    return min(high, max(low, value))


@lru_cache(maxsize=1)
def _file_hand():
    """手持文件时才加载传递面板模块，避免启动阶段拉起整套文件界面。"""
    from deskpet.network.file_hand import draw_packet, packet_rect

    return draw_packet, packet_rect


def configure_linux_display(env, check_assets=False):
    """启动时识别 X11/Wayland 会话，选择能自由定位桌宠的 Qt 后端。

    原生 Wayland 由合成器决定窗口坐标，桌宠无法行走或坐上窗口；
    Wayland 会话因此通过 XWayland 的 xcb 后端运行，X11 会话直接使用 X11。
    """
    if env.get("QT_QPA_PLATFORM"):
        return
    session = linux_session(env)
    if session == "x11" and not env.get("DISPLAY"):
        raise SystemExit("检测到 X11 会话，但没有找到 DISPLAY。请确认 X 服务器正在运行。")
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
COARSE_MASK_CELLS = 2


def visible_region(image, logical_size=None, bounds=None):
    """按逻辑像素计算可见区域，已知绘制范围 bounds 时可略过透明边距。"""
    if logical_size is None:
        logical_size = image.size()
    region = native_alpha_region(image, logical_size, bounds)
    if region is not None:
        return region

    scaled = image.size() != logical_size
    alpha = native_alpha_coverage(image) if scaled else None
    if alpha is None:
        alpha = image.convertToFormat(QImage.Format_Alpha8)
        alpha.setDevicePixelRatio(1.)
        alpha.reinterpretAsFormat(QImage.Format_Indexed8)
        if scaled:
            alpha.setColorTable(COVERAGE_COLORS)
            alpha = alpha.convertToFormat(QImage.Format_Grayscale8)
    if scaled:
        # Scale the whole coverage map so the filter stays aligned with the frame.
        alpha = alpha.scaled(logical_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        alpha.reinterpretAsFormat(QImage.Format_Indexed8)
    alpha.setColorTable(ALPHA_MASK_COLORS)
    return QRegion(QBitmap.fromImage(alpha, Qt.ThresholdDither))


def coarse_visible_region(image, logical_size, bounds=None):
    """性能模式下按 2x2 单元提取窗口形状，保留全部可见像素并减少矩形数。

    X11 的窗口形状按矩形列表传输，轮廓越碎提交越慢；按单元膨胀一格不会
    裁掉任何半透明边缘，只让轮廓外约一个逻辑像素也参与命中。
    """
    if logical_size.isEmpty():
        return QRegion()
    alpha = image.convertToFormat(QImage.Format_Alpha8)
    alpha.setDevicePixelRatio(1.)
    width = max(1, round(logical_size.width()/COARSE_MASK_CELLS))
    height = max(1, round(logical_size.height()/COARSE_MASK_CELLS))
    alpha = alpha.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    alpha.setColorTable(ALPHA_MASK_COLORS)
    region = QRegion(QBitmap.fromImage(alpha, Qt.ThresholdDither))
    region = QTransform(COARSE_MASK_CELLS, 0, 0, COARSE_MASK_CELLS, 0, 0).map(region)
    if bounds is not None:
        region = region.intersected(QRegion(bounds))
    return region


def region_area(region):
    """累计区域覆盖的逻辑像素数，用于比较两个遮罩的大小。"""
    return sum(rect.width()*rect.height() for rect in region)


def visible_occlusion(hidden, body):
    """家具几乎遮住整个人时取消遮挡，避免干员彻底消失后找不回来。"""
    if hidden.isEmpty() or body.isEmpty():
        return hidden
    # 只剩下不到 5% 的轮廓时，看起来已经和完全消失无异；此时把干员画在家具上方。
    if region_area(hidden.intersected(body)) * 20 >= region_area(body) * 19:
        return QRegion()
    return hidden


def set_visible_shape(widget, pixels):
    """将窗体命中范围限制到可见像素，空画面时将命中区域移出窗体。"""
    # An empty mask resets a QWidget to its full rectangle. Park the mask
    # outside the surface when a pet is completely behind a portal or edge.
    widget.setMask(pixels if not pixels.isEmpty() else QRegion(-1, -1, 1, 1))


def set_cocoa_paint_bounds(widget, bounds):
    """调整 Cocoa 窗体的绘制裁剪，返回受影响的区域。"""
    previous = widget.mask().boundingRect()
    if bounds.isEmpty():
        set_visible_shape(widget, QRegion())
        return previous.intersected(widget.rect())
    if (previous.contains(bounds) and previous.width() <= bounds.width()+56
            and previous.height() <= bounds.height()+56):
        return QRect()
    padded = bounds.adjusted(-16, -12, 16, 12).intersected(widget.rect())
    set_visible_shape(widget, QRegion(padded))
    # The backing store may retain pixels in the padding after a mask change.
    return previous.united(padded)


def pet_window_flags():
    """返回桌宠窗口所用的无边框、置顶及平台兼容标志。"""
    kind = Qt.Tool
    if QApplication.platformName() == "cocoa":
        # AppKit shadows follow the nonzero alpha of the whole sprite,
        # including faint glows around the head badge.
        kind |= Qt.NoDropShadowWindowHint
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
    """按从起跳到落地的时间采样后空翻姿态和累计旋转角。"""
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
    """将零到一的进度映射为起止平滑的插值权重。"""
    t = clamp(t, 0., 1.)
    return t*t*(3.-2.*t)


SIZE_OPTIONS = {"大": 100, "中": 80, "小": 60}


class Bench:
    gap = 12.

    def __init__(self, pet, area, image):
        """根据屏幕和角色尺寸创建可容纳两名角色的板凳。"""
        self.image = image
        factor = pet.size_percent/100
        height = max(18.*factor, pet.rig.seated_height-6.*factor)/.90
        width = max(height*image.width()/image.height(), 150.*factor)
        self.occupants = {}
        self.area = QRect(area)
        half = width/2
        margin = max(half, 62 + .21*width)
        cx = clamp(pet.root.x()-pet.facing*.21*width, area.left()+margin, area.right()-margin)
        self.rect = QRectF(cx-half, area.bottom()-6-height, width, height)

    def fit(self, pet, area):
        """在同一地面寻找最靠近角色的可用位置，保留已有板凳的站位。"""
        others = pet.desktop.benches_on(pet.display) if pet.desktop else ()
        occupied = [(b.rect.left(), b.rect.right()) for b in others if b is not pet.bench]
        width = self.rect.width()
        margin = max(width/2, 62 + .21*width)
        preferred = self.rect.center().x()
        center = nearest_space(area, occupied, preferred, width/2, margin=margin, gap=self.gap)
        if center is None:
            return False
        self.rect.moveLeft(center-width/2)
        self.rect.moveBottom(area.bottom()-6)
        self.area = QRect(area)
        return True

    def seat_x(self, facing):
        """按坐姿朝向返回板凳相应座位的水平坐标。"""
        return self.rect.center().x() + facing*.21*self.rect.width()

    def redraw(self):
        """整张板凳和两名坐者共用一个可见窗口，各自的窗体只负责命中。"""
        sitters = [p for p in self.occupants.values() if p.isVisible() and not p.isMinimized()]
        if not sitters:
            return
        owner = sitters[0]
        if owner.background_layer is None:
            owner.background_layer = BackgroundLayer(owner, pet_window_flags())
        for other in sitters[1:]:
            if other.background_layer is not None:
                other.background_layer.hide()
        progress = max(p.rest_progress for p in sitters)
        owner.background_layer.show_bench(self.rect, self.image, smooth(min(1., progress*2.5)), sitters)

    def vacancy(self):
        """返回尚可入座的一侧朝向，没有空位时返回 None。"""
        if len(self.occupants) == 1:
            side, sitter = next(iter(self.occupants.items()))
            if sitter.mode == "rest":
                return -side
        return None


class EdgeView(QWidget):
    """Second viewport onto the same animated rig during a local crossing."""
    def __init__(self, pet):
        """创建在跨屏期间显示角色另一侧画面的辅助窗体。"""
        super().__init__(None, pet_window_flags() | Qt.WindowTransparentForInput)
        self.pet = pet
        self.setWindowOpacity(pet.opacity_percent/100.)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.origin = QPointF()
        self.frame = QImage()
        self.background_layer = None
        self.background_bounds = QRect()
        self.gpu_display = PetFrameDisplay.create(self, pet.opacity_percent/100.) if PetFrameDisplay else None

    def hideEvent(self, event):
        if self.background_layer is not None:
            self.background_layer.hide()
        BackgroundLayer.refresh_overlapping(self.background_bounds)
        super().hideEvent(event)

    def paintEvent(self, event):
        """将跨屏辅助窗体缓冲中的图像画到桌面。"""
        self.pet.blit_frame(self)


class Amiya(QWidget):
    """封装单个桌宠窗体的移动、输入和动作状态，使用 Rig 采样角色骨骼。"""

    wallHit = Signal(int)
    sendHome = Signal()
    walkedOut = Signal()
    interactionStarted = Signal()

    def __init__(self, role=None, size=None, owner="", *, outfit=None):
        """按角色 role、体型 size 和访客标签 owner 建立桌宠窗体。

        role 默认为已保存的本机角色或阿米娅。size 接受 100、80、60。
        owner 为访客显示名称，本机角色使用空串。
        """
        super().__init__(None, pet_window_flags())
        self.settings = QSettings("ArknightsDesktopPet", "ArknightsDesktopPet")
        quality = self.settings.value("renderQuality", "high", type=str)
        if quality in ("high", "performance"):
            set_render_quality(quality)
        gravity = self.settings.value("gravityDirection", DOWN, type=int)
        self.gravity_direction = gravity if gravity in WALK_DIRECTION else DOWN
        self.orbit_enabled = self.settings.value("orbitEnabled", False, type=bool)
        self.band_realign = False
        self.surface = self.gravity_direction
        self.mouse_passthrough = self.settings.value("mousePassthrough", False, type=bool)
        self.flight_passthrough = False
        self.opacity_percent = clamp(self.settings.value("opacityPercent", 100, type=int), 20, 100)
        if QApplication.platformName() != "cocoa":
            self.setWindowFlag(Qt.WindowTransparentForInput, self.mouse_passthrough)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, self.mouse_passthrough)
        self.setWindowOpacity(self.opacity_percent/100.)
        self._window_seating_enabled = self.settings.value("windowSeatingEnabled", True, type=bool)
        if role is None:
            saved_role = self.settings.value("role", "") if not owner else ""
            role = saved_role if isinstance(saved_role, str) and role_available(saved_role) else "阿米娅"
        if outfit is None:
            outfit = saved_outfit(self.settings, role) if not owner else ""
        elif outfit and (not valid_outfit(role, outfit) or not outfit_available(role, outfit)):
            outfit = ""
        self.setWindowTitle(role)
        self.owner = owner
        self.local_guest = False
        self.control_target = False
        self.control = ManualControl(self)
        self.effects = OperatorEffects(role)
        self.sprint = Sprint() if role == "水灯心" else None
        self.mostima_walker = None
        self.desktop = None
        self.social_walk = None
        self._hand_overlay = None
        self.fullscreen_hidden = False
        self.file_press = None
        self.file_drag_over = False
        self.setAcceptDrops(not self.mouse_passthrough)
        self.music = None
        self.music_heard = False
        self.dance_over = False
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
        self._bench_watch = QTimer(self)
        self._bench_watch.setInterval(500)
        self._bench_watch.timeout.connect(self.check_bench_progress)
        self.window_seat = None
        self.host_layer = HostLayer()
        self.perch_suspended = False
        self.window_highlight = None
        self.descent = None
        self.join_after = 0.
        self._orbit_rest_fraction = None
        self.next_rest = time.monotonic()+random.uniform(120, 240)
        self.rest_until = None
        self.exit_direction = None
        self._show_head_labels = self.settings.value("showHeadLabels", True, type=bool)
        self.badge_rect = QRect()
        self.badge_below = False
        self._badge_head_y = None
        self.native_shape = QApplication.platformName() == "cocoa" or sys.platform not in ("darwin", "win32")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        saved = str(self.settings.value("sizePercent", 100))
        self.size_percent = next((v for v in SIZE_OPTIONS.values() if str(v) == saved), 100)
        if size in SIZE_OPTIONS.values():
            self.size_percent = size
        try:
            self.rig = Rig(role, factor=self.size_percent/100, separate_broom=True, outfit=outfit)
        except (OSError, RuntimeError):
            if not outfit:
                raise
            # An unreadable optional costume must not block the next launch.
            self.rig = Rig(role, factor=self.size_percent/100, separate_broom=True)
        if self.rig.has_mount:
            self.rig.set_mount_visible(self.settings.value("showEyjaMount", True, type=bool))
        self.hover_area = QRegion()
        self.media_hover_bridge = QRect()
        self.leave_time = 0.
        self._menu_open = False
        self.settings_dialog = None
        self.role_picker = None
        self.hover_time = self.hands = 0.
        self.buttons = [MediaButton(i, self) for i in range(len(MEDIA_LABELS))]
        for i, button in enumerate(self.buttons):
            button.clicked.connect(lambda checked=False, index=i: self.activate_media(index))
        self.rig.step(0, 0, 0, 0, walk_broom=True)
        self.display = QApplication.primaryScreen()
        QApplication.instance().screenRemoved.connect(self.display_removed)
        area = self.display.availableGeometry()
        self.root = QPointF(area.center())
        self.align_to_surface(area, self.rig.support()[2])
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
        face = self.settings.value("faceOverride", -1, type=int) if not owner else -1
        self.face_override = face if face in (0, 1, 2, 3, 8, 9) else None
        self.angle = self.spin = self.weight = self.grip_speed = 0.
        self.broom_mirror = None
        self.velocity = QPointF()
        self.last_cursor = self.grip_offset = QPointF()
        self.grab_start = None
        self.hands_free_drag = False
        self.pin_hold = PinHold()
        self.pin_lifted = False
        self.pin = None
        self.tickle_motion = TickleMotion()
        self.tickle_started = None
        self.edge_view = None
        self.portal = None
        self.return_portal_x = None
        self.cross_target = None
        self.apply_gravity_after_crossing = False
        self.wall_attempt = 0
        self.frame = QImage()
        self.rendered_frame_count = 0
        self._last_rendered_frame = None
        self.background_layer = None
        self.background_bounds = QRect()
        self.gpu_display = PetFrameDisplay.create(self, self.opacity_percent/100.) if PetFrameDisplay else None
        self.cocoa_pointer = cocoa_pointer_router() if QApplication.platformName() == "cocoa" else None
        if self.gpu_display is not None:
            self.gpu_display.framePresented.connect(self.record_rendered_frame)
        self.redraw()
        self.last_time = time.monotonic()
        self._next_render_log = self._next_rig_rebuild = self._basic_until = 0.
        self.timer = FrameTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.render_failed.connect(self.recover_frame)
        self.timer.start()

    @property
    def display(self):
        """临时窗体销毁可能使 PySide 的屏幕包装对象失效，即使显示器仍然连接。"""
        if not Shiboken.isValid(self._display):
            self._display = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        return self._display

    @display.setter
    def display(self, screen):
        self._display = screen

    @property
    def frame_rate(self):
        """返回角色动画的目标帧率。"""
        return self.timer.frame_rate

    def set_frame_rate(self, fps):
        """在本机保存帧率，并同步到当前桌面的其他角色。"""
        if self.desktop is not None:
            self.desktop.set_frame_rate(fps)
        else:
            self.timer.set_frame_rate(fps)
            self.settings.setValue("frameRate", fps)

    def enter_screen(self, direction, phase=0., distance=None, *, screen=None, surface=None):
        """重置角色的交互状态并进入指定屏幕，可从边缘接续步态。

        direction 为零时从屏幕中间开始，正负方向从对应边缘进入。phase 为步态相位，distance 为逻辑像素距离。
        """
        self.control.stop()
        self.cancel_pointer_interaction()
        self.clear_window_highlight()
        self.clear_crossing()
        self.apply_gravity_after_crossing = False
        self.return_portal_x = None
        self.detach_window()
        self.descent = None
        self.waiting_for_duet = False
        self.wall_attempt = 0
        self.exit_direction = None
        self.leave_bench()
        self.join_after = 0.
        self.next_rest = time.monotonic()+random.uniform(120, 240)
        screen = screen or QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self.display = screen
        area = screen.availableGeometry()
        self.surface = self.gravity_direction
        if direction:
            self.surface = walking_surface(direction, surface or self.surface)
            self.facing = direction // WALK_DIRECTION[self.surface]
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
        self.root = QPointF(area.center())
        self.align_to_surface(area, self.rig.support()[2])
        if direction:
            span = self.edge_span() if distance is None else distance
            self.root += along(-direction, edge_distance(area, self.root, -direction)+span)
        self.last_time = time.monotonic()
        self.redraw()
        self.reveal_on_desktop()
        self.timer.start()

    def setVisible(self, visible):
        """区分全屏暂时隐藏和真正离场。新到访及跨屏时也不能闪现。"""
        self.fullscreen_hidden = bool(visible and self.desktop and self.display in self.desktop.hidden_screens)
        super().setVisible(visible and not self.fullscreen_hidden)

    def sync_fullscreen(self):
        hidden = self.desktop.hidden_screens
        if self.display in hidden and self.isVisible():
            self.control.stop()
            self.desktop.interrupt_actions(self)
            self.desktop.drop_duet(self)
            if self.captures_pointer():
                self.cancel_pointer_interaction()
                if self.mode == "held":
                    self.leave_window()
            if self.mode == "hover":
                self.mode = "walk"
                self.rig.walk(True)
            self.fullscreen_hidden = True
            super().setVisible(False)
        elif self.display not in hidden and self.fullscreen_hidden:
            self.last_time = time.monotonic()
            self.show()
            if self.window_seat:
                self.refresh_perch()
            if self.bench:
                self.place_on_bench(self.rest_area())
            self.redraw()
        if self.edge_view:
            screen = self.cross_target or QApplication.screenAt(self.edge_view.geometry().center())
            self.edge_view.setVisible(screen not in hidden)

    def reveal_on_desktop(self):
        """在当前桌面重新显示角色，必要时恢复平台的原生窗口状态。"""
        if self.owner:
            self.show()
            return
        platform = QApplication.platformName()
        if platform == "windows" and self.isVisible() and not self.windowHandle().isExposed():
            # A native hide can unexpose a layered HWND while Qt still marks
            # its widget visible. A Qt show transition resubmits the full frame.
            self.hide()
        self.showNormal()
        if self.fullscreen_hidden:
            return
        if platform == "cocoa":
            self.rig.api.pet_reveal_here(int(self.winId()))
            return
        self.raise_()
        if platform == "windows":
            reveal_windows_overlay(int(self.winId()))

    def set_character_size(self, percent, *, remember=True):
        """应用大、中、小的体型比例，并按当前动作重新固定抓点、座位或脚底。"""
        if percent not in SIZE_OPTIONS.values() or percent == self.size_percent:
            return
        ratio = percent / self.size_percent
        self.size_percent = percent
        self.rig.set_scale(percent/100)
        self.rig.draw()
        area = self.display.availableGeometry()
        floor = area.bottom()-6
        if self.mode == "held":
            self.place_held(QPointF(QCursor.pos()) + self.grip_offset, surface_floor(area, self.surface))
        elif self.mode == "corner":
            self.place_corner(area)
        elif self.mode == "pinned":
            self.pin.align(self)
        elif self.mode == "perch":
            self.refresh_perch()
            if self.window_seat:
                self.place_on_window()
        elif self.mode == "unperch" and self.descent is not None and self.window_seat:
            self.descent.start_hands *= ratio
            self.descent.start_hips *= ratio
            self.descent.advance(self, 0.)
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
        elif self.mode == "fall" and self.descent is not None:
            self.descent.release_grip *= ratio
            target = self.descent.target
            self.descent.target = QRectF(target.topLeft()*ratio, target.size()*ratio)
            self.descent.airborne(self, 0.)
        elif self.control.active and self.mode in ("walk", "hover", "gesture"):
            self.root.setY(self.control.floor+self.ground_offset())
        elif self.mode != "fall" and not self.portal:
            self.align_to_surface(area, self.ground_offset())
        self.redraw(refresh_hover_area=True)
        if remember:
            self.settings.setValue("sizePercent", percent)

    def basis(self):
        """返回当前姿态的镜像及旋转变换，用于绘制和命中坐标转换。"""
        transform = self.surface_basis()
        if self.control.depth or self.control.room:
            scale = self.control.scale
            transform.scale(scale, scale)
        if self.mode == "flip":
            transform.scale(self.facing, 1)
            transform.translate(self.flip_pivot.x(), self.flip_pivot.y())
            transform.rotate(-self.flip_degrees)
            transform.translate(-self.flip_pivot.x(), -self.flip_pivot.y())
            return transform
        transform.rotate(math.degrees(self.angle))
        if self.rig.stool and self.rig.stool.layout is not None:
            self.rig.stool.project(transform)
            return transform
        transform.scale(self.facing if self.broom_mirror is None else self.broom_mirror, 1)
        return transform

    def surface_basis(self):
        degrees = SURFACE_ANGLE[self.surface]
        if self.mode == "corner":
            degrees += self.facing*90.*(1.-smooth(self.corner_progress))
        return QTransform().rotate(degrees)

    @property
    def travel_direction(self):
        return self.facing * WALK_DIRECTION[self.surface]

    def align_to_surface(self, area, offset):
        self.root = grounded_point(self.root, self.surface, surface_floor(area, self.surface), offset)

    def begin_fall(self):
        """切换重力时保留身体中心，拖拽松手时保留惯性。"""
        center = self.rig.flip_center()
        previous = self.basis().map(center)
        self.mode = "fall"
        self.surface = self.gravity_direction
        self.root += previous-self.basis().map(center)
        self.wall_attempt = 0
        self.release_angle = self.angle
        self.fall_time = 0.

    def set_gravity_direction(self, direction):
        if direction not in WALK_DIRECTION or self.band_grounded:
            return
        self.settings.setValue("gravityDirection", direction)
        for pet in (self, *self.desktop.visitor_pets) if self.desktop else (self,):
            pet.gravity_direction = direction
            pet.fall_toward_gravity()

    def set_orbit_enabled(self, enabled):
        if self.band_grounded:
            return
        self.settings.setValue("orbitEnabled", enabled)
        for pet in (self, *self.desktop.visitor_pets) if self.desktop else (self,):
            pet.orbit_enabled = enabled
            if not enabled:
                pet.fall_toward_gravity()

    @property
    def band_grounded(self):
        concert = getattr(self.desktop, "rehearsal", None)
        return bool(concert and concert.band.players)

    def fall_toward_gravity(self):
        if self.mode in ("enter", "cross"):
            self.apply_gravity_after_crossing = True
            return
        if (self.surface == self.gravity_direction or self.portal or self.exit_direction is not None
                or self.mode in ("held", "pinned", "exit")):
            return
        self.interactionStarted.emit()
        self.leave_bench()
        self.detach_window()
        self.descent = None
        self.velocity = QPointF()
        self.rig.walk(False)
        self.begin_fall()

    def held_offset(self):
        """返回经过角色姿态变换的抓取点相对于根节点的偏移量。"""
        return self.basis().map(self.rig.grip_point(self.grip, self.side))

    def grip_targets(self):
        """逐个返回可抓取部位、侧别、局部中心和受体型影响的半径。"""
        basis = self.basis()
        factor = self.size_percent/100
        for kind, side, radius in ((CHEST, 0, 19), (LEG, 0, 18), (LEG, 1, 18),
                                   (HAND, 0, 32), (HAND, 1, 32)):
            if kind == HAND and side not in self.rig.profile.hand_sides:
                continue
            center = self.origin + basis.map(self.rig.grip_point(kind, side))
            yield kind, side, center, round(radius*factor)

    def pick_grip(self, local):
        """将窗体局部坐标 local 解析为抓取类型和侧别，未命中返回 None。"""
        if uses_seat(self.rig):
            # Reposition the whole chair without pulling a limb off its support.
            return (CHEST, 0) if self.body_region.contains(local.toPoint()) else None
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
        """按当前脚底或倾倒后的轮廓计算贴地所需的根节点偏移。"""
        sole = self.rig.support(self.angle*self.facing)[2]
        if self.control.depth or self.control.room:
            return sole*self.control.scale
        if self.grip != LEG or abs(self.angle) < .12:
            return sole
        # Find the lowest opaque pixel, including the head or shoulder when
        # sideways. Work in logical pixels and disregard empty atlas margins.
        body = self.silhouette()
        local = QTransform().rotate(math.degrees(self.angle)).scale(self.facing, 1)
        bottom = local.map(body).boundingRect().bottom()
        return sole + (min(sole, -bottom)-sole)*smooth((abs(self.angle)-.12)/.40)

    def silhouette(self):
        """从骨骼帧的透明度提取以骨骼根节点为原点的逻辑像素轮廓。"""
        size = self.rig.size // DENSITY
        mask = self.rig.frame.scaled(size, size).createAlphaMask(Qt.ThresholdDither)
        body = QRegion(QBitmap.fromImage(mask))
        return body.translated(round(-self.rig.base.x()/DENSITY), round(-self.rig.base.y()/DENSITY))

    def place_held(self, anchor, floor):
        """按鼠标抓点固定角色位置，提腿时限制角色轮廓穿过地面。"""
        if self.grip == LEG and abs(self.angle) > .12:
            # Roll on the silhouette until the mouse is high enough for the
            # head to clear the floor. Keep the ankle pinned during contact.
            body = self.silhouette()
            ankle = self.rig.grip_point(LEG, self.side)
            local_anchor = self.surface_basis().inverted()[0].map(anchor)

            def bottom_at(angle):
                """计算在固定脚踝和假设倾角下角色轮廓的最低桌面坐标。"""
                transform = QTransform().rotate(math.degrees(angle)).scale(self.facing, 1.)
                return local_anchor.y() - transform.map(ankle).y() + transform.map(body).boundingRect().bottom()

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
    def begin_frame(widget, ratio=None):
        """为给定窗体创建或复用当前像素密度的帧缓冲，并清除先前的绘制范围。"""
        if ratio is None:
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
        """返回按逻辑像素寻址的当前帧，用于命中检测。"""
        if self.frame.size() == self.size():
            return self.frame
        if self._logical_hit_image is None:
            self._logical_hit_image = self.frame.scaled(self.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        return self._logical_hit_image

    def capture_body_region(self):
        """提取并缓存角色本体的可点击轮廓。"""
        if self._body_region is not None:
            return self._body_region
        self._body_region = native_alpha_region(self.frame, self.size(), self._body_bounds, hit_test=True)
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
        """保存角色本体命中轮廓后，开启同一帧的覆盖层绘制。"""
        # Preserve the character silhouette before painting into the same frame.
        self.capture_body_region()
        return QPainter(self.frame)

    @property
    def input_region(self):
        """返回角色本体、特效、名称和媒体按钮组成的交互区域。"""
        if self.passes_mouse_input or self._input_extras is None:
            return QRegion()
        return self.body_region | self._input_extras

    def input_contains(self, point):
        """快速判断窗体局部坐标是否命中角色或交互覆盖层。"""
        if self.passes_mouse_input or self._input_extras is None:
            return False
        if self._input_extras.contains(point):
            return True
        if not self._body_bounds.contains(point):
            return False
        if self._body_region is not None:
            return self._body_region.contains(point)
        # Qt.ThresholdDither includes alpha values from 128 through 255.
        if self.frame.size() == self.size()*2:
            return self.frame.pixel(point*2) >> 24 >= 128
        return self.logical_hit_image().pixel(point) >> 24 >= 128

    def viewport_size(self, area):
        """留出坐姿、转体及头顶控件的空间，同时把窗体限制在当前屏幕内。"""
        height = self.rig.standing_height
        # Keep the viewport stable when a visitor gains or loses the target arrow.
        extra = head_badge.BADGE_HEIGHT+head_badge.ROW_GAP if self.owner else 0
        width, height = max(480, math.ceil(height*1.7)), max(370, math.ceil(height+156+extra))
        if self.orbit_enabled:
            # Resizing the swap chain as the feet change walls can expose a blank frame.
            width = height = max(width, height)
        elif abs(self.surface) == 1:
            width, height = height, width
        return min(area.width(), width), min(area.height(), height)

    def rotated_corner(self, area, root, width, height):
        center = root + self.basis().map(self.rig.flip_center())
        return QPointF(clamp(center.x()-width/2, area.left(), area.right()+1-width),
                       clamp(center.y()-height/2, area.top(), area.bottom()+1-height))

    def frame_corner(self, area, width, height):
        """返回当前姿态所需的逻辑窗体位置。"""
        if self.surface != DOWN or self.mode == "corner":
            return self.rotated_corner(area, self.root, width, height).toPoint()
        anchor = QPointF(width/2., height-72.)
        corner = self.root - anchor
        if self.portal:
            corner = QPointF(self.portal.corner(self))
        if self.mode in ("held", "pinned", "fall", "land") or (self.mode == "perch" and self.perch_progress < 1.):
            center = self.rig.flip_center()
            corner += self.basis().map(center) - QPointF(self.facing*center.x(), center.y())
        if self.mode in ("rest", "rise"):
            # Keep the viewport aligned with walking at the floor. Moving the
            # native window on the last frame briefly moves the old GPU image.
            corner.setY(clamp(self.rest_floor - anchor.y(), area.top(), area.bottom()+1-height))
            # A nearby occupied bench can shift the new seat away from the
            # starting pose. Keep the full seat in view during the transition.
            corner.setX(clamp(corner.x(), self.bench_rect.right()-width, self.bench_rect.left()))
        if self.mode in ("walk", "hover", "perch", "unperch"):
            corner.setX(clamp(corner.x(), area.left(), area.right()+1-width))
            corner.setY(clamp(corner.y(), area.top(), area.bottom()+1-height))
        elif (self.mode in ("held", "pinned", "fall", "land", "pair")
              and self.gpu_display is not None and self.gpu_display.available):
            # Use the walking viewport limits during movement and pair actions. Extend them
            # only when the sprite clears the small edge margin of its raster tile.
            sprite = self.basis().mapRect(self.rig.paint_rect()).translated(self.root)
            bounds = area.united(sprite.adjusted(6, 6, -6, -6).toAlignedRect())
            corner.setX(clamp(corner.x(), bounds.left(), bounds.right()+1-width))
            corner.setY(clamp(corner.y(), bounds.top(), bounds.bottom()+1-height))
        return corner.toPoint()

    def recover_frame(self, stage, error, failures):
        """只恢复出错角色，不重置位置、服装或其他角色的时钟。"""
        now = time.monotonic()
        if now >= self._next_render_log:
            self._next_render_log = now+30.
            log_render_error(self, stage, error)
        if failures < 2:
            return
        if self.gpu_display and self.gpu_display.available and not self.bench:
            self.gpu_display.use_software(str(error))
            self.rig.mesh_enabled = False
            return
        if failures < 3 or now < self._basic_until:
            return
        if self.mode not in ("walk", "hover", "rest", "rise"):
            return
        if stage != "present" and now >= self._next_rig_rebuild:
            self._next_rig_rebuild = now+5.
            if self.rebuild_rig():
                return
        if self.mode == "rest":
            self.start_rise()
        if not self.bench:
            self._basic_until = now+5.

    def rebuild_rig(self):
        """新模型实际画出一帧后才替换旧模型，失败时保留原句柄。"""
        previous = self.rig
        replacement = None
        try:
            replacement = Rig(previous.name, self.size_percent/100, separate_broom=True, outfit=previous.outfit)
            replacement.set_mount_visible(previous.mount_enabled)
            replacement.mount_suspended = previous.mount_suspended
            replacement.carrying, replacement.carry_side = previous.carrying, previous.carry_side
            replacement.clipboard_dropped = previous.clipboard_dropped
            if previous.wheelchair:
                replacement.set_wheelchair(True)
                replacement.chair_travel = previous.chair_travel
            elif self.mode == "rest":
                replacement.sit()
            elif self.mode == "hover":
                replacement.walk(False)
            else:
                replacement.set_walk_phase(previous.walk_phase())
            if previous.stool:
                replacement.set_stool(stool_race.Ride(self.facing))
            replacement.step(.3 if self.mode == "rest" else 0., self.side, 0., 0., face=self.face_override or 0)
            if replacement.frame.isNull() or replacement.paint_region.isEmpty():
                raise RuntimeError("重建后角色画面为空")
        except Exception as failure:
            if replacement is not None:
                replacement.close()
            log_render_error(self, "rebuild", failure)
            return False
        if self.desktop:
            self.desktop.eggs.interrupt(self)
        self.rig = replacement
        previous.close()
        return True

    def render_motion(self):
        if self.last_time < self._basic_until and self.mode in ("walk", "hover"):
            draw = self.rig.draw if self.rig.wheelchair or self.rig.stool else self.rig.draw_front
            self.timer.render(draw, self.present_basic_frame, immediate=True)
            return
        if (self.mode == "walk" and self.gpu_display and self.rig.paints_mesh()
                and not self.rig.carrying and self.descent is None and self.rig.name != TALULAH
                and not self.rig.has_walk_broom):
            area = self.display.availableGeometry()
            if not self.wall_badge_progress(area) and self.viewport_size(area) == (self.width(), self.height()):
                corner = self.frame_corner(area, self.width(), self.height())
                if self.gpu_display.can_reuse_input(self._painted_bounds, corner, QCursor.pos()):
                    self.timer.render(self.rig.draw_mesh, partial(self.redraw, reuse_input=True))
                    return
        self.timer.render(self.rig.draw, self.redraw, immediate=self.mode != "walk")

    def present_basic_frame(self):
        """临时只显示角色本体，避开失效的窗口叠层和特效。"""
        self.origin = self.place_view(self, self.display.availableGeometry(), self.root)
        self._painted_bounds = self._body_bounds = self.rect()
        self._body_region = self._logical_hit_image = None
        self._input_extras = QRegion()
        for button in self.buttons:
            button.hide()
        if self.background_layer:
            self.background_layer.hide()
        with self.begin_frame(self) as painter:
            painter.translate(self.origin)
            painter.setTransform(self.basis(), True)
            self.rig.paint(painter)
        if self.native_shape:
            set_visible_shape(self, visible_region(self.frame, self.size()))
        self.update()

    def transport_viewport(self, viewport, root, area=None):
        """将搬运窗体移到旋转姿态的外缘，保持桌面上的骨骼根节点位置。"""
        if self.rig.costume:
            # The composited costume renders into a full square with transparent margins.
            side = self.rig.size // DENSITY
            pixels = visible_region(self.rig.frame, QSize(side, side)).boundingRect()
            bounds = QRectF(pixels).translated(-self.rig.base/DENSITY)
        else:
            bounds = self.rig.paint_rect()
        if bounds.isEmpty():
            return viewport
        bounds = self.basis().mapRect(bounds).translated(root).toAlignedRect()
        bounds.adjust(-2, -self.badge_size()[1]-5, 2, 2)
        if area is not None:
            bounds = bounds.intersected(area)
        if bounds.isEmpty():
            return viewport
        width, height = max(viewport.width(), bounds.width()), max(viewport.height(), bounds.height())
        x = clamp(viewport.x(), bounds.right()+1-width, bounds.left())
        y = clamp(viewport.y(), bounds.bottom()+1-height, bounds.top())
        return QRect(x, y, width, height)

    def redraw(self, refresh_hover_area=False, *, reuse_input=False):
        """根据姿态和当前屏幕摆放窗体，绘制角色与覆盖内容并同步命中区域。

        切换角色或体型时可传入 refresh_hover_area，使媒体控件使用更新后的悬停轮廓。
        """
        if self.mode in ("cross", "enter", "exit"):
            self.effects.clear(self)
            self.draw_crossing()
            return
        area = self.display.availableGeometry()
        width, height = self.viewport_size(area)
        pair = self.desktop.pair_contact if self.desktop and self.mode == "pair" else None
        self._hand_overlay = None
        if pair is not None and pair.action in ("drag", "carry"):
            corner = self.frame_corner(area, width, height)
            geometry = self.transport_viewport(QRect(corner.x(), corner.y(), width, height), self.root)
            if self.geometry() != geometry:
                self.setGeometry(geometry)
            corner = geometry.topLeft()
        else:
            if width != self.width() or height != self.height():
                self.resize(width, height)
            corner = self.frame_corner(area, width, height)
            # Windows can move the previous GPU frame before swapping in the
            # new one. Only the invisible hit window may wait for a mask refresh.
            if not reuse_input and self.pos() != corner:
                self.move(corner)
        self.origin = self.root - QPointF(corner)
        ratio = self.devicePixelRatioF()
        # The shared seat uses each sitter's full-density frame, including labels.
        mesh_enabled = bool(self.gpu_display and self.gpu_display.supports_mesh
                            and self.control.room is None
                            and not self.bench and not self.portal and self.descent is None
                            and self.pin_hold.progress is None
                            and (self.mode != "gesture" or (self.desktop and self.desktop.gesture_action
                                 and self.desktop.gesture_action.action in ("wave", "nod")))
                            and (self.mode != "pair" or isinstance(pair, BroomRide)
                                 or (pair and pair.action == "high_five"))
                            and not self.rig.carrying
                            and (self.rig.name != TALULAH or time.monotonic() < self.effects.ready_at))
        mesh_changed = self.rig.mesh_enabled != mesh_enabled
        self.rig.mesh_enabled = mesh_enabled
        if self.rig.set_render_density(ratio) or mesh_changed or (self.rig.mesh_only and not reuse_input):
            self.rig.draw()
        mesh = self.rig.mesh_frame
        if self.rig.mesh_only:
            pose = self.basis() * QTransform.fromTranslate(self.origin.x(), self.origin.y())
            # New geometry reuses the input image. Count it once on framePresented.
            self._last_rendered_frame = None
            clip = area.translated(-corner).intersected(self.rect())
            badge = self.mesh_badge(clip)
            # Input and background coordinates still belong to the QWidget.
            self.origin = self.root - QPointF(self.pos())
            self.gpu_display.present(self.frame, mesh=mesh, pose=pose, badge=badge, corner=corner)
            self.redraw_background(self, self.origin, self.basis(), self.rect())
            return
        if reuse_input and self.pos() != corner:
            # Mesh generation fell back to a full input frame.
            self.move(corner)
        painter = self.begin_frame(self, 1. if mesh is not None else ratio)
        previous_bounds = self._painted_bounds
        body_bounds = self.rect()
        if self.portal:
            painter.save()
            painter.setClipRect(self.portal.clip(self))
            self.paint_front(painter)
            painter.restore()
        elif self.descent is None:
            drag_clip = self.rect()
            if pair is not None and pair.action == "drag" and pair.passenger is self:
                drag_clip.setBottom(min(drag_clip.bottom(), pair.area.bottom()-corner.y()))
                painter.setClipRect(drag_clip)
            front = self.paint_front(painter)
            body_bounds = front.intersected(drag_clip)
        else:
            self.descent.paint(painter, self, corner)
        hidden = QRegion()
        if self.control.room and self.control.depth > 0:
            # Clear the same pixels in the input and display frame. Name badges
            # are painted later so the player can still find a hidden operator.
            contact = self.control.furniture
            depth = contact.visible_depth if contact else self.control.depth/self.control.span
            hidden = self.control.room.occluded(self.geometry(), depth)
        painter.end()
        if not hidden.isEmpty():
            # 家具几乎盖住整个人时改为画在家具上方，保证还能看到并点回干员。
            body = visible_region(self.frame, self.size(), body_bounds)
            hidden = visible_occlusion(hidden, body)
            if not hidden.isEmpty():
                cutter = QPainter(self.frame)
                cutter.setClipRegion(hidden)
                cutter.setCompositionMode(QPainter.CompositionMode_Clear)
                cutter.fillRect(self.rect(), Qt.transparent)
                cutter.end()
        self._body_bounds = body_bounds
        self._logical_hit_image = None
        self._body_region = None
        if refresh_hover_area and self.mode == "hover":
            self.hover_area = self.body_region
        self.effects.layout(self)
        wall_progress = self.wall_badge_progress(area)
        area = area.translated(-corner).intersected(self.rect())
        media_region = self.layout_media(area)
        badge_width, badge_height = self.badge_size()
        if badge_width:
            left = clamp(round(self.overlay_center_x()-badge_width/2), area.left(), area.right()+1-badge_width)
            if wall_progress:
                left, top, self.badge_below = self.ceiling_badge(area, left, badge_width, badge_height, wall_progress)
            else:
                top, self.badge_below = self.badge_position(area, badge_height)
            self.badge_rect = QRect(left, top, badge_width, badge_height)
        else:
            self.badge_rect = QRect()
        self._input_extras = None if self.portal else (
            QRegion(self.name_rect) | QRegion(self.effects.target.toAlignedRect()) | media_region)
        countdown = self.pin_countdown_rect(area)
        if badge_width or self.portal or not countdown.isEmpty():
            overlaps = self._body_bounds.intersects(self.badge_rect.united(countdown))
            painter = self.overlay_painter() if self.portal or overlaps else QPainter(self.frame)
            self.paint_overlays(painter)
            if not countdown.isEmpty():
                self.paint_pin_countdown(painter, countdown)
            painter.end()
        painted = body_bounds.united(self.effects.target.toAlignedRect()).united(countdown)
        if badge_width:
            painted = painted.united(self.badge_rect.adjusted(-1, -1, 1, 1))
        self._painted_bounds = painted.intersected(self.rect())
        dirty = previous_bounds.united(self._painted_bounds)
        if self.gpu_display is not None and self.gpu_display.available:
            pose = self.basis() * QTransform.fromTranslate(self.origin.x(), self.origin.y()) if mesh else None
            badge = self.mesh_badge(area) if mesh and not wall_progress else self.badge_rect
            self.gpu_display.present(self.frame, self.buttons, mesh=mesh, pose=pose, badge=badge,
                                     contact=self._hand_overlay)
        # Windows layered windows already pass through zero-alpha pixels.
        # Cocoa and X11 need an explicit shape for native pointer routing.
        if self.native_shape:
            if self.cocoa_pointer is not None:
                dirty |= set_cocoa_paint_bounds(self, self._painted_bounds.united(media_region.boundingRect()))
            else:
                shape = (coarse_visible_region if render_quality() == "performance" else visible_region)(
                    self.frame, self.size(), self._painted_bounds)
                set_visible_shape(self, shape | media_region)
            self.update(dirty)
        elif self.gpu_display is not None and self.gpu_display.available:
            self.gpu_display.update_input(dirty, corner, QCursor.pos(), immediate=refresh_hover_area)
        else:
            self.update(dirty)
        clip = self.portal.clip(self) if self.portal else self.rect()
        self.redraw_background(self, self.origin, self.basis(), clip)
        if self.cocoa_pointer is not None:
            self.cocoa_pointer.update(self, QCursor.pos())

    def redraw_background(self, view, origin, basis, clip):
        """Keep scenery out of the sprite used for pointer hits and overlay masking."""
        broom = self.rig.broom_sprite(view.devicePixelRatioF()) if self.descent is None else None
        if view is self and not broom and self.descent is None and self.sprint:
            broom = self.sprint.trail(self)
        if view is self and self.bench:
            self.timer.compose(self.bench.redraw)
        elif broom:
            if view.background_layer is None:
                view.background_layer = BackgroundLayer(view, pet_window_flags())
            transform = basis * QTransform.fromTranslate(origin.x(), origin.y())
            view.background_layer.show_broom(broom, transform, clip, self.opacity_percent/100.)
        elif view.background_layer is not None:
            view.background_layer.hide()
        if BackgroundLayer.visible_layers:
            bounds = view._painted_bounds.translated(view.pos())
            BackgroundLayer.refresh_overlapping(view.background_bounds.united(bounds))
            view.background_bounds = bounds

    def paint_front(self, painter):
        """在当前根节点和姿态变换下绘制角色及手持文件，返回绘图边界。"""
        painter.save()
        painter.translate(self.origin)
        painter.setTransform(self.basis(), True)
        sprite = self.rig.paint(painter)
        if self.mode == "gesture" and self.desktop:
            gesture = self.desktop.gesture_action
            if isinstance(gesture, UseItem) and gesture.actor is self:
                sprite = sprite.united(gesture.paint_item(painter))
        bounds = painter.worldTransform().mapRect(sprite).toAlignedRect().adjusted(-1, -1, 1, 1)
        if self.rig.carrying:
            _file_hand()[0](painter, self)
            bounds = self.rect()
        painter.restore()
        self.paint_pair_contact(painter, self.origin)
        return bounds.intersected(self.rect())

    def paint_pair_contact(self, painter, origin):
        """把跨过搭档的关节绘回前景窗体，跨屏时沿用同一份世界坐标。"""
        if self.mode != "pair" or not self.desktop:
            return
        pair = self.desktop.pair_contact
        if (not pair or not pair.contact_active or pair.action in ("hug", "carry")
                or pair.pets[pair.front_index] is not self):
            return
        from deskpet.animation.contact_layers import paint_contact
        painter.save()
        painter.translate(origin-self.root)
        gpu_hands = pair.action == "high_five" and self.rig.mesh_frame is not None
        ratio = self.devicePixelRatioF() if gpu_hands else painter.device().devicePixelRatioF()
        patch = paint_contact(painter, pair, ratio)
        if gpu_hands and patch:
            point, tile = patch
            self._hand_overlay = (point + origin - self.root, tile)
        painter.restore()

    def carry_files(self, carrying):
        """切换角色的持文件姿态，并中止与持物冲突的舞蹈或社交动作。"""
        if self.rig.carrying == carrying:
            return
        if carrying and (self.mode in ("pair", "gesture") or self.social_walk):
            self.desktop.interrupt_actions(self)
        self.rig.carrying = carrying
        if carrying:
            self.rig.carry_side = max(self.rig.profile.hand_sides, key=lambda i: self.rig.palm(i).x())
            if self.desktop:
                self.desktop.drop_duet(self)
            if self.mode in ("dance", "hover"):
                self.mode = "walk"
                self.rig.walk(True)
            self.waiting_for_duet = False
        if self.local_guest and self.mode == "walk":
            self.rig.walk(not carrying)
        self.file_press = None
        self.redraw()

    @staticmethod
    def dropped_paths(mime):
        """取出拖放数据中的本地路径，拒绝文件浮条内部拖拽和非本地项目。"""
        if mime.hasFormat("application/x-ark-desktop-pet-file-shelf") or not mime.hasUrls():
            return []
        urls = mime.urls()
        return [url.toLocalFile() for url in urls] if all(url.isLocalFile() for url in urls) else []

    def dragEnterEvent(self, event):
        """在文件服务可用且拖入内容为本地文件时接受拖放会话。"""
        if not self.passes_mouse_input and self.desktop and not self.portal and self.dropped_paths(event.mimeData()):
            self.file_drag_over = self.input_contains(event.position().toPoint())
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dragMoveEvent(self, event):
        """根据文件路径和角色命中区域更新拖入是否可接受。"""
        self.file_drag_over = not self.portal and self.input_contains(event.position().toPoint())
        if self.file_drag_over and self.desktop and self.dropped_paths(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        """在文件拖离角色窗体后清除拖入标记。"""
        self.file_drag_over = False
        event.accept()

    def dropEvent(self, event):
        """校验落点与文件路径，将已接受的文件交给文件暂存管理器。"""
        self.file_drag_over = False
        paths = self.dropped_paths(event.mimeData())
        if (self.desktop and not self.portal and self.input_contains(event.position().toPoint())
                and paths and self.desktop.files.drop(self, paths)):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def activate_media(self, index):
        """向系统发送所点击的媒体指令，并显示可用的失败提示。"""
        message = send_media(index, self)
        if message:
            QToolTip.showText(QCursor.pos(), message, self.buttons[index])

    def overlay_center_x(self):
        if self.control_target and self.mode == "pair":
            # During a drag or a carry the root is by the feet, behind the carrier.
            return self.origin.x()+self.basis().map(self.rig.head_bounds().center()).x()
        if self.mode == "corner" or abs(self.surface) == 1:
            return self.origin.x() + self.basis().map(self.rig.flip_center()).x()
        return self.origin.x()

    @property
    def badge_arrow(self):
        """控制模式优先标记互动目标，取消选中后恢复原来的归属标记。"""
        if self.control_target:
            return "target"
        if self.local_guest:
            return None
        return "friend" if self.owner else "home"

    @property
    def name_rect(self):
        """只有显示文字的名牌可交互，箭头不扩大命中区域。"""
        if not self.owner or not self.show_head_labels or self.badge_rect.isEmpty():
            return QRect()
        return head_badge.label_rect(self.badge_rect)

    @property
    def arrow_rect(self):
        if not self.badge_arrow or self.badge_rect.isEmpty():
            return QRect()
        return head_badge.arrow_rect(self.badge_rect)

    def badge_size(self):
        """箭头和名字各占一行，隐藏其中一项时不为它留白。"""
        width = height = 0
        if self.owner and self.show_head_labels:
            width = clamp(self.fontMetrics().horizontalAdvance(self.owner)+16, head_badge.ARROW_WIDTH, 180)
            height = head_badge.BADGE_HEIGHT
        if self.badge_arrow:
            width = max(width, head_badge.ARROW_WIDTH)
            height += head_badge.BADGE_HEIGHT + (head_badge.ROW_GAP if height else 0)
        return width, height

    def walking_badge_tip(self):
        if (tip := getattr(self, "tenzin_tip", None)) is not None:
            return self.origin.y() + tip - self.root.y()
        # SilverAsh's bird flies independently above his head. model_layout
        # already measures the full wing clearance once across the walk cycle.
        if (self.rig.name == "凛御银灰" and self.mode in ("walk", "enter", "cross", "exit")
                and self.surface in (DOWN, UP)
                and not self.rig.stool and not self.rig.wheelchair and self.descent is None):
            return self.origin.y() + self.basis().map(QPointF(0., -self.rig.standing_height)).y()
        return None

    def badge_position(self, area, height):
        """优先放在头顶，贴顶倒立或上方空间不足时整组放在下方。"""
        low = area.top()+1
        high = max(low, area.bottom()-height)
        if self.portal:
            anchor = round(area.bottom()-6-self.rig.standing_height)
        elif not self.media_hover_bridge.isEmpty():
            anchor = self.media_hover_bridge.top()
        elif (tip := self.walking_badge_tip()) is not None:
            if self.surface == UP:
                return clamp(math.ceil(tip)+3, low, high), True
            anchor = math.floor(tip)
        elif self._body_region is None:
            anchor = native_alpha_top(self.frame, self._body_bounds)
        else:
            anchor = self.body_region.boundingRect().top()
        if not self.effects.target.isEmpty():
            anchor = min(anchor, math.floor(self.effects.target.top()))
        above = anchor-height-3
        if self.surface != UP and above >= low:
            return min(above, high), False
        below = max(self.body_region.boundingRect().bottom(), self.media_hover_bridge.bottom(),
                    self.effects.target.toAlignedRect().bottom())+4
        if below <= high or (self.surface == UP and above < low):
            return clamp(below, low, high), True
        return clamp(above, low, high), False

    def wall_badge_progress(self, area):
        """沿墙接近上沿时给标记留出绕行距离，进入转角前已移动到下方。"""
        if not self.orbit_enabled:
            return 0.
        if self.mode == "corner":
            return float(UP in (self.surface, -self.travel_direction))
        if self.mode != "walk" or abs(self.surface) != 1:
            return 0.
        distance = self.root.y()-area.top()-self.corner_margin(area)
        return clamp(1.-distance/96., 0., 1.)

    def ceiling_badge(self, area, left, width, height, t):
        """沿角色靠屏幕内的一侧移动标记，避免瞬间从头顶跳到底部。"""
        body = self.body_region.boundingRect().united(self.effects.target.toAlignedRect())
        side = body.left()-width-3 if self.surface == RIGHT else body.right()+4
        side = clamp(side, area.left(), area.right()+1-width)
        x = left+(side-left)*smooth(min(t, 1.-t)/.30)
        above, below = body.top()-height-3, body.bottom()+4
        y = above+(below-above)*smooth((t-.30)/.40)
        return round(x), clamp(round(y), area.top()+1, area.bottom()-height), t >= .5

    def mesh_badge(self, clip):
        """按当前骨骼更新 GPU 标记，命中区域仍与上一次栅格化的图像一致。"""
        if self.badge_rect.isEmpty() or self.mode != "walk":
            self._badge_head_y = None
            return self.badge_rect
        bounds = QRectF(self.badge_rect)
        y = self.walking_badge_tip()
        if y is None or (self.badge_below and self.surface != UP):
            head = self.basis().mapRect(self.rig.head_bounds())
            y = self.origin.y() + (head.bottom() if self.badge_below else head.top())
        if not self.rig.mesh_only or self._badge_head_y is None:
            self._badge_head_y = y
        bounds.moveLeft(clamp(self.overlay_center_x()-bounds.width()/2,
                              clip.left(), clip.right()+1-bounds.width()))
        bounds.moveTop(clamp(bounds.top()+y-self._badge_head_y,
                             clip.top()+1, clip.bottom()-bounds.height()))
        return bounds

    def layout_media(self, area):
        """在角色及其特效上方布局媒体按钮，返回这些按钮的命中区域。

        为头部标记留出额外空间。可用区域不足时隐藏按钮，按钮与角色之间的透明区域仅用于延续悬停。
        """
        region = QRegion()
        self.media_hover_bridge = QRect()
        if (self.mouse_passthrough or self.mode != "hover" or self.control.active
                or self.menu_open or self.rig.carrying):
            for button in self.buttons:
                button.hide()
            return region
        # Clear the full silhouette, including ears and raised hands. Extra
        # clearance at hover entry absorbs small idle motions.
        body = self.body_region.boundingRect()
        entry = self.hover_area.boundingRect()
        size = MEDIA_BUTTON_SIZE
        width = size*len(self.buttons)
        left = round(clamp(self.overlay_center_x()-width/2, area.left(), area.right()+1-width))
        bounds = body.adjusted(0, -3, 0, 3)
        if not entry.isEmpty():
            bounds |= entry.adjusted(0, -7, 0, 7)
        if not self.effects.target.isEmpty():
            bounds |= self.effects.target.toAlignedRect().adjusted(0, -5, 0, 5)
        below = self.surface == UP
        top = bounds.bottom()+1 if below else bounds.top()-size
        row = QRect(left, top, width, size)
        _, height = self.badge_size()
        badge = height+4 if height else 0
        reserved = row.adjusted(0, 0, 0, badge) if below else row.adjusted(0, -badge, 0, 0)
        fits = not body.isEmpty() and area.contains(reserved)
        # This corridor only keeps the row open. Desktop clicks between the
        # character and the buttons still pass through transparent pixels.
        if fits:
            self.media_hover_bridge = row.united(QRect(left, body.center().y(), width, 1))
        for i, button in enumerate(self.buttons):
            t = clamp((self.hover_time - .28 - .075*i)/.19, 0., 1.) if fits else 0.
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
        """将已经合成的角色帧画到桌面窗体。"""
        painted = self.blit_frame(self)
        if painted and not self.bench and (self.gpu_display is None or not self.gpu_display.available):
            self.record_rendered_frame()

    def record_rendered_frame(self):
        """Count each new character frame once, even if Qt repaints it again."""
        key = self.frame.cacheKey()
        if key and key != self._last_rendered_frame:
            self._last_rendered_frame = key
            self.rendered_frame_count += 1

    @staticmethod
    def blit_frame(widget):
        """将帧缓冲复制到目标窗体，清除已经变为透明的像素。"""
        painter = QPainter(widget)
        # Replace the previous frame, including pixels that became transparent.
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        if getattr(widget, "bench", None) and widget.native_shape:
            # Cocoa/X11 route clicks by the native hit shape.
            painter.fillRect(widget.rect(), Qt.transparent)
        else:
            if getattr(widget, "bench", None) and not (widget.gpu_display and widget.gpu_display.available):
                # Windows uses non-zero alpha for hits, as on the Qt Quick input surface.
                painter.fillRect(widget.rect(), Qt.transparent)
                painter.setOpacity(1/255)
            painter.drawImage(0, 0, widget.frame)
        return painter.end()

    def paint_overlays(self, painter):
        """绘制头部标记与传送门等位于角色帧上的元素。"""
        if self.portal:
            painter.save()
            painter.setClipRect(self.portal.clip(self))
            # Reveal the sender's whole name after the visitor crosses the plane.
            edge = self.badge_rect.left() if self.portal.visible_side > 0 else self.badge_rect.right()
            clearance = self.portal.visible_side*(self.x()+edge-self.portal.x)
            painter.setOpacity(smooth(clearance/12.))
            self.paint_badge(painter, self.badge_rect)
            painter.restore()
            self.portal.paint(painter, self)
        else:
            self.paint_badge(painter, self.badge_rect)

    def paint_badge(self, painter, rect):
        """在指定矩形中绘制可选的访客名牌及当前箭头。"""
        if rect.isEmpty():
            return
        kind = self.badge_arrow
        if self.owner and self.show_head_labels:
            label = head_badge.label_rect(rect)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(30, 30, 35, 218))
            painter.drawRoundedRect(label, 9, 9)
            painter.setPen(Qt.white)
            text = label.adjusted(6, 0, -6, 0)
            name = self.fontMetrics().elidedText(self.owner, Qt.ElideRight, text.width())
            painter.drawText(text, Qt.AlignCenter | Qt.TextSingleLine, name)
        if kind:
            arrow = head_badge.ownership_arrow(kind, self.badge_below, painter.device().devicePixelRatioF())
            painter.drawImage(head_badge.arrow_rect(rect).topLeft(), arrow)

    def pin_countdown_rect(self, area):
        """Keep the hold indicator above the silhouette and within the current screen."""
        if self.mode != "held" or self.pin_hold.progress is None or area.width() < 100 or area.height() < 27:
            return QRect()
        body = self.body_region.boundingRect()
        bounds = body.united(self.badge_rect).united(self.effects.target.toAlignedRect())
        x = clamp(body.center().x()-50, area.left(), area.right()-99)
        y = bounds.top()-32
        if y < area.top():
            if bounds.bottom()+32 <= area.bottom():
                y = bounds.bottom()+5
            elif bounds.right()+104 <= area.right():
                x, y = bounds.right()+5, bounds.top()
            elif bounds.left()-104 >= area.left():
                x, y = bounds.left()-104, bounds.top()
        y = clamp(y, area.top(), area.bottom()-26)
        return QRect(x, y, 100, 27)

    def paint_pin_countdown(self, painter, rect):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(25, 43, 51, 240))
        painter.drawRoundedRect(rect, 8, 8)
        progress = self.pin_hold.progress
        painter.setPen(QColor(232, 250, 252))
        painter.drawText(rect.adjusted(0, 0, 0, -5), Qt.AlignCenter, f"固定位置 {2.*(1.-progress):.1f}s")
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(111, 227, 211))
        bar = QRectF(rect.x()+8, rect.bottom()-5, (rect.width()-16)*progress, 3)
        painter.drawRoundedRect(bar, 1.5, 1.5)

    def track_tickle(self, event):
        """Recognize reversals over opaque torso pixels, away from controls and props."""
        if (self.passes_mouse_input or self.menu_open or event.buttons() != Qt.NoButton
                or self.mode not in ("walk", "hover", "pinned") or self.file_drag_over or self.file_press is not None):
            self.tickle_motion.reset()
            return
        inverse, _ = self.basis().inverted()
        local = inverse.map(event.position()-self.origin)
        collar, hip = self.rig.grip_point(CHEST, 0), self.rig.hip()
        margin = max(12., .12*self.rig.standing_height)
        torso = QRectF(collar, hip).normalized().adjusted(-margin, -margin*.35, margin, margin*.35)
        if not torso.contains(local) or not self.body_region.contains(event.position().toPoint()):
            self.tickle_motion.reset()
            return
        now = time.monotonic()
        if self.tickle_motion.update(event.globalPosition(), now):
            self.tickle_started = now

    def tickle_phase(self, now):
        if self.tickle_started is None:
            return None
        phase = (now-self.tickle_started)/TICKLE_DURATION
        if phase >= 1. or self.passes_mouse_input or self.menu_open or self.file_drag_over or self.file_press is not None:
            self.tickle_started = None
            return None
        return phase

    def apply_tickle(self, phase, *, pointing=None):
        if phase is None:
            return 0.
        contact = (self.grip, self.side) if self.mode == "pinned" else None
        return tickle_pose(self.rig, phase, .8, contact=contact, pointing=pointing,
                           smile=self.face_override is None)

    def mouseMoveEvent(self, event):
        """更新拖住的角色、文件拖出操作或可坐窗沿的反馈。"""
        if self.sprint:
            self.sprint.move(event)
        if self.passes_mouse_input or self.pointer_locked() or self.control.active:
            return
        if self.mode == "held" and self.pin_hold.origin is not None:
            if (event.globalPosition()-self.pin_hold.origin).manhattanLength() > self.pin_hold.tolerance:
                self.pin_hold.reset()
        self.track_tickle(event)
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
        """判断指定局部坐标是否命中角色当前手持的文件包。"""
        hit = self.basis().mapRect(_file_hand()[1](self).adjusted(-6, -6, 6, 6)).translated(self.origin)
        return hit.contains(position)

    def mouseDoubleClickEvent(self, event):
        """双击常驻干员切换主控，双击当前主控切换键盘控制。"""
        if self.hands_free_drag:
            self.mousePressEvent(event)
            return
        point = event.position()
        if (event.button() == Qt.LeftButton and not self.passes_mouse_input
                and not self.effects.target.contains(point)
                and not (self.rig.carrying and self.over_packet(point))
                and self.body_region.contains(point.toPoint())):
            if self.desktop and self in self.desktop.residents:
                if not self.desktop.make_primary(self):
                    QToolTip.showText(event.globalPosition().toPoint(), "主控正在忙，请稍后再试", self)
                    event.accept()
                    return
            if self.control.active:
                self.control.stop()
                event.accept()
                return
            if self.control.start():
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        """按点击目标处理持物、特效、坐姿起身或抓取角色。"""
        if self.passes_mouse_input or self.pointer_locked():
            return
        if self.sprint:
            self.sprint.press(self, event)
        if self.mode == "held":
            # Keep the explicit mouse grab across both releases, in either order.
            # A new left click resumes the normal drop path on its release.
            if event.button() == Qt.RightButton and event.buttons() & Qt.LeftButton:
                self.hands_free_drag = True
                self.pin_hold.reset()
            elif event.button() == Qt.LeftButton:
                self.hands_free_drag = False
            event.accept()
            return
        if event.button() != Qt.LeftButton:
            return
        if self.control.active:
            event.accept()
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
            if self.body_region.contains(event.position().toPoint()):
                self.rest_press = event.globalPosition()
                event.accept()
            return
        if self.mode == "rise":
            return
        target = self.pick_grip(event.position())
        if target is None:
            return
        if self.mode in ("pair", "gesture"):
            self.desktop.interrupt_actions(self, preserve_pose=True)
        self.interactionStarted.emit()
        self.grip, self.side = target
        self.pin_hold.reset()
        self.tickle_motion.reset()
        self.tickle_started = None
        self.pin_lifted = self.mode == "pinned"
        self.pin = None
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
        if self.mode in ("walk", "exit"):
            self.rig.walk(False)
        self.mode = "held"
        self.startle = .48
        self.setCursor(Qt.ClosedHandCursor)
        self.grabMouse()

    def cancel_pointer_interaction(self):
        """清除指针交互状态，并释放本窗体的鼠标抓取。"""
        if self.sprint:
            self.sprint.cancel()
        self.hands_free_drag = False
        self.grab_start = self.rest_press = self.file_press = None
        self.file_drag_over = False
        self.pin_hold.reset()
        self.pin_lifted = False
        self.tickle_motion.reset()
        self.tickle_started = None
        if self.mouseGrabber() is self:
            self.releaseMouse()
        self.unsetCursor()

    def update_pin_hold(self, cursor, area, now):
        """Pin the lifted contact after both quiet intervals have completed."""
        if self.hands_free_drag:
            return
        local = self.surface_basis().inverted()[0]
        floor = surface_floor(area, self.surface)+self.rig.support(self.angle*self.facing)[2]
        if self.grab_start is not None and local.map(self.grab_start-cursor).y() >= 12.:
            self.pin_lifted = True
        if (not self.pin_lifted or self.grab_start is None or floor-local.map(self.root).y() < 12.
                or self.exit_direction is not None or self.menu_open or not area.contains(cursor.toPoint())):
            self.pin_hold.reset()
        elif self.pin_hold.update(cursor, now):
            self.pin = PinnedPose(self.root+self.held_offset())
            self.cancel_pointer_interaction()
            self.clear_window_highlight()
            self.mode = "pinned"
            self.velocity = QPointF()

    def unpin(self):
        """Release a pinned contact through the existing landing animation."""
        self.cancel_pointer_interaction()
        self.pin = None
        self.begin_fall()
        self.skip_hover = True

    def is_rest_drag(self, position):
        """判断坐姿中的鼠标移动是否已超过系统拖拽阈值。"""
        return (position-self.rest_press).manhattanLength() >= QApplication.startDragDistance()

    def drop_lifted_files(self, cursor):
        """在角色被提腿达到足够高度或倾角时让手中物件掉落。"""
        if self.grip != LEG or not self.desktop or self.exit_direction is not None:
            return
        has_board = not self.rig.clipboard_dropped and not self.rig.clipboard_image.isNull()
        lift = self.grab_start-cursor if self.grab_start is not None else QPointF()
        lifted = self.surface_basis().inverted()[0].map(lift).y() >= 18*self.size_percent/100
        if (self.rig.carrying or has_board) and (lifted or abs(self.angle) >= math.pi/4):
            self.desktop.files.drop_from_hand(self)

    def mouseReleaseEvent(self, event):
        """处理松手后的取物、起身、窗沿入座或空中下落。"""
        if self.passes_mouse_input:
            return
        if self.sprint and self.sprint.release(self, event):
            return
        if self.hands_free_drag:
            event.accept()
            return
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
                self.place_held(cursor + self.grip_offset, surface_floor(self.display.availableGeometry(), self.surface))
            self.drop_lifted_files(cursor)
            offer = self.drag_window_offer(wait=True)
            self.clear_window_highlight()
            self.pin_hold.reset()
            self.pin_lifted = False
            if offer:
                seat, self.display, _ = offer
                self.start_perch(seat)
                return
            self.begin_fall()
            if self.desktop:
                self.desktop.eggs.released(self)

    def set_wheelchair(self, enabled):
        """落地时切换通用轮椅，立即用轮底或脚底重新贴地。"""
        if (self.rig.stool or has_fixed_seat(self.rig) or self.rig.wheelchair == enabled
                or self.mode not in ("walk", "hover") or self.portal or self.control.jump):
            return False
        if enabled:
            try:
                wheelchair_layers()
            except (OSError, RuntimeError) as error:
                log_render_error(self, "wheelchair", error)
                QToolTip.showText(QCursor.pos(), f"无法坐上轮椅：{error}", self)
                return False
        self.interactionStarted.emit()
        self.rig.set_wheelchair(enabled)
        self.rig.walk(self.mode == "walk")
        if self.control.active:
            self.root.setY(self.control.floor + self.ground_offset())
        else:
            self.align_to_surface(self.display.availableGeometry(), self.ground_offset())
        self.redraw(refresh_hover_area=True)
        return True

    def switch_role(self, name, outfit=""):
        """换用指定角色骨骼，并按当前座位、持物或抓取状态重新定位。"""
        if (name, outfit) != (self.rig.name, self.rig.outfit):
            try:
                replacement = Rig(name, self.size_percent/100, separate_broom=True, outfit=outfit)
            except (RuntimeError, OSError) as error:
                QMessageBox.warning(self, "角色切换失败", str(error))
                return
            if self.desktop and self is self.desktop.home:
                if self.desktop.stool_race and name != self.rig.name:
                    stool_race.stop(self.desktop)
                self.desktop.end_local_visits_for_role(name, immediate=True)
            if self.desktop and self.mode in ("pair", "gesture"):
                self.desktop.interrupt_actions(self)
            if replacement.has_mount:
                replacement.set_mount_visible(self.settings.value("showEyjaMount", True, type=bool))
            if self.rig.wheelchair and name == self.rig.name:
                replacement.set_wheelchair(True)
            if self.mode == "rise":
                self.finish_rise()
            if uses_seat(replacement) and self.mode in ("rest", "perch"):
                if self.mode == "rest":
                    self.leave_bench()
                else:
                    self.detach_window()
                self.mode = "walk"
                self.rest_progress = 0.
                self.rest_press = None
                self.unsetCursor()
            if self.mode in ("rest", "perch"):
                replacement.sit()
            elif self.mode != "walk":
                replacement.walk(False)
            fallen = self.desktop.files.fallen_packets.get(self) if self.desktop else None
            if fallen and fallen.clipboard:
                self.desktop.files.clear_fallen_packet(self)
            elif fallen:
                replacement.clipboard_dropped = not replacement.clipboard_image.isNull()
            if self.mode in ("held", "pinned") and self.grip == HAND:
                sides = replacement.profile.hand_sides
                if self.side not in sides:
                    self.side = sides[0]
            if uses_seat(replacement) and self.mode in ("held", "pinned", "fall", "land"):
                self.grip, self.side = CHEST, 0
                self.angle = self.spin = 0.
            replacement.step(.30 if self.mode in ("rest", "perch") else 0., self.side, self.weight, self.angle*self.facing,
                             self.air, self.leg_lag, 0., self.face_override or 0, grip=self.grip,
                             walk_broom=self.mode == "walk" and not self.rig.carrying)
            self.effects.clear(self)
            self.effects = OperatorEffects(name)
            if self.desktop:
                self.desktop.eggs.interrupt(self)
            self.sprint = Sprint() if name == "水灯心" else None
            previous, self.rig = self.rig, replacement
            self._next_render_log = self._next_rig_rebuild = self._basic_until = 0.
            if previous.carrying:
                self.rig.carrying = True
                self.rig.carry_side = max(self.rig.profile.hand_sides, key=lambda i: self.rig.palm(i).x())
            previous.close()
            if self.mode == "held":
                self.root = QPointF(QCursor.pos()) + self.grip_offset - self.held_offset()
            elif self.mode == "pinned":
                self.pin.align(self)
            if self.mode == "perch":
                self.refresh_perch()
                if self.window_seat:
                    self.place_on_window()
            if self.mode == "rest":
                self.refit_solo_bench()
                self.place_on_bench(self.rest_area())
            elif self.mode in ("walk", "hover") and not self.portal:
                if self.control.active:
                    self.root.setY(self.control.floor + self.ground_offset())
                else:
                    self.align_to_surface(self.display.availableGeometry(), self.ground_offset())
            self.setWindowTitle(name)
            if self.desktop and self is self.desktop.home:
                self.desktop.net.role = name
                self.desktop.net.outfit = outfit
                self.desktop.net.refresh_profile()
            self.hands = self.hover_time = 0.
            self.redraw(refresh_hover_area=True)
        self.leave_time = 0.

    def select_home_role(self, name, outfit=""):
        """只在应用成功后保存本机角色与该角色的服装偏好。"""
        if self.desktop and self is self.desktop.home:
            resident = next((pet for pet in self.desktop.residents if pet.rig.name == name), None)
            if resident is not None:
                if self.desktop.make_primary(resident):
                    resident.select_home_role(name, outfit)
                return
        self.switch_role(name, outfit)
        if (self.rig.name, self.rig.outfit) == (name, outfit):
            self.settings.setValue("role", name)
            self.settings.setValue(f"outfits/{ROSTER[name].asset}", outfit)

    @property
    def menu_open(self):
        """判断右键菜单或角色选择窗口是否正在占用交互。"""
        return self._menu_open or self.role_picker is not None

    @property
    def can_switch_role(self):
        """判断当前动作是否允许用户切换角色。"""
        return self.descent is None and self.mode != "flip"

    def show_role_picker(self):
        """打开头像选择界面，复用已经显示的选择器。"""
        if self.role_picker is not None:
            self.role_picker.showNormal()
            self.role_picker.raise_()
            self.role_picker.activateWindow()
            return
        if not self.can_switch_role:
            return
        from deskpet.desktop.role_picker import RolePicker

        defaults = {name: asset for name in ROSTER if (asset := default_outfit(self.settings, name)) is not None}
        selections = {name: saved_outfit(self.settings, name) for name in ROSTER if name not in defaults}
        picker = RolePicker(self.rig.name, self.display.availableGeometry(), self,
                            outfit=self.rig.outfit, selections=selections, defaults=defaults,
                            visit_blocks=self.desktop.visit_blocks if self.desktop else None)
        picker.default_changed.connect(partial(set_default_outfit, self.settings))
        self.role_picker = picker

        def finish(result):
            """在选择窗口结束后按结果切换角色，并释放该窗口。"""
            self.role_picker = None
            if result == QDialog.Accepted and self.can_switch_role:
                self.select_home_role(picker.role, picker.outfit)
            picker.deleteLater()

        picker.finished.connect(finish)
        picker.show()

    def pointer_locked(self):
        """访客步行离场时仍可交互，跨屏交接和传送门动画期间暂停输入。"""
        return (self.portal is not None or self.mode in ("cross", "enter", "corner")
                or (self.mode == "exit" and self.exit_direction is None))

    def visible_departure(self):
        """判断普通离场的角色本体是否仍有一部分留在屏幕里。"""
        return (self.exit_direction is not None and self.mode in ("walk", "hover", "exit")
                and not self.pointer_locked() and not self.isHidden() and not self._body_bounds.isEmpty())

    def update_hover(self, cursor, dt, *, tickling=False):
        """根据全局鼠标位置推进停步、举手及离开后的恢复计时。"""
        if self.mouse_passthrough or self.mode not in ("walk", "hover", "exit"):
            return
        local = self.mapFromGlobal(cursor.toPoint())
        over_body = tickling or self.input_contains(local)
        if self.file_drag_over and not self.rect().contains(local):
            self.file_drag_over = False
        if not over_body and self.captures_pointer() and not left_button_pressed():
            self.file_press = None
            for button in self.buttons:
                button.setDown(False)
        if self.rig.carrying and self.desktop:
            over_body |= self.desktop.files.over_shelf(self, cursor.toPoint())
        if self.mode != "hover":
            if self.skip_hover:
                if over_body and not (self.menu_open or tickling):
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
            if not (self.menu_open or tickling):
                self.hover_time = min(1.2, self.hover_time + dt)
        else:
            self.leave_time += dt
            if self.leave_time >= .30:
                self.mode = "walk"
                self.rig.walk(True)

    def contextMenuEvent(self, event):
        """按角色状态构建右键动作及设置菜单，并执行选中的操作。"""
        if self.hands_free_drag:
            event.accept()
            return
        if (self.passes_mouse_input or self.pointer_locked()
                or (self.mode == "exit" and not self.visible_departure())):
            return
        self.control.stop()
        pair = self.desktop.pair_contact if self.desktop and self.mode == "pair" else None
        if pair is not None and pair.action == "drag" and pair.hold:
            menu = QMenu(self)
            release = menu.addAction("结束拖行")
            release.setEnabled(pair.phase not in ("release", "rise"))
            selected = menu.exec(event.globalPos())
            menu.deleteLater()
            if selected == release and release.isEnabled() and self.desktop.pair_contact is pair:
                pair.request_release()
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
        if self.mode == "exit":
            self.mode = "hover"
            self.rig.walk(False)
            self.hover_area = self.body_region
            self.hover_time, self.leave_time = 1.2, 0.
        if self.mode == "dance":
            self.mode = "hover"
            self.dance_blend = 0.
        partner = self.desktop.nearby_contact_partner(self) if self.desktop else None
        gestures = [(label, command) for label, command in (("点头", "nod"), ("单手招呼", "wave"), ("行礼", "bow"))
                    if self.desktop and self.desktop.gesture_available(self, command)]
        from deskpet.animation.actions.broom_ride import ANGELINA
        seated = uses_seat(self.rig)
        can_fly_solo = self.desktop and self.rig.name == ANGELINA and not seated and self.desktop.contact_available(self)
        can_use_item = self.desktop and self.desktop.gesture_available(self, "use_item")
        self._menu_open = True
        menu = QMenu(self)
        menu.addAction("单人操作").setEnabled(False)
        outfit_actions = self.add_outfit_actions(menu)
        rest = menu.addAction("坐下休息")
        flip = menu.addAction("后空翻")
        unpin = menu.addAction("解除固定") if self.mode == "pinned" else None
        for action in (rest, flip):
            action.setEnabled(not seated and self.surface == DOWN and self.mode in ("walk", "hover"))
        chair = sheep = race = reverse = cup = None
        if stool_race.can_lead(self):
            race = menu.addAction("结束圆凳滑行" if self.desktop.stool_race else "全员圆凳滑行")
            if self.desktop.stool_race:
                reverse = menu.addAction("全员转身")
        if not has_fixed_seat(self.rig) and not self.rig.stool:
            chair = menu.addAction("离开轮椅" if seated else "坐上轮椅")
            chair.setEnabled(self.mode in ("walk", "hover") and not self.portal)
        if self.rig.has_mount:
            sheep = menu.addAction("显示小羊")
            sheep.setCheckable(True)
            sheep.setChecked(self.rig.mount_enabled)
        policy_actions = {}
        broom_actions = {}
        if can_fly_solo:
            broom_actions[menu.addAction("骑魔法扫帚")] = None
        if self.desktop:
            for label, command in gestures:
                policy = {"op": command}
                if partner is not None:
                    policy["target"] = "partner"
                policy_actions[menu.addAction(label)] = policy
            if can_use_item:
                for item, prop in INTERACTION_PROPS.items():
                    policy_actions[menu.addAction(prop.label)] = {"op": "use_item", "item": item}
        if not self.owner:
            self.add_dance_actions(menu)
        if partner is not None:
            menu.addSeparator()
            menu.addAction("多人操作").setEnabled(False)
            if (not self.rig.stool and not partner.rig.stool and seated != uses_seat(partner.rig)
                    and UOFFICIAL not in (self.rig.name, partner.rig.name)):
                pusher = partner if seated else self
                pace = "跑" if pusher.rig.name in RUNNING_PUSHERS else "走"
                label = f"让{partner.rig.name}推我{pace}" if seated else f"推着{partner.rig.name}{pace}"
                policy_actions[menu.addAction(label)] = {
                    "op": "push_wheelchair", "actor": "partner" if seated else "self",
                    "target": "self" if seated else "partner",
                }
            for label, command in ((f"拖拉{partner.rig.name}", "drag"),
                                   (f"拉着{partner.rig.name}的手跑", "hand_run"),
                                   (f"把{partner.rig.name}扛上肩", "carry"),
                                   (f"和{partner.rig.name}击掌", "high_five"),
                                   (f"和{partner.rig.name}拥抱", "hug")):
                if not pair_allowed(command, self, partner):
                    continue
                policy = {"op": command, "target": "partner"}
                if command == "drag":
                    policy["hold"] = False
                policy_actions[menu.addAction(label)] = policy
            if ANGELINA in (self.rig.name, partner.rig.name) and pair_allowed("broom_ride", self, partner):
                broom_actions[menu.addAction("一起坐安洁莉娜的魔法扫帚")] = partner
        load_policy_action = None
        menu.addSeparator()
        if self.desktop:
            load_policy_action = menu.addAction("执行动作策略…")
            menu.addSeparator()
        send_home = block_visit = remove_resident = None
        join_actions = {}
        if self.desktop and self in self.desktop.residents:
            remove_resident = menu.addAction("移出常驻队列")
            menu.addAction("设置", self.desktop.home.show_settings)
        elif self.owner:
            if self.desktop:
                desk = self.desktop
                if self.rig.name in desk.resident_roles:
                    menu.addAction("已在常驻队列").setEnabled(False)
                elif len(desk.resident_roles) < MAX_RESIDENTS:
                    join_actions[menu.addAction("加入常驻队列")] = None
                else:
                    replace_menu = menu.addMenu("加入常驻队列")
                    # PySide can drop the submenu with a temporary menuAction
                    # wrapper while the menu is open. Keep it through exec().
                    replace_entry = replace_menu.menuAction()
                    replace_entry.setToolTip("常驻队列已满，请选择要替换的干员")
                    for member in (desk.home, *desk.residents):
                        suffix = "（主控）" if member is desk.home else ""
                        action = replace_menu.addAction(f"替换 {member.rig.name}{suffix}")
                        action.setEnabled(member is not desk.home or desk.can_change_primary())
                        join_actions[action] = member
            send_home = menu.addAction("请访客离开" if self.local_guest else "送回主人身边")
            if self.local_guest and self.desktop:
                blocks = self.desktop.visit_blocks
                block_visit = menu.addAction(blocks.action_text(self.rig.name))
        else:
            if self.desktop and sys.platform == "win32":
                menu.addAction("动捕直播间…", self.desktop.show_studio)
            if self.desktop and self is self.desktop.home:
                # The transient context menu must not take ownership of the tray action.
                cup = menu.addAction("圆凳竞赛")
            menu.addAction("基建宿舍…", self.show_room_picker)
            menu.addAction("设置", self.show_settings)
            if self.desktop:
                self.desktop.add_recall_action(menu)
            menu.addAction("退出桌宠", QApplication.quit)
        selected = menu.exec(event.globalPos())
        self._menu_open = False
        if selected in outfit_actions:
            outfit_role, outfit = outfit_actions[selected]
            if (outfit_role == self.rig.name and self.can_switch_role
                    and not self.pointer_locked() and outfit_available(outfit_role, outfit)):
                if not self.owner:
                    self.select_home_role(outfit_role, outfit)
                elif self.desktop and self in self.desktop.visitor_pets:
                    self.switch_role(outfit_role, outfit)
                    if self in self.desktop.residents:
                        self.desktop.remember_outfit(self)
        elif unpin is not None and selected == unpin:
            self.unpin()
        elif selected == rest:
            self.start_rest()
        elif selected == flip:
            self.start_flip()
        elif cup is not None and selected == cup:
            self.desktop.toggle_cup()
        elif race is not None and selected == race:
            QToolTip.showText(event.globalPos(), stool_race.toggle(self), self)
        elif reverse is not None and selected == reverse:
            stool_race.reverse(self)
        elif chair is not None and selected == chair:
            self.set_wheelchair(not seated)
        elif sheep is not None and selected == sheep:
            self.rig.set_mount_visible(sheep.isChecked())
            self.settings.setValue("showEyjaMount", sheep.isChecked())
            if self.mode in ("walk", "hover"):
                self.rig.step(0., self.side, 0., 0., face=self.face_override or 0)
                self.align_to_surface(self.display.availableGeometry(), self.ground_offset())
                self.redraw(refresh_hover_area=True)
        elif selected in broom_actions:
            if not self.desktop.start_broom_flight(self, broom_actions[selected]):
                QToolTip.showText(event.globalPos(), "当前站位或状态无法起飞", self)
        elif selected in policy_actions:
            if not self.desktop.run_policy(policy_actions[selected], self, partner):
                QToolTip.showText(event.globalPos(), "当前站位或状态无法执行这个动作", self)
        elif load_policy_action is not None and selected == load_policy_action:
            self.desktop.open_policy(self, partner)
        elif selected in join_actions:
            if self.desktop.add_visitor_to_residents(self, replace=join_actions[selected]):
                count = len(self.desktop.resident_roles)
                QToolTip.showText(event.globalPos(), f"{self.rig.name}已加入常驻队列（{count}/{MAX_RESIDENTS}）", self)
        elif remove_resident is not None and selected == remove_resident and self in self.desktop.residents:
            menu.deleteLater()
            self.desktop.remove_resident(self)
            return
        elif send_home is not None and selected == send_home:
            self.sendHome.emit()
        elif block_visit is not None and selected == block_visit:
            blocks.toggle(self.rig.name)
        menu.deleteLater()

    def add_outfit_actions(self, menu):
        """主控换装沿用选择器的保存逻辑，访客换装只影响本机这次显示。"""
        name = self.rig.name
        choices = outfit_choices(name)
        if len(choices) < 2 or (self.owner and not self.desktop):
            return {}
        submenu = QMenu("切换皮肤", menu)
        menu.addMenu(submenu)
        submenu.setEnabled(self.can_switch_role)
        preferred = default_outfit(self.settings, name)
        actions = {}
        for asset, title in choices:
            available = outfit_available(name, asset)
            current = asset == self.rig.outfit
            if current:
                title += "（使用中）"
            if asset == preferred:
                title += "  ★ 默认"
            if not available:
                title += "（未安装）"
            action = submenu.addAction(QIcon(portrait(name, asset)), title)
            action.setIconVisibleInMenu(True)
            action.setData(asset)
            action.setCheckable(True)
            action.setChecked(current)
            action.setEnabled(available and not current)
            if action.isEnabled():
                actions[action] = (name, asset)
        return actions

    def add_dance_actions(self, menu):
        """向菜单添加随音乐起舞开关，开启时显示节拍、情绪和段落。"""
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

    def show_room_picker(self):
        """管理本机主控双击时显示的宿舍。"""
        from deskpet.rooms import store
        from deskpet.rooms.dialog import RoomDialog

        self.control.stop()
        try:
            dialog = RoomDialog(self)
        except store.RoomError as error:
            QMessageBox.warning(self, "基建宿舍", str(error))
            return
        if dialog.exec() == QDialog.Accepted:
            if dialog.show_on_desktop:
                # 让右键菜单先释放桌宠，再直接把房间铺到桌面。
                QTimer.singleShot(0, self.enter_room)
            else:
                message = "已应用宿舍，双击主控干员进入" if store.selected() else "已关闭宿舍"
                QToolTip.showText(QCursor.pos(), message, self)
        dialog.deleteLater()

    def enter_room(self):
        if self.control.start():
            self.control.hint.set_status("宿舍已铺到桌面 · 按 E 布置家具")
        else:
            QToolTip.showText(QCursor.pos(), "宿舍已应用，双击主控后按 E 布置家具", self)

    def show_settings(self, *, network=False):
        """从桌宠或托盘打开同一设置窗口，出访时也可使用。"""
        self.control.stop()
        from deskpet.desktop.settings import SettingsDialog
        if self.settings_dialog is None:
            dialog = SettingsDialog(self, SIZE_OPTIONS)
            self.settings_dialog = dialog

            def closed():
                """关闭时释放设备列表及信号连接。"""
                dialog.home.settings_dialog = None
                dialog.deleteLater()

            dialog.finished.connect(closed)
        dialog = self.settings_dialog
        if network:
            dialog.show_network()
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    @property
    def window_seating_enabled(self):
        """返回该桌宠当前是否允许坐上应用窗口的边缘。"""
        home = self.desktop.home if self.desktop else self
        return home._window_seating_enabled

    def set_face_override(self, face):
        self.face_override = face
        self.settings.setValue("faceOverride", -1 if face is None else face)

    @property
    def show_head_labels(self):
        home = self.desktop.home if self.desktop else self
        return home._show_head_labels

    def set_show_head_labels(self, enabled):
        """同步更新本机、访客和正在离场的干员，保留每个人的归属。"""
        self._show_head_labels = enabled
        self.settings.setValue("showHeadLabels", enabled)
        pets = (self, *self.desktop.visitor_pets, *self.desktop.leaving) if self.desktop else (self,)
        for pet in pets:
            pet.redraw()

    def set_character_opacity(self, percent):
        self.settings.setValue("opacityPercent", percent)
        for pet in (self, *self.desktop.visitor_pets) if self.desktop else (self,):
            pet.opacity_percent = percent
            for view in (pet, pet.edge_view) if pet.edge_view else (pet,):
                if view.gpu_display is None:
                    view.setWindowOpacity(percent/100.)
                else:
                    view.gpu_display.set_opacity(percent/100.)
                if view.background_layer is not None:
                    view.background_layer.set_opacity(percent/100.)

    @property
    def passes_mouse_input(self):
        return self.mouse_passthrough or self.flight_passthrough

    def captures_pointer(self):
        """Keep receiving movement and button releases for the pet's active press."""
        return (self.mode == "held" or self.file_press is not None or self.rest_press is not None
                or (self.mode == "hover" and any(button.isDown() for button in self.buttons)))

    def sync_mouse_input(self, *, preserve_window=False):
        """Apply the saved preference and temporary flight state to the native window."""
        enabled = self.passes_mouse_input
        if self.testAttribute(Qt.WA_TransparentForMouseEvents) == enabled:
            return
        visible = self.isVisible()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, enabled)
        self.setAcceptDrops(not enabled)
        if self.cocoa_pointer is not None:
            self.cocoa_pointer.update(self, QCursor.pos())
            return
        if preserve_window and visible and QApplication.platformName() == "windows":
            from deskpet.desktop.windows_performance import set_layered_input_passthrough

            if set_layered_input_passthrough(int(self.winId()), enabled):
                return
        self.setWindowFlag(Qt.WindowTransparentForInput, enabled)
        if visible:
            self.show()
            if self.window_seat and not self.perch_suspended:
                self.host_layer.sync(self, self.window_seat.window_id)

    def set_flight_passthrough(self, enabled):
        self.flight_passthrough = enabled
        self.sync_mouse_input(preserve_window=True)
        self.redraw()

    def set_mouse_passthrough(self, enabled):
        if enabled:
            self.control.stop()
        self.settings.setValue("mousePassthrough", enabled)
        for pet in (self, *self.desktop.visitor_pets) if self.desktop else (self,):
            if pet.mouse_passthrough == enabled:
                continue
            pet.cancel_pointer_interaction()
            pet.file_drag_over = False
            pet.mouse_passthrough = enabled
            if pet.mode == "hover":
                pet.mode = "walk"
                pet.rig.walk(True)
            elif pet.mode == "held":
                pet.leave_window()
            pet.hands = pet.hover_time = 0.
            pet.sync_mouse_input()
            pet.redraw()
        if self.desktop:
            self.desktop.sync_recall_button()

    def set_window_seating_enabled(self, enabled):
        """保存窗沿入座设置，并处理关闭时的现有窗沿状态。"""
        self._window_seating_enabled = enabled
        self.settings.setValue("windowSeatingEnabled", enabled)
        if not enabled:
            pets = (self, *self.desktop.visitor_pets) if self.desktop else (self,)
            for pet in pets:
                pet.clear_window_highlight()
                if pet.perch_suspended:
                    pet.leave_window()
                elif pet.mode == "perch":
                    pet.start_window_descent()

    def stop_music(self):
        """请求系统音频采集线程停止。"""
        if self.music:
            self.music.stop_event.set()

    def toggle_music(self, enabled):
        """根据设置启动或停止随音乐起舞所需的音频采集。"""
        if not enabled:
            self.stop_music()
            return
        if self.music and self.music.thread.is_alive():
            return
        self.music = MusicInput(self.rig.api)
        self.music.thread.start()

    def dance_travel_bounds(self, reach):
        """沿当前行走边缘计算舞步范围，为角色轮廓预留余量。"""
        area = self.surface_basis().inverted()[0].mapRect(QRectF(self.display.availableGeometry()))
        margin = min(self.edge_span(), area.width()*.5)
        # Reserve room for the silhouette without moving a dancer that
        # started inside the margin. Keep the entire routine near its start.
        home = self.dance_home_x
        left = max(home-reach, min(home, area.left()+margin))
        right = min(home+reach, max(home, area.right()-margin))
        return left, right

    def advance_dance_travel(self, previous, beat, weight, blend):
        """根据相邻节拍的舞步增量移动角色，并限制在舞动范围内。"""
        if weight < .0001:
            return 0.
        start = self.rig.dance_travel(previous % 8.)
        delta = self.rig.dance_travel(beat)-start
        reach = self.rig.dance_travel(4.)
        left, right = self.dance_travel_bounds(reach)
        position = project(self.root, WALK_DIRECTION[self.surface])
        available = right-position if delta*self.facing >= 0. else position-left
        remaining = reach-start if delta >= 0. else start
        if remaining > .0001:
            weight *= clamp(available/remaining, 0., 1.)
        # Integrate only the moving step. Fading its weight, changing size or
        # resetting a phrase mid-dance therefore cannot spring back to home.
        self.root += along(self.travel_direction, delta*weight*blend)
        return weight

    def approach_dance(self, target_x, dt, floor):
        """让角色贴地走向共舞或应援的目标位置，并判断是否到位。"""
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
        """根据节拍与乐句推进舞姿、转身和位移，返回是否处理了当前帧。

        共舞可传入共享的音乐状态、拍数和编舞选择。
        """
        if self.rig.carrying or self.file_drag_over:
            return False
        external = state is not None
        if not external and self.music is None and self.mode != "dance":
            return False
        if not external:
            state = self.music.state if self.music and not self.music.stop_event.is_set() else Rhythm()
        playing = now-state.audible < .85
        if self.mode != "dance":
            # 鼠标还停在角色身上时也可以直接起跳，不必先把指针移开。
            if self.mode not in ("walk", "hover") or not playing or self.menu_open:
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
            self.dance_home_x = project(self.root, WALK_DIRECTION[self.surface])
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
        if uses_seat(self.rig):
            # Follow the beat in the chair, with the wheels planted throughout.
            reach = (.42 - .35*math.cos(math.tau*self.dance_beats))*smooth(self.dance_blend)
            self.rig.step(dt, self.side, 0., 0., face=self.face_override or 0, hands=reach)
            self.root = grounded_point(self.root, self.surface, floor, self.ground_offset())
            self.redraw()
            return True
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
                        position = project(self.root, WALK_DIRECTION[self.surface])
                        ahead = right-position if self.facing > 0 else position-left
                        behind = position-left if self.facing > 0 else right-position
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
        self.root = grounded_point(self.root, self.surface, floor, self.ground_offset()-lift)
        self.redraw()
        return True

    def leave_bench(self):
        """移除角色的板凳占用，将显示板凳的职责转交给仍在座的角色。"""
        self._bench_watch.stop()
        self.rest_until = None
        if self.bench:
            bench = self.bench
            self.rest_press = None
            side = next((side for side, pet in bench.occupants.items() if pet is self), None)
            if side is not None:
                del bench.occupants[side]
            self.bench = None
            if self.background_layer is not None:
                self.background_layer.hide()
            if bench.occupants:
                # Reuse the other sitter's completed frame. Its rig may be mid-update.
                bench.redraw()

    def seat_margins(self):
        """计算当前角色坐在窗沿时所需的左右和垂直空间。"""
        left, right, above, below = self.rig.seat_bounds
        if self.facing < 0:
            left, right = right, left
        pad = 4.
        pelvis = 6.*self.size_percent/100
        width, height = self.badge_size()
        if width:
            half_badge = width/2
            left, right = max(left, half_badge), max(right, half_badge)
            above += height+3
        return left+pad, right+pad, above+pelvis+pad, max(0., below-pelvis)+pad

    def drag_window_offer(self, wait=False):
        """在角色拖动点附近查找当下可以坐的窗沿。"""
        if (self.mode != "held" or self.surface != DOWN or self.gravity_direction != DOWN or uses_seat(self.rig)
                or self.exit_direction is not None or not self.window_seating_enabled):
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
        """在符合距离和空间限制的拖动候选窗沿绘制柔光。"""
        offer = self.drag_window_offer()
        if offer is None:
            self.clear_window_highlight()
            return
        if self.window_highlight is None:
            self.window_highlight = WindowHighlight(self, pet_window_flags())
        self.window_highlight.set_target(*offer)

    def clear_window_highlight(self):
        """清除当前窗沿高亮并隐藏其覆盖层。"""
        if self.window_highlight is not None:
            self.window_highlight.clear()

    def showEvent(self, event):
        super().showEvent(event)
        if self.bench:
            self.bench.redraw()
        if self.cocoa_pointer is not None:
            self.cocoa_pointer.show(self)

    def hideEvent(self, event):
        """隐藏桌宠时清理角色特效和拖动中的窗沿高亮。"""
        if self.desktop:
            self.desktop.eggs.interrupt(self)
        self.control.stop()
        if self.cocoa_pointer is not None:
            self.cocoa_pointer.hide(self)
        self.effects.clear(self)
        self.clear_window_highlight()
        if self.background_layer is not None:
            self.background_layer.hide()
        if self.bench:
            self.bench.redraw()
        BackgroundLayer.refresh_overlapping(self.background_bounds)
        super().hideEvent(event)

    def start_perch(self, seat):
        """进入窗沿坐姿，记录目标窗口并启动落座过渡。"""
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
        self.perch_missing_since = None
        self.perch_pending_frame = None
        self.perch_poll = time.monotonic()+.10
        self.rest_press = None
        self.mode = "perch"
        self.host_layer.sync(self, seat.window_id)
        self.hover_time = self.spin = self.leg_rate = 0.
        self.rig.sit(self.perch_duration)
        self.setCursor(Qt.PointingHandCursor)
        self.redraw()

    def refresh_perch(self):
        """跟踪宿主窗口的移动、改变大小与消失，更新窗沿坐标或离座状态。"""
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
        if seen:
            self.perch_missing_since = None
        else:
            # Full-screen transitions and desktop moves can omit a window
            # from a few snapshots. A minimized host stays absent.
            self.perch_pending_frame = None
            now = time.monotonic()
            if self.perch_missing_since is None:
                self.perch_missing_since = now
            if now - self.perch_missing_since >= .30 or not window_exists(window_id):
                self.leave_window()
                self.reveal_on_desktop()
            return
        if best:
            _, seat, screen = best
            previous = self.window_seat.rect
            # The Dock's minimize animation briefly advertises moving,
            # stretched window frames. Confirm a large move with a resize
            # before moving the perch. Ordinary moves can still track live.
            moved = (seat.rect.topLeft() - previous.topLeft()).manhattanLength()
            if moved > 64 and seat.rect.size() != previous.size() and seat.rect != self.perch_pending_frame:
                self.perch_pending_frame = QRect(seat.rect)
                return
            self.perch_pending_frame = None
            self.display = screen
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
            self.reveal_on_desktop()
        else:
            self.perch_pending_frame = None
            if not self.perch_suspended:
                self.perch_suspended = True
                self.hide()

    def detach_window(self):
        """解除角色与宿主窗口的关联并恢复桌宠层级。"""
        self.window_seat = None
        self.host_layer.sync(self, 0)
        if self.perch_suspended:
            self.perch_suspended = False
            self.show()

    def place_on_window(self):
        """根据窗沿位置和入座进度计算角色根节点。"""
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
        """根据入座进度返回碰到窗沿时的短暂压缩权重。"""
        p = self.perch_progress
        return smooth((p-.65)/.16)*(1.-smooth((p-.81)/.19))

    def advance_perch(self, dt, now):
        """推进窗沿坐姿的过渡、宿主跟踪与听音乐时的摆脚。"""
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
        """结束窗沿坐姿并进入下落状态，主动跳下时加入起跳速度。"""
        if self.descent:
            self.descent.release(self)
        self.detach_window()
        self.rest_press = None
        self.unsetCursor()
        self.begin_fall()
        self.grip, self.side = CHEST, 0
        self.spin = self.grip_speed = self.leg_lag = self.leg_rate = 0.
        self.weight = self.air = .9
        self.velocity = QPointF(90.*self.facing, -175.)*(self.size_percent/100) if jump else QPointF()
        self.rig.walk(False)
        self.skip_hover = True
        self.next_rest = time.monotonic()+random.uniform(120, 240)

    def start_window_descent(self):
        """初始化转身、扒窗与垂下身体的离座动画。"""
        if self.perch_progress < 1.:
            self.perch_release_pending = True
            return
        back = WindowHang(self.rig.name, outfit=self.rig.outfit)
        if not back.available:
            self.leave_window(jump=True)
            return
        self.descent = WindowDescent(self, back)
        self.mode, self.grip, self.side = "unperch", CHEST, 0
        self.hands = self.angle = 0.
        self.unsetCursor()

    def advance_window_descent(self, dt, now):
        """推进扒住窗沿的动画，完成后进入松手下落。"""
        if now >= self.perch_poll:
            self.perch_poll = now+.10
            self.refresh_perch()
        if self.mode != "unperch" or self.perch_suspended:
            return
        self.descent.advance(self, dt)
        if self.descent.time >= self.descent.jump_time:
            self.leave_window(jump=True)

    def start_rise(self):
        """进入从板凳起身的过渡状态。"""
        if self.rest_progress == 1.:
            self.sit_start_x = self.rest_x
        self.mode = "rise"
        self._rise_started = time.monotonic()
        self.rest_until = None
        self.rest_press = None
        self.rig.walk(True)
        self.skip_hover = True
        self.unsetCursor()

    def finish_rise(self):
        """先完成本人的状态切换，再把长椅交给同座角色。"""
        self.mode = "walk"
        self.rest_progress = 0.
        now = time.monotonic()
        self.join_after = now+30
        self.next_rest = now+random.uniform(120, 240)
        self.leave_bench()

    def check_bench_progress(self):
        """长椅由独立窗口合成，没有 GPU 换帧信号，检查实际绘制和起身进度。"""
        if self.mode not in ("rest", "rise") or not self.bench:
            self._bench_watch.stop()
            return
        now = time.monotonic()
        if not self.timer.isActive() or not self.isVisible() or self.isMinimized() or self.fullscreen_hidden:
            self._bench_progress = now, self.rendered_frame_count
            return
        last, count = self._bench_progress
        if count != self.rendered_frame_count:
            last = now
            self._bench_progress = now, self.rendered_frame_count
        if now-last < 2. and (self.mode != "rise" or now-self._rise_started < 2.):
            return
        log_render_error(self, "bench", "长椅连续 2 秒未绘制新帧或未能完成起身，恢复行走")
        self.finish_rise()
        if self.background_layer is not None and self.background_layer.seated:
            self.background_layer.deleteLater()
            self.background_layer = None
        self.unsetCursor()
        self.skip_hover = True
        self.rig.walk(True)
        self.align_to_surface(self.display.availableGeometry(), self.ground_offset())
        self.timer.start()
        if self.exit_direction is not None:
            self.start_exit(self.exit_direction)
        else:
            self.timer.render(self.rig.draw, self.redraw, immediate=True)

    def walk_to_rest(self, now, area, stride):
        """推进角色走向可坐板凳的过程，到位后尝试坐下。"""
        if uses_seat(self.rig):
            return False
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
            if self.orbit_enabled:
                # The timer may expire on a wall. Pick one point along the bottom
                # and walk there instead of sitting as soon as the corner ends.
                travelled = edge_distance(area, self.root, -self.travel_direction)
                if travelled > .75*area.width():
                    return False
                if self._orbit_rest_fraction is None:
                    self._orbit_rest_fraction = random.uniform(.30, .70)
                if travelled+stride < self._orbit_rest_fraction*area.width():
                    return False
            self._orbit_rest_fraction = None
            self.start_rest(automatic=True)
            return self.mode == "rest"
        return False

    def choose_rest_bench(self, area, automatic):
        """为当前角色选择附近可共享或新建的板凳。"""
        try:
            image = bench_image()
        except (OSError, RuntimeError) as error:
            self.next_rest = time.monotonic()+random.uniform(120, 240)
            log_render_error(self, "bench", error)
            qWarning(f"已跳过本次休息：{error}")
            if not automatic:
                QToolTip.showText(QCursor.pos(), "板凳素材不可用，请检查安装目录中的 assets/rest_bench.png。", self)
            return None
        bench = Bench(self, area, image)
        preferred = bench.rect.left()
        if not bench.fit(self, area):
            if automatic:
                self.next_rest = time.monotonic()+5.
            elif self.desktop:
                vacancy = self.desktop.nearest_seat(self, area)
                if vacancy:
                    return vacancy[0]
            return None
        shift = abs(bench.rect.left()-preferred)
        if automatic and shift > .25*bench.rect.width():
            # Walk clear of the occupied seat instead of sliding across it to sit.
            self.next_rest = time.monotonic()+1.
            return None
        if shift > .01:
            self.facing = 1 if self.root.x() >= bench.rect.center().x() else -1
        return bench

    def start_rest(self, bench=None, automatic=False):
        """在指定或自动选择的板凳入座，并初始化坐姿及休息计时。"""
        if uses_seat(self.rig) or self.surface != DOWN or self.mode not in ("walk", "hover"):
            return
        area = self.display.availableGeometry()
        if bench is None:
            bench = self.choose_rest_bench(area, automatic)
            if bench is None:
                return
        elif not bench.occupants:
            return
        if bench.occupants:
            side = bench.vacancy()
            if side is None:
                return
            self.facing = side
            # Keep the two input windows adjacent underneath the shared visual.
            raise_overlay(next(iter(bench.occupants.values())))
            raise_overlay(self)
        self.bench = bench
        self._orbit_rest_fraction = None
        bench.occupants[self.facing] = self
        self.rest_until = time.monotonic()+random.uniform(60, 300) if automatic or self.owner else None
        self.interactionStarted.emit()
        self.mode = "rest"
        self.rest_progress = 0.
        self.rest_press = None
        self.angle = self.spin = self.hover_time = 0.
        self.sit_start_x = self.root.x()
        self.rest_x = bench.seat_x(self.facing)
        self._bench_progress = time.monotonic(), self.rendered_frame_count
        self._bench_watch.start()
        self.rig.sit()
        self.setCursor(Qt.PointingHandCursor)
        self.advance_rest(0., area)
        self.redraw()

    def rest_area(self):
        """返回板凳所在的当前可用屏幕区域。"""
        # A seated rig origin may sit below the display; the bench stays on its floor.
        return self.display.availableGeometry()

    def refit_solo_bench(self):
        """在体型改变时重新安置由当前角色独坐的板凳。"""
        if len(self.bench.occupants) == 1:
            area = self.rest_area()
            replacement = Bench(self, area, self.bench.image)
            if replacement.fit(self, area):
                self.bench.rect = replacement.rect
                self.bench.area = replacement.area

    def place_on_bench(self, area):
        """依据板凳顶面与坐姿锚点对齐角色，并检查剩余空间。"""
        if self.bench.area != area and not self.bench.fit(self, area):
            # A smaller work area may no longer have room for this seat.
            self.start_rise()
            self.rest_progress = 0.
            self.sit_start_x = clamp(self.root.x(), area.left()+60, area.right()-60)
        floor = self.rest_floor = area.bottom()-6
        factor = self.size_percent/100
        # The seat contacts the underside of the pelvis; its centre is about
        # a tenth of the way down the transparent sprite.
        self.bench_rect = self.bench.rect
        self.rest_x = self.bench.seat_x(self.facing)
        seat_height = .90*self.bench_rect.height()
        blend = smooth(self.rest_progress)
        hip = self.rig.hip()
        grounded = floor+self.rig.support()[2]
        seated = floor-seat_height-6.*factor-hip.y()
        start_x = self.sit_start_x
        x = start_x + (self.rest_x-start_x-self.facing*hip.x())*blend
        self.root = QPointF(x, grounded+(seated-grounded)*blend)

    def advance_rest(self, dt, area, *, redraw=True):
        """推进坐下和起身的过渡，在恢复站立时释放座位。"""
        delta = dt/.26
        self.rest_progress = clamp(self.rest_progress + (delta if self.mode == "rest" else -delta), 0., 1.)
        self.hands = max(0., self.hands-delta)
        face = self.face_override if self.face_override is not None else (4 if self.rig.name == "阿米娅" else 0)
        self.rig.step(dt, self.side, 0., 0., face=face, hands=smooth(self.hands), redraw=redraw)
        self.place_on_bench(area)
        if self.mode == "rise" and self.rest_progress == 0.:
            self.finish_rise()
            if self.exit_direction is not None:
                if not redraw:
                    self.rig.draw()
                self.start_exit(self.exit_direction)

    def start_flip(self):
        """初始化后空翻的起跳基准、支撑脚和旋转中心。"""
        if uses_seat(self.rig) or self.surface != DOWN or self.mode not in ("walk", "hover"):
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
        """计算后空翻每帧的身体折叠、空中轨迹、旋转与接地缓冲。"""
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
            if self.desktop and self.rig.name == "维什戴尔":
                self.desktop.eggs.flipped(self)

    def reaction(self, dt):
        """依据抓取、坠落和着地状态计算表情与冲击权重。"""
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
            if held and self.startle > .32:
                return impact, 5  # A brief upward glance at pickup.
            return impact, 4      # Relaxed smile with the authored eye animation.
        face = 0
        if self.mode == "fall" or (held and self.startle > 0.):
            face = 2
        elif held or self.mode == "land":
            face = 1
        return impact, face

    def advance_swing(self, dt, held):
        """推进被拽住时的身体旋转和滞后的腿部晃动。"""
        if uses_seat(self.rig):
            self.angle = self.spin = 0.
            return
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
        """按下落与着地恢复阶段返回要叠加的骨骼姿势。"""
        if uses_seat(self.rig) or self.grip == HAND or self.mode not in ("fall", "land"):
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
        """返回角色与访客标签在屏幕边缘完全进出需要的余量。"""
        # Includes long hair, carried weapons and the widest visitor badge.
        return max(100., self.rig.horizontal_reach*self.rig.scale/DENSITY+24.)

    def clear_crossing(self):
        """清除跨屏用的辅助窗体和临时显示目标。"""
        self.portal = None
        if self.edge_view:
            self.edge_view.hide()
            self.edge_view.deleteLater()
            self.edge_view = None
        self.cross_target = None

    def portal_direction(self):
        """优先选择角色面向的方向，并在当前屏幕预留传送门空间。"""
        area = self.display.availableGeometry()
        room = area.right()-self.root.x() if self.facing > 0 else self.root.x()-area.left()
        return self.facing if room > self.portal_span()+20. else -self.facing

    def portal_span(self):
        """返回角色走进或走出传送门时需要的完整步行距离。"""
        return self.edge_span()

    def start_portal_exit(self, direction=None):
        """为离开当前桌面的角色开始传送门动画。"""
        direction = direction or self.portal_direction()
        self.start_portal(direction, self.root.x()+direction*self.portal_span(), False)
        self.return_portal_x = self.portal.x

    def start_portal_entry(self, direction=1, phase=0., screen=None, door=None):
        """在目标屏幕选择门的位置并开始从传送门入场。"""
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
        """初始化传送门状态与位置，并让角色以指定步态进入或离开。"""
        self.control.stop()
        self.cancel_pointer_interaction()
        self.clear_crossing()
        self.clear_window_highlight()
        self.exit_direction = None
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
        rotated = self.surface != DOWN
        self.surface = DOWN
        self.portal = FilePortal(area, door, direction, self.rig.standing_height, entering)
        self.rig.walk(True)
        if phase is not None:
            self.rig.set_walk_phase(phase)
        self.rig.step(0., self.side, 0., 0., walk_broom=True)
        if entering:
            self.root = QPointF(self.portal.x-direction*self.portal_span(), area.bottom()-6+self.ground_offset())
        elif rotated:
            self.align_to_surface(area, self.ground_offset())
        self.portal_floor_delta = self.root.y()-(area.bottom()-6+self.ground_offset())
        self.last_time = time.monotonic()
        self.timer.start()
        self.redraw()
        if entering:
            self.reveal_on_desktop()
        else:
            self.show()

    def advance_portal(self, dt):
        """同步推进脚步、根节点和传送门开合，完成时切换离开或走路状态。"""
        portal = self.portal
        # Use the same stride multiplier for the feet and root translation.
        stride_time = dt*1.45
        self.rig.step(stride_time, self.side, 0., 0., face=self.face_override or 0, walk_broom=True)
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
            self.fall_toward_gravity()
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
        """开始朝指定屏幕边缘走出，准备跨屏或结束来访。"""
        self.control.stop()
        self.cancel_pointer_interaction()
        self.pin = None
        self.clear_window_highlight()
        self.clear_crossing()
        if self.mode in ("rest", "rise"):
            self.exit_direction = direction
            if self.mode == "rest":
                self.start_rise()
            return
        # Only visitors may pause their walk out. The home pet may already
        # have appeared on the remote desktop when its exit starts.
        self.exit_direction = direction if self.owner else None
        self.skip_hover = False
        self.detach_window()
        self.descent = None
        self.mode = "exit"
        self.face_exit(direction)
        self.rig.walk(True)
        self.last_time = time.monotonic()
        self.timer.start()
        self.redraw()

    def face_exit(self, direction):
        self.surface = walking_surface(direction, self.surface)
        self.facing = direction // WALK_DIRECTION[self.surface]

    def layout_edge_badge(self, silhouette):
        """跨屏时以同一份轮廓定位标记，让两块屏幕只画出各自的部分。"""
        width, height = self.badge_size()
        if not width:
            self.badge_rect = QRect()
            return
        bounds = silhouette.boundingRect()
        tip = self.walking_badge_tip()
        if tip is not None:
            # Both screen halves share these root-relative bounds. Do not
            # measure or clamp the visible wing on either screen separately.
            if self.surface == UP:
                bounds.setBottom(math.ceil(tip)-self.origin.toPoint().y()-1)
            else:
                bounds.setTop(math.floor(tip)-self.origin.toPoint().y())
        skill = self.effects.skill_rect(self, QPointF())
        if not skill.isEmpty():
            bounds |= skill.toAlignedRect()
        self.badge_below = self.surface == UP
        top = bounds.bottom()+4 if self.badge_below else bounds.top()-height-3
        self.badge_rect = QRect(round(self.overlay_center_x()-width/2), self.origin.toPoint().y()+top,
                                width, height)

    def draw_edge_frame(self, widget, origin, *, paired=False):
        """将跨屏中的角色投影并裁剪到给定窗体。"""
        if self.rig.mesh_enabled:
            self.rig.mesh_enabled = False
            self.rig.set_render_density(self.devicePixelRatioF())
            self.rig.draw()
        painter = self.begin_frame(widget)
        basis = self.basis() if paired else self.surface_basis().scale(self.facing, 1)
        painter.save()
        painter.translate(origin)
        painter.setTransform(basis, True)
        self.rig.paint(painter)
        if self.rig.carrying:
            _file_hand()[0](painter, self)
        painter.restore()
        if paired:
            self.paint_pair_contact(painter, origin)
        skill = self.effects.skill_rect(self, origin)
        if not skill.isEmpty():
            self.effects.paint_skill(painter, skill)
        self.paint_badge(painter, self.badge_rect.translated(origin.toPoint()-self.origin.toPoint()))
        painter.end()
        if self.native_shape:
            set_visible_shape(widget, visible_region(widget.frame, widget.size()))
        if widget.gpu_display is not None:
            widget.gpu_display.present(widget.frame)
        widget.update()
        self.redraw_background(widget, origin, basis, widget.rect())
        if widget is self and self.cocoa_pointer is not None:
            self.cocoa_pointer.update(self, QCursor.pos())

    def draw_pair_viewports(self, primary, preview):
        """Paint both halves of a moving pair member without changing its solver coordinates."""
        _, area, root = primary
        self.origin = self.place_view(self, area, root, transport=True)
        if self.rig.set_render_density(self.devicePixelRatioF()):
            self.rig.draw()
        self._painted_bounds = self._body_bounds = self.rect()
        self._logical_hit_image = None
        silhouette = self.basis().map(self.silhouette())
        self.layout_edge_badge(silhouette)
        self._body_region = silhouette.translated(self.origin.toPoint()).intersected(self.rect())
        self._input_extras = QRegion(self.name_rect).intersected(self.rect())
        self.draw_edge_frame(self, self.origin, paired=True)
        if preview:
            if self.edge_view is None:
                self.edge_view = EdgeView(self)
            other_screen, other, other_root = preview
            origin = self.place_view(self.edge_view, other, other_root, transport=True)
            self.draw_edge_frame(self.edge_view, origin, paired=True)
            self.edge_view.setVisible(not self.desktop or other_screen not in self.desktop.hidden_screens)
        else:
            self.clear_crossing()

    def place_view(self, widget, area, root, *, transport=False):
        """在指定屏幕中为跨屏窗体定位，并返回根节点的局部坐标。"""
        width, height = self.viewport_size(area)
        # A guest can start leaving well inside the screen. Follow it with
        # the same viewport until the viewport reaches the screen edge.
        if self.surface == DOWN:
            x = round(clamp(root.x()-width/2, area.left(), area.right()+1-width))
            y = area.bottom()+1-height
        else:
            corner = self.rotated_corner(area, root, width, height).toPoint()
            x, y = corner.x(), corner.y()
        geometry = QRect(x, y, width, height)
        if transport:
            geometry = self.transport_viewport(geometry, root, area)
        widget.setGeometry(geometry)
        return root-QPointF(widget.pos())

    def draw_crossing(self):
        """在原屏和目标屏上分别绘制角色当前的可见部分。"""
        area = self.display.availableGeometry()
        self.origin = self.place_view(self, area, self.root)
        silhouette = self.surface_basis().scale(self.facing, 1).map(self.silhouette())
        self.layout_edge_badge(silhouette)
        if self.owner and self.mode == "exit" and self.exit_direction is not None:
            self._body_region = silhouette.translated(self.origin.toPoint()).intersected(self.rect())
            self._body_bounds = self._body_region.boundingRect()
            self._logical_hit_image = None
            self._input_extras = QRegion(self.name_rect).intersected(self.rect())
        else:
            # Preserve the last body silhouette for shelves during a handoff.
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
            self.edge_view.origin = self.place_view(self.edge_view, target, root)
            self.draw_edge_frame(self.edge_view, self.edge_view.origin)
            self.edge_view.setVisible(not self.desktop or self.cross_target not in self.desktop.hidden_screens)

    def project_root(self, area, target):
        """将当前屏幕上的跨屏步行根节点映射到目标显示区域。"""
        direction = self.facing * WALK_DIRECTION[self.surface]
        sign = 1 if direction > 0 else -1
        across = sign*(edge_position(target, -direction)-edge_position(area, direction))
        height = edge_position(target, self.surface)-edge_position(area, self.surface)
        tangent = QPointF(height, 0) if abs(self.surface) == 1 else QPointF(0, height)
        return self.root + along(direction, across) + tangent

    def advance_crossing(self, dt):
        """推进屏幕边缘的进出动画，并在交接结束时更新角色所在屏幕。"""
        area = self.display.availableGeometry()
        self.rig.step(dt, self.side, 0., 0., face=self.face_override or 0, walk_broom=True)
        direction = self.travel_direction
        self.root += along(direction, self.rig.walk_speed*dt)
        self.align_to_surface(area, self.ground_offset())
        entering = self.mode == "enter"
        edge = -direction if entering else direction
        progress = edge_distance(area, self.root, edge) * (1 if entering else -1)
        span = self.edge_span()
        if entering or self.mode == "cross":
            destination = self.cross_target.availableGeometry() if self.cross_target else area
            length = destination.width() if abs(direction) == 1 else destination.height()
            span = min(span, length*.45)
        if progress < span:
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
        if not self.orbit_enabled or self.apply_gravity_after_crossing:
            self.apply_gravity_after_crossing = False
            self.fall_toward_gravity()
        self.redraw()
        self.show()
        self.repaint()
        self.clear_crossing()

    def display_removed(self, removed):
        """在显示屏断开后迁移或重置受影响的角色、座位和跨屏动画。"""
        self.clear_window_highlight()
        if self.display == removed and self.desktop and self.mode in ("pair", "gesture"):
            self.desktop.interrupt_actions(self)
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
                if self.mode in ("cross", "enter", "corner"):
                    self.mode = "walk"
                    if not self.orbit_enabled or self.apply_gravity_after_crossing:
                        self.surface = self.gravity_direction
                    self.apply_gravity_after_crossing = False
                self.display = replacement
                area = replacement.availableGeometry()
                if self.mode == "pinned":
                    self.unpin()
                if self.mode in ("perch", "unperch"):
                    self.refresh_perch()
                    if self.window_seat:
                        return
                self.root = QPointF(area.center())
                if self.mode == "dance":
                    self.dance_home_x = project(self.root, WALK_DIRECTION[self.surface])
                self.align_to_surface(area, 0.)

    def corner_margin(self, area):
        """为转弯留出约半个身高，同时保证短边仍有直行空间。"""
        return min(max(60., self.rig.standing_height*.5), self.edge_span()-1.,
                   min(area.width(), area.height())*.25)

    def place_corner(self, area):
        """让双脚绕屏幕内侧的支点转过直角，保持躯干留在屏幕里。"""
        margin = self.corner_margin(area)
        pivot = QPointF(area.center())
        for edge in (self.surface, -self.travel_direction):
            pivot += along(edge, edge_distance(area, pivot, edge)-margin)
        radius = margin-6.5+self.ground_offset()
        self.root = pivot + self.surface_basis().map(QPointF(0., radius))

    def advance_corner(self, dt):
        self.corner_progress = min(1., self.corner_progress + dt/.38)
        self.rig.step(dt, self.side, 0., 0., face=self.face_override or 0, walk_broom=True)
        area = self.display.availableGeometry()
        self.place_corner(area)
        if self.corner_progress >= 1.:
            self.mode = "walk"
            self.align_to_surface(area, self.ground_offset())
        self.redraw()

    def walk_across_displays(self, area, stride):
        """按步幅推进游走，并协调屏幕边缘的跨屏、串门与转向。"""
        direction = self.facing * WALK_DIRECTION[self.surface]
        self.root += along(direction, stride)
        remaining = edge_distance(area, self.root, direction)
        if remaining > self.edge_span():
            self.wall_attempt = 0
            return
        display = (adjacent_display(self.display, direction, self.root)
                   if self.orbit_enabled or self.surface != DOWN else display_neighbor(self.display, direction))
        if display:
            self.cross_target = display
            self.mode = "cross"
            return
        if self.wall_attempt != direction:
            self.wall_attempt = direction
            self.wallHit.emit(direction)
        if self.mode != "walk":
            return
        length = area.width() if abs(direction) == 1 else area.height()
        margin = self.corner_margin(area) if self.orbit_enabled else min(60., length*.25)
        if remaining > margin:
            return
        if self.desktop and self.desktop.waiting_at_wall(self):
            self.root += along(direction, remaining-margin)
        elif self.orbit_enabled:
            self.surface = direction
            self.mode = "corner"
            self.corner_progress = 0.
            self.place_corner(area)
            self.wall_attempt = 0
        else:
            self.facing *= -1
            self.wall_attempt = 0

    def tick(self):
        """推进角色的一帧状态，处理指针、动画、重力及桌面交互后刷新画面。"""
        now = time.monotonic()
        dt = clamp(self.timer.frame_delta(now - self.last_time), .001, .04)
        self.last_time = now
        # While hidden, skip ordinary animation but finish handoffs, departures
        # and screen crossings so network and file delivery stay responsive.
        if (self.fullscreen_hidden and not self.portal and self.exit_direction is None
                and self.mode not in ("enter", "exit", "cross", "perch", "unperch")):
            return
        if self.desktop and self.desktop.eggs.advance(self, dt):
            return
        if self.desktop and self.desktop.stool_race and not self.rig.stool:
            stool_race.join(self)
        if self.rig.stool and not self.control.active:
            self.rig.stool.turn(self.facing, dt, self.mode == "walk")
        if self.control.active and self.control.advance(dt):
            return
        if self.mode == "pair":
            self.desktop.advance_pair_contact(self, dt)
            return
        if self.mode == "gesture":
            self.desktop.advance_gesture(self, dt)
            return
        gesture = self.desktop.gesture_action if self.desktop else None
        if gesture is not None and gesture.target is self and self.visible_departure():
            self.mode = "hover"
            self.rig.walk(False)
            self.rig.step(dt, self.side, 0., 0., face=self.face_override or 0, walk_broom=True)
            self.redraw()
            return
        if self.portal:
            self.advance_portal(dt)
            return
        if (self.band_realign and self.mode not in ("held", "pinned", "flip")
                and not (self.desktop and self.desktop.policy_controls(self))):
            self.band_realign = False
            self.fall_toward_gravity()
        if self.mode == "corner":
            self.advance_corner(dt)
            return
        if self.music and self.music.stop_event.is_set() and not self.music.thread.is_alive():
            self.music = None
        if self.music and self.music.error:
            error = self.music.error
            self.music = None
            QMessageBox.warning(self, "随音乐起舞", error)
        if self.pointer_locked():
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
        # 正在长凳休息时音乐响起，先起身再进入舞步；同一段音乐里主动坐下则保持坐姿。
        listening = bool(self.music and not self.music.stop_event.is_set()
                         and now-self.music.state.audible < .85)
        if listening and not self.music_heard:
            self.music_heard = True
            if self.mode == "rest":
                self.start_rise()
        elif not listening:
            self.music_heard = False
        if self.mode in ("rest", "rise"):
            self.advance_rest(dt, self.rest_area(), redraw=False)
            self.timer.render(self.rig.draw, self.redraw)
            return
        cursor = QPointF(QCursor.pos())
        if self.hands_free_drag and self.mouseGrabber() is not self:
            self.cancel_pointer_interaction()
            self.clear_window_highlight()
            self.begin_fall()
        if self.mode == "held":
            self.display = QApplication.screenAt(cursor.toPoint()) or self.display
        area = self.display.availableGeometry()
        if self.mode == "pinned":
            if area.contains(self.pin.anchor.toPoint()):
                self.pin.advance(self, cursor, dt, now)
                self.redraw()
                return
            self.unpin()
        if self.mode == "flip":
            self.advance_flip(dt, area)
            self.redraw()
            return
        on_floor = self.surface == DOWN
        if on_floor and self.mode == "walk" and self.desktop and self.desktop.files.recover_packet(self, dt, area):
            return
        # 指针在音乐开始时就停在角色身上时保持起舞；从外面移进来才停下，方便互动。
        over_body = not self.mouse_passthrough and self.input_contains(self.mapFromGlobal(cursor.toPoint()))
        if self.mode == "dance" and over_body and not self.dance_over:
            self.mode = "walk"
        self.dance_over = over_body
        tickle = self.tickle_phase(now) if self.mode in ("walk", "hover") else None
        tickling = tickle is not None
        self.update_hover(cursor, dt, tickling=tickling)
        if self.exit_direction is not None and self.mode in ("walk", "exit"):
            self.mode = "exit"
            self.face_exit(self.exit_direction)
            self.advance_crossing(dt)
            return
        if self.social_walk and self.social_walk.advance(self, dt):
            return
        policy_active = self.desktop and self.desktop.policy_controls(self)
        sprinting = self.sprint and self.sprint.active(now) and not uses_seat(self.rig) and not self.rig.carrying
        free = not (policy_active or self.rig.stool or sprinting)
        if free and on_floor and self.desktop and self.desktop.duet_tick(self, dt, now, area):
            return
        if self.waiting_for_duet:
            self.waiting_for_duet = False
            if self.mode == "walk":
                self.rig.walk(True)
        floor = surface_floor(area, self.surface)
        if free:
            # A band cue needs no system capture. Preserve an explicitly
            # selected music source as well as social interactions and duets.
            concert = getattr(self.desktop, "rehearsal", None)
            cheer = concert.cheer_for(self.rig.name, now) if concert and not self.music and on_floor else None
            if cheer and concert.audience.advance(self, dt, now, floor, cheer):
                return
            if self.dance_tick(dt, now, floor):
                return
        walk_dt = mostima.walk_delta(self, dt) if self.desktop and free and on_floor and self.mode == "walk" else dt
        basis = self.surface_basis()
        local_basis = basis.inverted()[0]
        held = self.mode == "held"
        self.weight += ((1. if held else 0.) - self.weight) * (1 - math.exp(-10 * dt))
        if held:
            speed = local_basis.map(cursor - self.last_cursor) / dt
            previous = self.grip_speed
            self.grip_speed += (clamp(speed.x(), -1600, 1600)-previous)*(1-math.exp(-15*dt))
            self.velocity += (basis.map(QPointF(self.grip_speed, clamp(speed.y(), -1200, 1200)))
                              - self.velocity) * (1-math.exp(-14*dt))
            self.spin += (self.grip_speed-previous)/125.
            self.last_cursor = cursor
        old_angle = self.angle
        recovering = self.mode in ("fall", "land") and self.grip == LEG
        old_center = self.basis().map(self.rig.flip_center()) if recovering else QPointF()
        self.advance_swing(dt, held)
        impact, face = self.reaction(dt)
        holding_local_file = self.local_guest and self.rig.carrying
        if holding_local_file and self.mode == "walk":
            self.rig.walk(False)
        greeting = (self.mode == "hover" and not tickling and not self.menu_open
                    and not self.rig.carrying and self.hover_time < .66)
        speed = dt / (.24 if greeting else .30)
        self.hands = clamp(self.hands + (speed if greeting else -speed), 0., 1.)
        reach = self.hands*self.hands*(3. - 2.*self.hands)
        pose = self.release_pose(dt)
        batch_draw = self.mode in ("walk", "hover")
        blink = blink_phase(self.land_time) if self.mode == "land" and self.face_override is None else None
        sitting = uses_seat(self.rig)
        self.rig.step(walk_dt, self.side, 0. if sitting else self.weight, self.angle*self.facing,
                      0. if sitting else self.air, self.leg_lag, 0. if sitting else impact, face, flip=pose,
                      hands=reach*(1.-self.weight), grip=self.grip,
                      walk_broom=self.mode in ("walk", "hover"), blink=blink,
                      redraw=not (batch_draw or tickling))
        if tickling:
            self.apply_tickle(tickle)
            if not batch_draw:
                self.rig.draw()
        if recovering:
            # In flight the center of mass carries its momentum. On contact
            # it travels along the floor as the body rolls onto its feet.
            self.root += old_center - self.basis().map(self.rig.flip_center())
            if self.mode == "land":
                radius = abs(local_basis.map(old_center).y())*.6
                self.root += basis.map(QPointF((self.angle-old_angle)*radius, 0.))
        if held:
            self.grip_offset *= math.exp(-12 * dt)
            self.place_held(cursor + self.grip_offset, floor)
            self.drop_lifted_files(cursor)
            self.update_pin_hold(cursor, area, now)
            if self.mode == "held" and self.pin_hold.progress is None:
                self.update_window_highlight()
            else:
                self.clear_window_highlight()
        elif self.mode in ("fall", "land"):
            ground_y = floor + self.ground_offset()
            local_area = local_basis.mapRect(QRectF(area))
            margin = min(60., (local_area.width()-1)*.5)
            if self.mode == "fall":
                self.velocity += along(self.surface, 1450*dt)
                self.root += self.velocity*dt
            root = local_basis.map(self.root)
            root.setX(clamp(root.x(), local_area.left()+margin, local_area.right()-1-margin))
            if self.mode == "fall" and root.y() >= ground_y:
                self.land_strength = clamp(local_basis.map(self.velocity).y() / 750., .25, 1.)
                self.touch_angle = self.angle
                self.land_time = 0.
                self.mode = "land"
            if self.mode == "land":
                root.setY(ground_y)
            self.root = basis.map(root)
        elif self.mode == "hover":
            self.align_to_surface(area, self.ground_offset())
        else:
            self.align_to_surface(area, self.ground_offset())
            stride = self.rig.walk_speed * walk_dt
            if self.exit_direction is not None:
                # Landing can switch back to walking in reaction() mid-frame.
                self.mode = "exit"
                self.face_exit(self.exit_direction)
            elif not holding_local_file and not self.file_drag_over and self.file_press is None:
                if free and on_floor and not self.menu_open and self.walk_to_rest(now, area, stride):
                    return
                if self.rig.stool:
                    self.walk_across_displays(area, self.rig.stool.stride(self, dt))
                elif sprinting:
                    self.sprint.walk(self, area, stride)
                else:
                    self.walk_across_displays(area, stride)
        if self.descent and not self.descent.airborne(self, dt):
            self.descent = None
        if batch_draw:
            self.render_motion()
        else:
            self.redraw()


def run_desktop(app, role=None):
    """创建本机桌宠和桌面管理器，并运行 Qt 应用事件循环。"""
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
        if app.platformName() == "windows":
            from deskpet.desktop.windows_performance import GPU_SETTING, raise_process_priority

            raise_process_priority()
            settings = QSettings("ArknightsDesktopPet", "ArknightsDesktopPet")
            enable_gpu_display(app, settings.value(GPU_SETTING, "", type=str))
        pet = Amiya(role)
        desktop = RoamingDesktop(pet)
        from deskpet.desktop.rehearsal import Rehearsal
        desktop.rehearsal = Rehearsal(desktop)
        app.aboutToQuit.connect(desktop.rehearsal.close)
        app.aboutToQuit.connect(desktop.close)
        pet.show()
        from deskpet.desktop.resource_import import imports
        imports().start_watching()
        desktop.updates.start()
        return app.exec()


if __name__ == "__main__":
    wayland_message = ("原生 Wayland 由合成器决定窗口位置，桌宠会停在固定位置，无法行走、跨屏或坐上窗口。"
                       "默认启动会自动使用 XWayland；如果手动设置了 QT_QPA_PLATFORM=wayland，"
                       "请改为 xcb 或取消该变量。")
    if sys.platform.startswith("linux"):
        from deskpet.desktop.autostart import APP_ID, install_menu_launcher

        if sys.argv[1:] == ["--install-launcher"]:
            try:
                launcher = install_menu_launcher(APP_ICON)
            except OSError as error:
                sys.exit(f"无法创建应用菜单入口：{error}")
            print(launcher)
            sys.exit(0)
        configure_linux_display(os.environ, "--check-assets" in sys.argv)
        # Some minimal installations do not even ship Qt's Wayland plugin.
        if os.environ.get("QT_QPA_PLATFORM") == "wayland" and "--check-assets" not in sys.argv:
            print(wayland_message, file=sys.stderr, flush=True)
    app = QApplication(sys.argv)
    if sys.platform == "win32" and sys.argv[1:] == ["--studio"]:
        from deskpet.mocap.studio import Studio
        studio = Studio()
        studio.show()
        sys.exit(app.exec())
    if sys.platform.startswith("linux"):
        app.setDesktopFileName(APP_ID)
    if sys.argv[1:] == ["--check-linux-desktop"]:
        from deskpet.desktop.linux_desktop_check import check_desktop
        sys.exit(check_desktop(app, Amiya))
    if (sys.platform.startswith("linux") and "--check-assets" not in sys.argv
            and app.platformName().startswith("wayland")):
        QMessageBox.information(None, "明日方舟桌宠 · 需要 X11 或 XWayland", wayland_message)
        sys.exit(1)
    if sys.argv[1:] == ["--check-assets"]:
        import ssl
        from deskpet.desktop.social import load_roster_cards
        from deskpet.network.direct import Signaling
        from deskpet.rooms.raster import check_backend

        check_backend()
        stool_race.stool_image()
        # Check bundled TLS data without opening sockets or touching the user's LAN identity.
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        Signaling()
        if not set(BUILTIN_ROLES).issubset(load_roster_cards()):
            raise RuntimeError("缺少预装干员的 PRTS 角色卡")
        bench_image()
        if QPixmap(str(APP_ICON)).isNull():
            raise RuntimeError("无法读取桌宠应用图标")
        for role in ROSTER:
            preview = portrait_preview(role).toImage().convertToFormat(QImage.Format_RGBA8888)
            if preview.isNull() or not any(preview.constBits()[3::4]):
                raise RuntimeError(f"缺少可绘制的离线角色头像：{role}")
        if sys.platform == "win32":
            from deskpet.desktop.mesh_display import shader
            shader("vert")
            shader("frag")
        for role in BUILTIN_ROLES:
            if role_asset_root(role) != ROOT / "assets":
                raise RuntimeError(f"缺少预装角色资源 {role}")
        roles = ([r for r in ROSTER if role_asset_root(r) == ROOT / "assets"]
                 if getattr(sys, "frozen", False) else installed_roles())
        for role, outfit in ((r, key) for r in roles for key, _ in outfit_choices(r, studio=True)
                             if valid_outfit(r, key) or outfit_available(r, key)):
            model = Rig(role, outfit=outfit)
            try:
                if not valid_outfit(role, outfit):
                    # Studio-only outfits provide a front skeleton for both live views.
                    from deskpet.mocap.frame import demo_frame
                    from deskpet.mocap.pose import MotionStage
                    stage = MotionStage(model)
                    for step in range(10):
                        stage.advance(.05, demo_frame(3.6 + step*.05))
                    if (uses_seat(model) or not any(model.frame.constBits()[3::4])
                            or any(model.palm(side).y() >= model.shoulder(side).y() for side in model.profile.hand_sides)):
                        raise RuntimeError(f"{role} {outfit} 站姿动捕渲染失败")
                    continue
                if model.profile.chair_only:
                    # This rig travels on its own chair, never on the standing or rear tracks.
                    for moving in (True, False):
                        model.walk(moving)
                        model.step(.36, 0, 0., 0., hands=.8)
                        if not any(model.frame.constBits()[3::4]) or not math.isfinite(model.support()[2]):
                            raise RuntimeError(f"{role} 电竞椅渲染失败")
                    continue
                hanging = WindowHang(role, outfit=outfit)
                if not hanging.available:
                    raise RuntimeError(f"{role} 扒窗素材缺失")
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
                if not has_fixed_seat(model):
                    model.set_wheelchair(True)
                    model.walk(True)
                    model.step(.05, 0, 0., 0.)
                    if not model.paint_rect().adjusted(-1, -1, 1, 1).contains(model.wheelchair_layout.rect):
                        raise RuntimeError(f"{role} {outfit} 轮椅渲染不完整")
            finally:
                model.close()
        sys.exit(0)
    sys.exit(run_desktop(app))
