"""Spine 3.8 adapter for the default Amiya model."""
import ctypes as ct
from functools import lru_cache
import math
import os
import subprocess
import sys

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QBitmap, QImage, QPainter, QRegion, QTransform
from shiboken6 import VoidPtr

from deskpet import ROOT
from deskpet.animation.blink import BLINK_DURATION, BLINK_WINDOWS, CLOSED_PHASE, blink_phase, eyelid_closure
from deskpet.animation.outfit_bindings import OUTFIT_BLINK, OUTFIT_DRAPES, OUTFIT_GREETING, OUTFIT_PROFILES
from deskpet.animation.role_assets import role_asset_root
from deskpet.animation.roster import DRAPES, ROSTER
from deskpet.animation.stool import compose_stool, stool_layout
from deskpet.animation.wheelchair import (
    compose_wheelchair, has_fixed_seat, seat_projection, uses_seat, wheelchair_layout,
)

DENSITY = 2
# "high" keeps the 2x supersampled source used for subpixel movement;
# "performance" renders at the window's device pixel ratio to cut raster work.
RENDER_QUALITY = "high"


def set_render_quality(quality):
    """切换软件光栅化的采样密度，返回是否发生了变化。"""
    global RENDER_QUALITY
    if quality not in ("high", "performance"):
        raise ValueError(f"不支持的渲染质量：{quality}")
    changed = RENDER_QUALITY != quality
    RENDER_QUALITY = quality
    return changed


def render_quality():
    """返回当前渲染质量；通过函数读取，切换后其他模块能立即看到。"""
    return RENDER_QUALITY


DESKTOP_BASE_SCALE = .5
FRAME_RADIUS = 416
FRAME_HEADROOM = 576
# Procedural dance distances are calibrated on an approximately 452-unit rig.
DANCE_REFERENCE_HEIGHT = 425 / 0.94
HAND, CHEST, LEG = range(3)
DANCE_AUTO_FACE = 7

# One bit per authored slot group, shared with native/amiya.c.
UPPER_ARM = (1, 1 << 3)
FOREARM = (1 << 1, 1 << 4)
PALM = (1 << 2, 1 << 5)
THIGH = (1 << 6, 1 << 9)
SHIN = (1 << 7, 1 << 10)
FOOT = (1 << 8, 1 << 11)
HEAD, BODY = 1 << 12, 1 << 13
TENZIN_FEET = 1 << 14
TENZIN = TENZIN_FEET | (1 << 15)
ALL_PARTS = (1 << 16) - 1


class MeshFrame:
    """Reusable GPU vertex/index data and a shared premultiplied atlas."""

    vertex_stride = 16 * ct.sizeof(ct.c_float)
    index_stride = ct.sizeof(ct.c_uint32)

    def __init__(self, texture, width, height):
        self._atlas_pixels = texture
        self.atlas = QImage(self._atlas_pixels, width, height, QImage.Format_RGBA8888_Premultiplied)
        self.vertex_capacity = 4096
        self.index_capacity = 12288
        self.vertices = ct.create_string_buffer(self.vertex_capacity * self.vertex_stride)
        self.indices = ct.create_string_buffer(self.index_capacity * self.index_stride)
        self.counts = (ct.c_int * 2)()

    def grow(self):
        vertices, indices = self.counts
        if vertices > self.vertex_capacity:
            self.vertex_capacity = max(vertices, self.vertex_capacity * 2)
            self.vertices = ct.create_string_buffer(self.vertex_capacity * self.vertex_stride)
        if indices > self.index_capacity:
            self.index_capacity = max(indices, self.index_capacity * 2)
            self.indices = ct.create_string_buffer(self.index_capacity * self.index_stride)

    def draw(self, function, args):
        function(*args, self.vertices, self.vertex_capacity, self.indices, self.index_capacity, self.counts)
        return self.counts[0] <= self.vertex_capacity and self.counts[1] <= self.index_capacity


def library_path():
    """返回原生骨骼库的位置，源码运行时在库缺失或过期后重新编译。"""
    windows = sys.platform == "win32"
    name = "amiya.dll" if windows else "libamiya.dylib" if sys.platform == "darwin" else "libamiya.so"
    if getattr(sys, "frozen", False):
        return ROOT / name
    source = ROOT / "vendor/spine-c"
    inputs = [ROOT / "native/amiya.c", *sorted((source / "src/spine").glob("*.c"))]
    libraries = ["-lm"]
    if sys.platform == "darwin":
        inputs.extend([ROOT / "native/media.m", ROOT / "native/audio_mac.m"])
    elif windows:
        inputs.append(ROOT / "native/audio_windows.c")
        libraries += ["-lole32", "-luuid"]
    elif sys.platform.startswith("linux"):
        inputs.append(ROOT / "native/audio_linux.c")
        libraries.append("-lpulse")
    lib = ROOT / "build" / name
    lib.parent.mkdir(exist_ok=True)
    headers = [ROOT / "native/dance_tracks.h", ROOT / "native/audio_levels.h", ROOT / "native/room.h",
               *list((source / "include/spine").glob("*.h"))]
    if not lib.exists() or lib.stat().st_mtime < max(p.stat().st_mtime for p in inputs + headers):
        temporary = lib.with_name(f"{lib.name}.{os.getpid()}")
        flags = ["-static-libgcc", "-Wl,--export-all-symbols"] if windows else ["-fPIC"]
        if sys.platform == "darwin":
            flags += ["-framework", "AppKit", "-framework", "QuartzCore", "-framework", "ApplicationServices", "-framework", "CoreAudio", "-mmacosx-version-min=14.4"]
        subprocess.run([os.getenv("CC", "gcc" if windows else "cc"), "-O2", "-std=c99", "-shared", *flags,
                        "-I" + str(source / "include"), *inputs, *libraries, "-o", temporary], check=True)
        temporary.replace(lib)
    return lib


@lru_cache(maxsize=1)
def load_library():
    """在进程内共用一份原生库，避免首次使用窗沿等功能时重新编译。"""
    api = ct.CDLL(str(library_path()))
    ptr, f, i = ct.c_void_p, ct.c_float, ct.c_int
    for name, result, args in [
        ("model_open", ptr, [ct.c_char_p, i, ct.c_char_p, i, ct.POINTER(ct.c_char_p), ct.POINTER(f), i, i]),
        ("model_open_token", ptr, [ct.c_char_p, i, ct.c_char_p, i]),
        ("model_sample_token", f, [ptr, ct.c_char_p, f, i]),
        ("model_prepare_atlas", None, [ptr, i]),
        ("model_alpha_mask", None, [ptr, i, ptr, i, i, i, i, i]),
        ("model_alpha_top", i, [ptr, i, i, i]),
        ("model_alpha_coverage", None, [ptr, i, ptr, i, i, i]),
        ("model_pose_bounds", None, [ptr, ct.POINTER(f)]),
        ("model_costume_pose", None, [ptr, ct.POINTER(f)]),
        ("model_head_bounds", None, [ptr, ct.POINTER(f)]),
        ("model_mouth", i, [ptr, ct.POINTER(f)]),
        ("model_action_face", None, [ptr, i]),
        ("model_live_face", None, [ptr, f, f, f]),
        ("model_bind_blink", i, [ptr, f, f, f]),
        ("model_blink", None, [ptr, f, i]),
        ("model_set_broom", None, [ptr, f, f]),
        ("model_set_mount_visible", i, [ptr, i, f]),
        ("model_set_tenzin_visible", None, [ptr, i]),
        ("model_separate_broom", None, [ptr]),
        ("model_broom_bounds", i, [ptr, ct.POINTER(f)]),
        ("model_broom_grip", i, [ptr, ct.POINTER(i), ct.POINTER(f)]),
        ("model_halo", i, [ptr, i, ct.POINTER(f)]),
        ("model_layout", None, [ptr, ct.POINTER(f)]),
        ("model_close", None, [ptr]),
        ("model_bind_drape", i, [ptr, ct.c_char_p, ct.c_char_p]),
        ("model_greeting_style", None, [ptr, i]),
        ("model_dance", f, [ptr, f, f, f, f, f, f, ct.POINTER(f), f, f]),
        ("model_dance_footwork", f, [ptr, f, f, f, f, f, f, ct.POINTER(f), f, f, f, f]),
        ("model_dance_soft", f, [ptr, f, f, f, f, f, f, ct.POINTER(f), f, f, f, f, f, f]),
        ("model_dance_stage", f, [ptr, f, f, f, f, f, f, ct.POINTER(f), f, f, f, f, f, f, ct.POINTER(f)]),
        ("model_dance_travel", f, [ptr, f]),
        ("model_dance_style", None, [ptr, ct.POINTER(f), f]),
        ("model_walk_phase", f, [ptr]),
        ("model_set_walk_phase", None, [ptr, f]),
        ("model_walk_speed", f, [ptr]),
        ("model_motion", None, [ptr, i]),
        ("model_perch", None, [ptr, f]),
        ("model_step", None, [ptr, f, i, f, f, f, f, f, i, ct.POINTER(f), f, i, i, i]),
        ("model_clipboard_region", i, [ptr, ct.POINTER(i)]),
        ("model_seated_height", f, [ptr]),
        ("model_seat_bounds", None, [ptr, ct.POINTER(f)]),
        ("model_seat_swing", None, [ptr, f]),
        ("model_sleep", i, [ptr, f]),
        ("model_hip", None, [ptr, ct.POINTER(f)]),
        ("model_sole_point", None, [ptr, i, ct.POINTER(f)]),
        ("model_aim_sole", None, [ptr, i, f, f, f, f]),
        ("model_sole_support_drop", f, [ptr, i, f, f, f, f, f]),
        ("model_leg_pivot", None, [ptr, i, ct.POINTER(f)]),
        ("model_flip_center", None, [ptr, ct.POINTER(f)]),
        ("model_support", None, [ptr, f, ct.POINTER(f)]),
        ("model_grip", None, [ptr, i, i, ct.POINTER(f)]),
        ("model_shoulder", None, [ptr, i, ct.POINTER(f)]),
        ("model_elbow", None, [ptr, i, ct.POINTER(f)]),
        ("model_arm_span", f, [ptr, i]),
        ("model_aim_hand", None, [ptr, i, f, f, f]),
        ("model_aim_hand_low", None, [ptr, i, f, f, f]),
        ("model_crouch", None, [ptr, f]),
        ("model_rotate_joint", None, [ptr, i, f]),
        ("model_rotate_leg", None, [ptr, i, f, f, f, f]),
        ("model_arm_bounds", i, [ptr, i, ct.POINTER(f)]),
        ("model_parts_bounds", i, [ptr, i, ct.POINTER(f)]),
        ("model_carry", None, [ptr, i, f]),
        ("model_draw", None, [ptr, ptr, i, ptr, i, i, f, f, f]),
        ("model_draw_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f]),
        ("model_draw_mesh_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f, ptr, i, ptr, i, ct.POINTER(i)]),
        ("model_draw_arm_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f, i]),
        ("model_draw_parts_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f, i]),
        ("model_draw_broom_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f]),
    ]:
        fn = getattr(api, name)
        fn.restype, fn.argtypes = result, args
    if sys.platform == "darwin":
        api.pet_reveal_here.argtypes = [ptr]
        api.pet_reveal_here.restype = None
        api.pet_set_mouse_ignored.argtypes = [ptr, i]
        api.pet_set_mouse_ignored.restype = None
        api.pet_halo_edr.argtypes = [ptr, *([ct.c_double]*4)]
        api.pet_halo_edr.restype = i
        api.send_media_key.restype = i
        api.send_media_key.argtypes = [i]
    return api


def native_alpha_region(image, logical_size, bounds, *, hit_test=False):
    """从一倍或两倍 ARGB32 帧提取可见或点击区域，其他格式和倍率交给 Qt。"""
    if image.format() != QImage.Format_ARGB32_Premultiplied or logical_size.isEmpty():
        return None
    scale = 1 if image.size() == logical_size else 2
    if image.size() != logical_size * scale:
        return None
    rect = QRect(0, 0, logical_size.width(), logical_size.height())
    if bounds is not None:
        rect = rect.intersected(bounds)
    if rect.isEmpty():
        return QRegion()
    mask = QImage(rect.size(), QImage.Format_MonoLSB)
    mask.setColorTable([0xffffffff, 0xff000000])
    stride = image.bytesPerLine()
    # constBits avoids detaching a shared source image just to read its alpha.
    start = int(VoidPtr(image.constBits())) + scale*(rect.y()*stride + rect.x()*4)
    load_library().model_alpha_mask(start, stride, int(VoidPtr(mask.bits())), mask.bytesPerLine(),
                                    rect.width(), rect.height(), scale, hit_test)
    return QRegion(QBitmap.fromImage(mask)).translated(rect.topLeft())


def native_alpha_top(image, bounds):
    """Find the first visible logical row in a premultiplied frame."""
    ratio = image.devicePixelRatio()
    scaled = QRectF(bounds.x()*ratio, bounds.y()*ratio, bounds.width()*ratio, bounds.height()*ratio)
    rect = image.rect().intersected(scaled.toAlignedRect())
    if rect.isEmpty():
        return 0
    stride = image.bytesPerLine()
    start = int(VoidPtr(image.constBits())) + rect.y()*stride + 4*rect.x()
    offset = load_library().model_alpha_top(start, stride, rect.width(), rect.height())
    return math.floor((rect.top() + offset)/ratio) if offset >= 0 else 0


def native_alpha_coverage(image):
    """直接从预乘像素提取灰度覆盖率，方便 Qt 按原比例平滑缩放。"""
    if (image.format() != QImage.Format_RGBA8888_Premultiplied
            and (sys.byteorder != "little" or image.format() != QImage.Format_ARGB32_Premultiplied)):
        return None
    coverage = QImage(image.size(), QImage.Format_Grayscale8)
    load_library().model_alpha_coverage(int(VoidPtr(image.constBits())), image.bytesPerLine(),
                                         int(VoidPtr(coverage.bits())), coverage.bytesPerLine(),
                                         image.width(), image.height())
    return coverage


class Rig:
    """封装角色的原生 Spine 模型、局部姿势操作和像素帧缓冲。"""

    def __init__(self, name="阿米娅", factor=1., *, separate_broom=False, outfit=""):
        """按 ROSTER 中的名称 name 加载骨架和贴图。

        factor 为相对桌面大档的倍率，大档显示为 Spine 原始尺寸的 50%。
        """
        self.name = name
        self.outfit = outfit
        root = role_asset_root(name, outfit)
        if root is None:
            raise RuntimeError(f"{name}的服装资源不可用，请在切换干员中安装角色包。")
        self.profile = profile = OUTFIT_PROFILES[outfit] if outfit else ROSTER[name]
        self.has_walk_broom = profile.walk_broom
        self.walk_broom_mix = 0.
        asset = root / (profile.motion_asset or profile.asset)
        self.api = load_library()
        texture = QImage(str(asset.with_suffix(".png"))).convertToFormat(QImage.Format_RGBA8888)
        if texture.isNull():
            raise RuntimeError(f"无法读取{name}的贴图")
        self.width, self.height = texture.width(), texture.height()
        self.api.model_prepare_atlas(ct.addressof(ct.c_ubyte.from_buffer(texture.bits())), self.width*self.height)
        self.texture = bytes(texture.constBits())
        bindings = None
        if profile.left:
            names = (profile.walk, profile.idle, *profile.left, *profile.right, profile.head,
                     profile.waist, *profile.elbows, *profile.ankles)
            bindings = (ct.c_char_p * len(names))(*(n.encode() for n in names))
        g = profile.gait
        gait = (ct.c_float * 13)(g.cycles, g.left_midstance, g.stride, g.floor,
                                 *g.left, *g.right, g.playback_rate)
        atlas = asset.with_suffix(".atlas").read_bytes()
        skeleton = asset.with_suffix(".skel").read_bytes()
        self.handle = self.api.model_open(atlas, len(atlas), skeleton, len(skeleton),
                                          bindings, gait, g.keep_authored_pose, profile.foreground_dance_arm)
        if not self.handle:
            raise RuntimeError(f"无法加载{name}的模型或骨骼绑定")
        self.has_mount = bool(self.api.model_set_mount_visible(self.handle, True, 0.))
        self.mount_enabled = self.mount_visible = self.has_mount
        self.mount_suspended = False
        self.wheelchair = False
        self.wheelchair_layout = None
        self.stool = None
        self.chair_travel = 0.
        self._moving = True
        if outfit in OUTFIT_GREETING:
            self.api.model_greeting_style(self.handle, OUTFIT_GREETING[outfit])
        panels = OUTFIT_DRAPES.get(outfit, {}) if outfit else DRAPES.get(name, {})
        for anchor, slots in panels.items():
            for slot in slots:
                if not self.api.model_bind_drape(self.handle, slot.encode(), anchor.encode()):
                    self.close()
                    raise RuntimeError(f"无法绑定{name}的衣料插槽 {slot}")
        if separate_broom and self.has_walk_broom:
            self.api.model_separate_broom(self.handle)
        window = OUTFIT_BLINK.get(outfit) if outfit else BLINK_WINDOWS.get(profile.asset)
        if window is not None:
            self.api.model_bind_blink(self.handle, *window)
        # The original Amiya's walk and relax clips and the illustrated
        # costume have no repeating blink track.
        self.blink_period = 3.7 if not profile.left or (outfit and not window) else 4.3 if profile.motion_asset else 0.
        self.blink_clock = 0.
        self.lid_phase = None
        self.sitting = False
        layout = (ct.c_float * 2)()
        self.api.model_layout(self.handle, layout)
        self.horizontal_reach = layout[0]
        self.standing_reach = layout[1]-g.floor
        style = (ct.c_float * len(profile.dance))(*profile.dance)
        self.api.model_dance_style(self.handle, style, layout[1]/DANCE_REFERENCE_HEIGHT)
        self.seated_reach = self.api.model_seated_height(self.handle)
        bounds = (ct.c_float * 4)()
        self.api.model_seat_bounds(self.handle, bounds)
        self.seat_extents = tuple(bounds)
        self.turn_view = self.turn_phase = self.turn_projection = None
        self.rear_pose = None
        self.carrying = False
        self.clipboard_dropped = False
        self.clipboard_image = QImage()
        region = (ct.c_int * 5)()
        if self.api.model_clipboard_region(self.handle, region) and not profile.motion_asset:
            x, y, width, height, degrees = region
            board = texture.copy(x, y, width, height)
            board.reinterpretAsFormat(QImage.Format_RGBA8888_Premultiplied)
            self.clipboard_image = board.transformed(QTransform().rotate(degrees))
        self.carry_mix = 0.
        self.carry_side = 0
        self.costume = None
        if profile.motion_asset:
            from deskpet.animation.whale_costume import WhaleCostume
            self.costume = WhaleCostume(self, root)
        self.frame = QImage()
        self.mesh_enabled = False
        self.mesh_frame = None
        self.mesh_only = False
        self._mesh_buffer = None
        self.device_ratio = 1.
        self.set_scale(factor)

    def paints_mesh(self):
        return (self.mesh_enabled and not self.wheelchair and not self.stool and self.costume is None
                and self.turn_phase is None and self.rear_pose is None)

    def set_render_density(self, device_ratio):
        """用窗体的设备像素比 device_ratio 更新缓冲，返回是否需要重绘。"""
        # Keep the source denser than the physical display. At a 1:1 ratio
        # Qt snaps the image to a whole pixel instead of filtering subpixel motion.
        density = max(DENSITY, device_ratio)
        if self.paints_mesh():
            density = 1.
        elif self.costume is None:
            # At 150% zoom the extra half-sample smooths fine hair and outlines.
            # Above that, taper the oversampling cost for multiple animated pets.
            density = max(DENSITY, min(2.5, 1.5*device_ratio), 1.25*device_ratio)
        if RENDER_QUALITY == "performance" and not self.paints_mesh():
            # Rasterize exactly the physical pixels the window shows. Moving
            # characters then need a quarter of the software raster work.
            density = max(1., device_ratio)
        pixels = round(self.size * density / DENSITY)
        if self.frame.width() == pixels and getattr(self, "device_ratio", None) == device_ratio:
            return False
        self.device_ratio = device_ratio
        self.frame = QImage(pixels, pixels, QImage.Format_RGBA8888_Premultiplied)
        if self.turn_view:
            self.turn_view.height = None
        self.paint_region = self.frame.rect()
        self.pose_bounds = (ct.c_float * 4)()
        return True

    def set_scale(self, factor):
        """按标准体型倍率 factor 更新高度、坐姿范围和走路速度。"""
        model_scale = DESKTOP_BASE_SCALE * factor
        self.scale = DENSITY * model_scale
        self.standing_height = self.standing_reach * model_scale
        if self.turn_view:
            self.turn_view.height = None
        self.seated_height = self.seated_reach * model_scale
        self.seat_bounds = tuple(v * model_scale for v in self.seat_extents)
        self.walk_speed = self.api.model_walk_speed(self.handle) * model_scale
        radius = math.ceil(FRAME_RADIUS * model_scale) * DENSITY
        self.size = 2 * radius
        self.base = QPointF(radius, math.ceil(FRAME_HEADROOM * model_scale) * DENSITY)
        self.set_render_density(self.device_ratio)
        if self.stool:
            self.stool.layout = stool_layout(self)
            self.turn_projection = seat_projection(self)
        elif self.wheelchair:
            self.wheelchair_layout = wheelchair_layout(self)
            self.turn_projection = seat_projection(self)

    def set_stool(self, ride):
        """圆凳临时替代已有座具，退出时恢复轮椅和坐骑偏好。"""
        self.stool = ride
        self.wheelchair_layout = None
        if ride or self.wheelchair:
            self.sit(on_furniture=True)
        else:
            self.walk(self._moving)
        self.step(.4, 0, 0., 0., walk_broom=self._moving)

    def set_wheelchair(self, enabled):
        """切换通用轮椅，保留角色自带的座椅。"""
        if self.stool or has_fixed_seat(self) or self.wheelchair == enabled:
            return
        self.wheelchair = bool(enabled)
        self.wheelchair_layout = None
        if self.wheelchair:
            self.sit()
        else:
            self.walk(self._moving)
        # Finish the authored Sit mix before anchoring the wheels to the floor.
        self.step(.4, 0, 0., 0., redraw=False)
        self.chair_travel = 0.
        self.draw()

    def set_mount_visible(self, visible):
        """设置坐骑显示偏好，下一帧起生效。"""
        self.mount_enabled = self.has_mount and bool(visible)

    def step(self, dt, side, weight, tilt, air=0., lag=0., impact=0., face=0, flip=None, hands=0., grip=HAND, dance=None, tracks=None, turn=None, quiet=0., footwork=(0., 0.), soft=(0., 0.), stage=(0., 0., 0., 0., 0.), seat_swing=0., rear_pose=None, *, walk_broom=False, mount_visible=None, blink=None, redraw=True):
        """推进骨骼一帧，叠加抓取、举手、持物或舞蹈姿态。

        dt 以秒计，side 为骨骼侧别，weight 为抓取权重，tilt 使用弧度。
        air、lag、impact 控制悬垂、滞后与着地缓冲。face 选择表情。
        flip 为躯干、大腿、小腿、上臂、前臂角度和手臂权重组成的六元组。
        hands 为举手权重，grip 为抓取类型，seat_swing 为坐姿摆脚幅度。
        blink 可指定本帧眨眼相位。锁定闭眼表情时保留闭合姿势。

        dance 依次接受拍数、总混合、脚步、重拍、应援跳与挥手的六项数据。
        tracks、footwork、soft、stage 为参考舞步、步法、轻柔与舞台动作权重。
        quiet 为摇头权重，turn 为转身相位，rear_pose 为背身动作名、循环和转身相位。
        walk_broom 为真时，有原版扫帚的角色在步行和悬停时显示它。
        mount_visible 为假时临时下地，不改变坐骑显示偏好。

        redraw 为假时可继续修改骨骼再统一绘制。返回舞步抬升的逻辑像素数。
        """
        if self.profile.chair_only:
            # The chair is part of the artwork. Keep its grounded Move or Relax
            # pose while procedural gestures and the camera control the arms.
            flip = dance = None
            weight = air = lag = impact = 0.
        if self.stool or self.wheelchair:
            flip = dance = None
            walk_broom = False
            weight = air = lag = impact = 0.
            if self.stool:
                mount_visible = False
                seat_swing = self.stool.swing
            elif self._moving:
                self.chair_travel += dt * self.walk_speed
        if self.has_mount:
            dismount = (dance is not None or flip is not None or
                        weight > .001 or air > .001 or impact > .001 or
                        self.carrying or self.carry_mix > .002)
            show = self.mount_enabled and not self.mount_suspended and mount_visible is not False and not dismount
            self.mount_visible = bool(self.api.model_set_mount_visible(self.handle, show, dt))
        period = 3.7 if self.has_mount and not self.mount_visible else self.blink_period
        if period and (not self.sitting or self.costume is not None):
            self.blink_clock = (self.blink_clock+dt) % period
            if blink is None:
                blink = blink_phase(self.blink_clock-(period-BLINK_DURATION))
        self.lid_phase = CLOSED_PHASE if face in (3, 6) else blink
        show_broom = self.has_walk_broom and walk_broom and not self.carrying
        if show_broom or self.walk_broom_mix:
            fade = dt/.15 if dt > 0. else 1.
            self.walk_broom_mix = min(1., max(0., self.walk_broom_mix+(fade if show_broom else -fade)))
            self.api.model_set_broom(self.handle, self.walk_broom_mix, 0.)
        pose = (ct.c_float * 6)(*flip) if flip is not None else None
        self.api.model_step(self.handle, dt, side, weight, tilt, air, lag, impact, face,
                            pose, hands, grip, self.costume is not None, self.clipboard_dropped)
        if seat_swing:
            self.api.model_seat_swing(self.handle, seat_swing)
        self.carry_mix += ((1. if self.carrying else 0.) - self.carry_mix) * (1.-math.exp(-15.*dt))
        if self.carry_mix > .002:
            self.api.model_carry(self.handle, self.carry_side, self.carry_mix)
        self.rear_pose = rear_pose if dance is not None else None
        self.turn_phase = turn if dance is not None and turn is not None and 0. < turn < 1. else None
        lift = 0.
        if dance is not None:
            weights = (ct.c_float * 3)(*tracks) if tracks is not None else None
            tuck = min(1., 1.4*math.sin(math.pi*self.turn_phase)**2) if self.turn_phase is not None else 0.
            stage_weights = (ct.c_float * 5)(*stage) if any(stage) else None
            lift = self.api.model_dance_stage(self.handle, *dance, weights, tuck, quiet,
                                              *footwork, *soft, stage_weights) * self.scale/DENSITY
        if redraw:
            self.draw()
        elif self.stool:
            self.stool.layout = stool_layout(self)
            self.turn_projection = seat_projection(self)
        elif self.wheelchair:
            self.wheelchair_layout = wheelchair_layout(self)
            self.turn_projection = seat_projection(self)
        elif self.turn_phase is None and self.rear_pose is None:
            self.turn_projection = None
        return lift

    def head_bounds(self):
        """在骨骼局部的逻辑坐标中返回当前头部边界，包含转身投影。"""
        if self.costume:
            bounds = self.costume.head_bounds
        else:
            points = (ct.c_float * 4)()
            self.api.model_head_bounds(self.handle, points)
            x, top, right, bottom = points
            bounds = QRectF(x, -top, right-x, top-bottom)
        factor = self.scale/DENSITY
        rect = QRectF(bounds.topLeft()*factor, bounds.bottomRight()*factor)
        return self.turn_projection.mapRect(rect) if self.turn_projection else rect

    def set_action_face(self, face):
        self.api.model_action_face(self.handle, face)
        if face in (3, 6):
            self.set_blink(CLOSED_PHASE)

    def set_live_face(self, blink, smile, mouth):
        """在当前帧应用 0–1 眼睑闭合、笑容和张嘴幅度，下一次 step 恢复原动画。"""
        self.lid_phase = None
        self.api.model_live_face(self.handle, *(min(1., max(0., x)) for x in (blink, smile, mouth)))

    def set_blink(self, phase):
        """Play one phase of the eyelid track over the current sampled pose."""
        self.lid_phase = phase

    def mouth(self):
        """Return the posed mouth contact in logical rig coordinates."""
        if self.costume:
            point = self.costume.mouth(self)
        else:
            xy = (ct.c_float * 2)()
            self.api.model_mouth(self.handle, xy)
            point = QPointF(xy[0], -xy[1])
        point *= self.scale / DENSITY
        return self.turn_projection.map(point) if self.turn_projection else point

    def set_broom(self, visibility, extension=0.):
        # A staged broom ride controls its own fade and shaft extension.
        self.walk_broom_mix = 0.
        self.api.model_set_broom(self.handle, visibility, extension)

    def set_tenzin_visible(self, visible):
        self.api.model_set_tenzin_visible(self.handle, visible)
        self.draw()

    def broom_grip(self):
        """Find a forward, reachable grip on the visible shaft."""
        side = ct.c_int()
        xyz = (ct.c_float * 3)()
        if self.api.model_broom_grip(self.handle, ct.byref(side), xyz):
            scale = self.scale/DENSITY
            return side.value, QPointF(xyz[0], -xyz[1])*scale, xyz[2]*scale
        return None

    def broom_sprite(self, ratio):
        """Rasterize just the posed broom at the target screen's density."""
        if not self.has_walk_broom:
            return None
        bounds = (ct.c_float * 4)()
        if not self.api.model_broom_bounds(self.handle, bounds):
            return None
        scale = self.scale*ratio/DENSITY
        left, top, right, bottom = bounds
        rect = QRectF(left*scale, -top*scale, (right-left)*scale, (top-bottom)*scale).toAlignedRect()
        image = QImage(rect.size(), QImage.Format_RGBA8888_Premultiplied)
        image.fill(Qt.transparent)
        self.api.model_draw_broom_tile(self.handle, int(VoidPtr(image.bits())), image.width(), image.height(),
                                      image.bytesPerLine()//4, self.texture, self.width, self.height,
                                      scale, -rect.x(), -rect.y())
        image.setDevicePixelRatio(ratio)
        return QPointF(rect.topLeft())/ratio, image

    def halo_bounds(self, mode):
        """设置光环模式并返回当前附件的逻辑坐标边界。"""
        points = (ct.c_float * 4)()
        if not self.api.model_halo(self.handle, mode, points):
            return QRectF()
        x, y, right, top = points
        factor = self.scale/DENSITY
        return QRectF(x*factor, -top*factor, (right-x)*factor, (top-y)*factor)

    def dance_travel(self, beat):
        """返回舞步在未镜像的逻辑桌面坐标中的横向位移。"""
        return self.api.model_dance_travel(self.handle, beat) * self.scale / DENSITY

    def walk_phase(self):
        """返回骨骼当前走路循环的归一化相位。"""
        return self.api.model_walk_phase(self.handle)

    def set_walk_phase(self, phase):
        """将走路动画定位到指定的归一化相位。"""
        self.api.model_set_walk_phase(self.handle, phase)

    def paint_rect(self):
        """返回裁剪后的骨骼帧在局部坐标中的范围。"""
        # Keep the skeleton origin fixed while skipping the transparent atlas margins.
        unit = self.size / (DENSITY * self.frame.width())
        rect = self.paint_region
        return QRectF(rect.x()*unit-self.base.x()/DENSITY, rect.y()*unit-self.base.y()/DENSITY,
                      rect.width()*unit, rect.height()*unit)

    def paint(self, painter):
        """将裁剪后的帧绘制到骨骼局部坐标，返回覆盖的目标矩形。"""
        target = self.paint_rect()
        painter.drawImage(target, self.frame, QRectF(self.paint_region))
        return target

    def front_region(self, multiplier):
        """根据当前骨骼外接范围计算需要栅格化的像素矩形。"""
        self.api.model_pose_bounds(self.handle, self.pose_bounds)
        left, top, right, bottom = self.pose_bounds
        scale = self.scale*multiplier
        ox, oy = self.base.x()*multiplier, self.base.y()*multiplier
        rect = QRectF(ox+left*scale, oy-top*scale, (right-left)*scale, (top-bottom)*scale)
        return rect.toAlignedRect().adjusted(-2, -2, 2, 2).intersected(self.frame.rect())

    def draw(self):
        """按当前动作选择正面渲染或正背面合成。"""
        self.turn_projection = None
        self.mesh_frame = None
        self.mesh_only = False
        if self.mesh_enabled:
            self.set_render_density(self.device_ratio)
        if self.turn_phase is None and self.rear_pose is None:
            self.draw_front()
            if self.stool:
                self.stool.layout = compose_stool(self)
                self.turn_projection = seat_projection(self)
            elif self.wheelchair:
                self.wheelchair_layout = compose_wheelchair(self, self.chair_travel)
                self.turn_projection = seat_projection(self)
            return
        if self.turn_view is None:
            from deskpet.animation.dance_turn import DanceTurn
            self.turn_view = DanceTurn(self.name, outfit=self.outfit)
        multiplier = self.frame.width() / self.size
        self.turn_projection = self.turn_view.composite(
            self, self.rear_pose[2] if self.rear_pose else self.turn_phase, self.base*multiplier,
            self.support(), DENSITY*multiplier, self.rear_pose[:2] if self.rear_pose else None)
        self.paint_region = self.frame.rect()

    def draw_mesh(self):
        """更新 GPU 网格，保留上一次提交给输入窗体的像素。"""
        if not self.paints_mesh():
            self.draw()
            return
        self.draw_front(rasterize=False)
        self.mesh_only = self.mesh_frame is not None
        if not self.mesh_only:
            self.draw()

    def draw_front(self, *, rasterize=True):
        """生成正面画面。GPU 路径仅在 CPU 生成一倍命中帧，同时导出网格。"""
        self.mesh_frame = None
        if self.lid_phase is not None and self.costume is None:
            self.api.model_blink(self.handle, eyelid_closure(self.lid_phase), self.lid_phase > CLOSED_PHASE)
        pixels = self.frame.width()
        multiplier = pixels / self.size
        if self.costume:
            self.costume.draw(self, multiplier)
            self.paint_region = self.frame.rect()
        else:
            # Clear the old footprint too, so that moving or switching poses
            # cannot leave stray pixels for hit tests or a later turn.
            rect = self.front_region(multiplier)
            if rasterize:
                painter = QPainter(self.frame)
                painter.setCompositionMode(QPainter.CompositionMode_Source)
                painter.fillRect(self.paint_region, Qt.transparent)
                painter.end()
                self.paint_region = rect
            if rect.isEmpty():
                return
            x, y = rect.x(), rect.y()
            stride = self.frame.bytesPerLine()
            offset = y*stride + x*4
            address = int(VoidPtr(self.frame.bits())) + offset if rasterize else None
            args = (self.handle, address, rect.width(), rect.height(), stride//4,
                    self.texture, self.width, self.height, self.scale*multiplier,
                    self.base.x()*multiplier-x, self.base.y()*multiplier-y)
            if not self.paints_mesh():
                self.api.model_draw_tile(*args)
                return
            if self._mesh_buffer is None:
                self._mesh_buffer = MeshFrame(self.texture, self.width, self.height)
            mesh = self._mesh_buffer
            if not mesh.draw(self.api.model_draw_mesh_tile, args):
                mesh.grow()
                if rasterize:
                    painter = QPainter(self.frame)
                    painter.setCompositionMode(QPainter.CompositionMode_Source)
                    painter.fillRect(rect, Qt.transparent)
                    painter.end()
                    args = (args[0], int(VoidPtr(self.frame.bits())) + offset, *args[2:])
                if not mesh.draw(self.api.model_draw_mesh_tile, args):
                    return
            self.mesh_frame = mesh


    def flip_center(self):
        """返回后空翻旋转中心的骨骼局部逻辑坐标。"""
        xy = (ct.c_float * 2)()
        self.api.model_flip_center(self.handle, xy)
        return QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)

    def support(self, angle=0.):
        """返回指定倾角下两侧脚底的横坐标、支撑高度和左脚承重权重。"""
        layout = self.stool.layout if self.stool else self.wheelchair_layout
        if layout is not None:
            ground = layout.ground
            half = 65. * layout.unit
            c, s = math.cos(angle), math.sin(angle)
            x = c*ground.x() - s*ground.y()
            low = -c*ground.y() - s*ground.x() - abs(s)*half
            return x-c*half, x+c*half, low, .5
        feet = (ct.c_float * 4)()
        self.api.model_support(self.handle, angle, feet)
        scale = self.scale / DENSITY
        return feet[0] * scale, feet[1] * scale, feet[2] * scale, feet[3]

    def palm(self, side):
        """返回指定一侧手掌的骨骼局部逻辑坐标。"""
        return self.grip_point(HAND, side)

    def shoulder(self, side):
        """返回指定一侧肩关节在当前姿态中的逻辑坐标。"""
        xy = (ct.c_float * 2)()
        self.api.model_shoulder(self.handle, side, xy)
        point = QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)
        return self.turn_projection.map(point) if self.turn_projection else point

    def elbow(self, side):
        """返回指定一侧肘关节在当前姿态中的逻辑坐标。"""
        xy = (ct.c_float * 2)()
        self.api.model_elbow(self.handle, side, xy)
        point = QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)
        return self.turn_projection.map(point) if self.turn_projection else point

    def arm_span(self, side):
        """返回指定一侧手臂的可达长度，单位为逻辑像素。"""
        return self.api.model_arm_span(self.handle, side) * self.scale / DENSITY

    def sole_point(self, side):
        """Return the model's tread reference in logical rig coordinates."""
        xy = (ct.c_float * 2)()
        self.api.model_sole_point(self.handle, side, xy)
        return QPointF(xy[0], -xy[1])*(self.scale/DENSITY)

    def aim_sole(self, side, target, pitch, weight):
        """Blend one leg toward a tread position and angle in rig coordinates."""
        factor = DENSITY/self.scale
        self.api.model_aim_sole(self.handle, side, target.x()*factor, -target.y()*factor, -pitch, weight)

    def sole_support_drop(self, side, target, pitch, up):
        """Measure how far the root must lower for the planted tread to reach."""
        factor = DENSITY/self.scale
        return self.api.model_sole_support_drop(self.handle, side, target.x()*factor, -target.y()*factor,
                                                -pitch, up.x(), -up.y())/factor

    def aim_hand(self, side, target, weight=1., *, redraw=True, elbow_down=False):
        """以 side 指定的一侧手臂做 IK，使手掌伸向 target。

        target 为骨骼局部的逻辑像素。weight 控制混合比例，redraw 控制立即绘制。
        elbow_down 为真时让肘部从下方绕向落点。
        """
        if weight <= 0.:
            return
        if self.turn_projection:
            inverse, valid = self.turn_projection.inverted()
            if not valid:
                return
            target = inverse.map(target)
        factor = DENSITY / self.scale
        solve = self.api.model_aim_hand_low if elbow_down else self.api.model_aim_hand
        solve(self.handle, side, target.x()*factor, -target.y()*factor, min(1., weight))
        if redraw:
            self.draw()

    def crouch(self, depth=0., *, redraw=True):
        """将髋部压低 depth 个逻辑像素并尽量保持脚底位置。

        redraw 为假时可在重绘之前继续读取新的肩部或髋部位置。
        """
        if depth > 0. and not uses_seat(self):
            self.api.model_crouch(self.handle, depth * DENSITY / self.scale)
            if redraw:
                self.draw()

    def rotate_joint(self, joint, degrees, weight=1., *, redraw=True):
        """将语义关节 joint 顺时针旋转 degrees 度并按 weight 混合。

        joint 可用 head、chest、waist、tail。redraw 控制是否立即绘制。
        """
        index = ("head", "chest", "waist", "tail").index(joint)
        if degrees and weight > 0.:
            self.api.model_rotate_joint(self.handle, index, -degrees*min(1., weight))
            if redraw:
                self.draw()

    def rotate_leg(self, side, thigh, shin, shoe, weight=1., *, redraw=True):
        """旋转 side 一侧的大腿 thigh、小腿 shin 及鞋子 shoe。

        三个角度都以度计。weight 为混合比例，redraw 控制是否立即绘制。
        """
        if weight > 0.:
            self.api.model_rotate_leg(self.handle, side, -thigh, -shin, -shoe, min(1., weight))
            if redraw:
                self.draw()

    def _parts_tile(self, parts):
        """按部位掩码选取当前骨骼帧中实际需要栅格化的图块。"""
        points = (ct.c_float * 4)()
        if not self.api.model_parts_bounds(self.handle, parts, points):
            return QRect(), QRectF()
        left, top, right, bottom = points
        multiplier = self.frame.width() / self.size
        origin = self.base * multiplier
        scale = self.scale * multiplier
        bounds = QRectF(origin.x()+left*scale, origin.y()-top*scale,
                        (right-left)*scale, (top-bottom)*scale)
        tile = bounds.toAlignedRect().adjusted(-2, -2, 2, 2)
        unit = 1. / (DENSITY * multiplier)
        target = QRectF((tile.x()-origin.x())*unit, (tile.y()-origin.y())*unit,
                        tile.width()*unit, tile.height()*unit)
        return tile, target

    def arm_bounds(self, side):
        """返回指定一侧手臂在骨骼局部逻辑坐标中的绘制边界。"""
        return self.parts_bounds(self._arm_parts(side))

    def _arm_parts(self, side):
        if len(self.profile.hand_sides) == 1:
            side = self.profile.hand_sides[0]
        return UPPER_ARM[side] | FOREARM[side] | PALM[side]

    def parts_bounds(self, parts):
        """返回选中部位在骨骼局部坐标中的绘制范围。"""
        parts &= ALL_PARTS
        if not parts:
            return QRectF()
        if parts == ALL_PARTS:
            return self.paint_rect()
        if self.costume:
            rect = self.costume.parts_bounds(parts, self)
            factor = self.scale / DENSITY
            rect = QRectF(rect.topLeft()*factor, rect.bottomRight()*factor).adjusted(-1., -1., 1., 1.)
        else:
            _, rect = self._parts_tile(parts)
        return self.turn_projection.mapRect(rect) if self.turn_projection else rect

    def paint_arm(self, painter, side):
        """沿用骨骼的绘制变换，将指定一侧手臂叠画到其他精灵上。"""
        return self.paint_parts(painter, self._arm_parts(side))

    def paint_parts(self, painter, parts):
        """按原始插槽顺序绘制位掩码包含的部位，支持 | 组合与 ~ 反选。"""
        parts &= ALL_PARTS
        if not parts:
            return QRectF()
        if parts == ALL_PARTS:
            return self.paint(painter)
        painter.save()
        if self.turn_projection:
            painter.setTransform(self.turn_projection, True)
        if self.costume:
            factor = self.scale / DENSITY
            painter.scale(factor, factor)
            self.costume.paint_parts(painter, parts, self)
            target = self.parts_bounds(parts)
        else:
            rect, target = self._parts_tile(parts)
            if not rect.isEmpty():
                tile = QImage(rect.size(), QImage.Format_RGBA8888_Premultiplied)
                tile.fill(Qt.transparent)
                multiplier = self.frame.width() / self.size
                origin = self.base * multiplier
                self.api.model_draw_parts_tile(self.handle, ct.addressof(ct.c_ubyte.from_buffer(tile.bits())),
                                               tile.width(), tile.height(), tile.bytesPerLine()//4, self.texture,
                                               self.width, self.height, self.scale*multiplier,
                                               origin.x()-rect.x(), origin.y()-rect.y(), parts)
                painter.drawImage(target, tile)
            if self.turn_projection:
                target = self.turn_projection.mapRect(target)
        painter.restore()
        return target

    def grip_point(self, grip, side):
        """返回抓点的骨骼局部逻辑像素坐标。

        grip 取 HAND、CHEST 或 LEG。side 是手或腿的侧别索引。
        """
        xy = (ct.c_float * 2)()
        self.api.model_grip(self.handle, grip, side, xy)
        point = QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)
        return self.turn_projection.map(point) if self.turn_projection else point

    def hip(self):
        """返回髋部锚点在骨骼局部逻辑坐标中的位置。"""
        xy = (ct.c_float * 2)()
        self.api.model_hip(self.handle, xy)
        return QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)

    def leg_pivot(self, side):
        """返回指定一侧腿部的局部旋转支点。"""
        xy = (ct.c_float * 2)()
        self.api.model_leg_pivot(self.handle, side, xy)
        return QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)

    def sit(self, arrival_duration=0., *, on_furniture=False):
        """切入坐姿。坐到宿舍家具时，使用不带自有座椅的 Sit 动作。"""
        if self.profile.chair_only and not on_furniture:
            self.walk(False)
            return
        self.sitting = True
        if arrival_duration:
            self.api.model_perch(self.handle, arrival_duration)
        else:
            self.api.model_motion(self.handle, 2)

    def sleep(self, elapsed):
        """采样模型自带的睡眠片段，下一次 step 仍按原来的动作轨道播放。"""
        if not self.api.model_sleep(self.handle, elapsed):
            return False
        self.lid_phase = CLOSED_PHASE if self.costume else None
        self.turn_phase = self.rear_pose = self.turn_projection = None
        self.mesh_only = False
        # Keep a selected wheelchair for the next step, off the mattress.
        self.draw_front()
        return True

    def walk(self, enabled):
        """根据开关切换骨骼的原始走路与待机动画。"""
        self._moving = bool(enabled)
        if self.stool or self.wheelchair:
            return
        self.sitting = False
        self.api.model_motion(self.handle, enabled)

    def close(self):
        """释放该骨骼所持有的原生模型句柄。"""
        self.api.model_close(self.handle)
        self.handle = None
