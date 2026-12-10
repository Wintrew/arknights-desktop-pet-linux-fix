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
from deskpet.animation.role_assets import role_asset_root
from deskpet.animation.roster import ROSTER

DENSITY = 2
FRAME_RADIUS = 416
FRAME_HEADROOM = 576
# Procedural dance distances are calibrated on an approximately 452-unit rig.
DANCE_REFERENCE_HEIGHT = 425 / 0.94
HAND, CHEST, LEG = range(3)
DANCE_AUTO_FACE = 7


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
    headers = [ROOT / "native/dance_tracks.h", ROOT / "native/audio_levels.h", *list((source / "include/spine").glob("*.h"))]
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
        ("model_prepare_atlas", None, [ptr, i]),
        ("model_alpha_mask", None, [ptr, i, ptr, i, i, i, i, i]),
        ("model_alpha_top", i, [ptr, i, i, i]),
        ("model_alpha_coverage", None, [ptr, i, ptr, i, i, i]),
        ("model_pose_bounds", None, [ptr, ct.POINTER(f)]),
        ("model_costume_pose", None, [ptr, ct.POINTER(f)]),
        ("model_head_bounds", None, [ptr, ct.POINTER(f)]),
        ("model_action_face", None, [ptr, i]),
        ("model_set_broom", None, [ptr, f, f]),
        ("model_broom_grip", i, [ptr, ct.POINTER(i), ct.POINTER(f)]),
        ("model_halo", i, [ptr, i, ct.POINTER(f)]),
        ("model_layout", None, [ptr, ct.POINTER(f)]),
        ("model_close", None, [ptr]),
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
        ("model_hip", None, [ptr, ct.POINTER(f)]),
        ("model_sole_point", None, [ptr, i, ct.POINTER(f)]),
        ("model_aim_sole", None, [ptr, i, f, f, f, f]),
        ("model_sole_support_drop", f, [ptr, i, f, f, f, f, f]),
        ("model_leg_pivot", None, [ptr, i, ct.POINTER(f)]),
        ("model_flip_center", None, [ptr, ct.POINTER(f)]),
        ("model_support", None, [ptr, f, ct.POINTER(f)]),
        ("model_grip", None, [ptr, i, i, ct.POINTER(f)]),
        ("model_shoulder", None, [ptr, i, ct.POINTER(f)]),
        ("model_arm_span", f, [ptr, i]),
        ("model_aim_hand", None, [ptr, i, f, f, f]),
        ("model_crouch", None, [ptr, f]),
        ("model_rotate_joint", None, [ptr, i, f]),
        ("model_rotate_leg", None, [ptr, i, f, f, f, f]),
        ("model_arm_bounds", i, [ptr, i, ct.POINTER(f)]),
        ("model_carry", None, [ptr, i, f]),
        ("model_draw", None, [ptr, ptr, i, ptr, i, i, f, f, f]),
        ("model_draw_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f]),
        ("model_draw_mesh_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f, ptr, i, ptr, i, ct.POINTER(i)]),
        ("model_draw_arm_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f, i]),
    ]:
        fn = getattr(api, name)
        fn.restype, fn.argtypes = result, args
    if sys.platform == "darwin":
        api.pet_reveal_here.argtypes = [ptr]
        api.pet_reveal_here.restype = None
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
    """Find the first clickable row in a one-to-one premultiplied frame."""
    rect = image.rect().intersected(bounds)
    if rect.isEmpty():
        return 0
    stride = image.bytesPerLine()
    start = int(VoidPtr(image.constBits())) + rect.y()*stride + 4*rect.x()
    offset = load_library().model_alpha_top(start, stride, rect.width(), rect.height())
    return rect.top() + offset if offset >= 0 else 0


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

    def __init__(self, name="阿米娅", factor=1.):
        """按 ROSTER 中的名称 name 加载骨架和贴图。

        factor 为每个 Spine 单位对应的逻辑像素数，大档为 1.0。
        """
        self.name = name
        profile = ROSTER[name]
        self.has_walk_broom = profile.walk_broom
        self.walk_broom_mix = 0.
        root = role_asset_root(name)
        if root is None:
            raise RuntimeError(f"{name}的资源包尚未安装，请在切换干员中下载。")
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
        gait = (ct.c_float * 12)(g.cycles, g.left_midstance, g.stride, g.floor, *g.left, *g.right)
        atlas = asset.with_suffix(".atlas").read_bytes()
        skeleton = asset.with_suffix(".skel").read_bytes()
        self.handle = self.api.model_open(atlas, len(atlas), skeleton, len(skeleton),
                                          bindings, gait, g.keep_authored_pose, profile.foreground_dance_arm)
        if not self.handle:
            raise RuntimeError(f"无法加载{name}的模型或骨骼绑定")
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
        return self.mesh_enabled and self.costume is None and self.turn_phase is None and self.rear_pose is None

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
        self.scale = DENSITY * factor
        self.standing_height = self.standing_reach * self.scale / DENSITY
        if self.turn_view:
            self.turn_view.height = None
        self.seated_height = self.seated_reach * self.scale / DENSITY
        self.seat_bounds = tuple(v * self.scale / DENSITY for v in self.seat_extents)
        self.walk_speed = self.api.model_walk_speed(self.handle) * self.scale / DENSITY
        radius = math.ceil(FRAME_RADIUS * factor) * DENSITY
        self.size = 2 * radius
        self.base = QPointF(radius, math.ceil(FRAME_HEADROOM * factor) * DENSITY)
        self.set_render_density(self.device_ratio)

    def step(self, dt, side, weight, tilt, air=0., lag=0., impact=0., face=0, flip=None, hands=0., grip=HAND, dance=None, tracks=None, turn=None, quiet=0., footwork=(0., 0.), soft=(0., 0.), stage=(0., 0., 0., 0., 0.), seat_swing=0., rear_pose=None, *, walk_broom=False, redraw=True):
        """推进骨骼一帧，叠加抓取、举手、持物或舞蹈姿态。

        dt 以秒计，side 为骨骼侧别，weight 为抓取权重，tilt 使用弧度。
        air、lag、impact 控制悬垂、滞后与着地缓冲。face 选择表情。
        flip 为躯干、大腿、小腿、上臂、前臂角度和手臂权重组成的六元组。
        hands 为举手权重，grip 为抓取类型，seat_swing 为坐姿摆脚幅度。

        dance 依次接受拍数、总混合、脚步、重拍、应援跳与挥手的六项数据。
        tracks、footwork、soft、stage 为参考舞步、步法、轻柔与舞台动作权重。
        quiet 为摇头权重，turn 为转身相位，rear_pose 为背身动作名、循环和转身相位。
        walk_broom 为真时，有原版扫帚的角色在步行和悬停时显示它。

        redraw 为假时可继续修改骨骼再统一绘制。返回舞步抬升的逻辑像素数。
        """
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

    def set_broom(self, visibility, extension=0.):
        # A staged broom ride controls its own fade and shaft extension.
        self.walk_broom_mix = 0.
        self.api.model_set_broom(self.handle, visibility, extension)

    def broom_grip(self):
        """Find a forward, reachable grip on the visible shaft."""
        side = ct.c_int()
        xyz = (ct.c_float * 3)()
        if self.api.model_broom_grip(self.handle, ct.byref(side), xyz):
            scale = self.scale/DENSITY
            return side.value, QPointF(xyz[0], -xyz[1])*scale, xyz[2]*scale
        return None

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

    def paint(self, painter):
        """将裁剪后的帧绘制到骨骼局部坐标，返回覆盖的目标矩形。"""
        # Keep the skeleton origin fixed while skipping the transparent atlas margins.
        unit = self.size / (DENSITY * self.frame.width())
        rect = self.paint_region
        target = QRectF(rect.x()*unit-self.base.x()/DENSITY, rect.y()*unit-self.base.y()/DENSITY,
                        rect.width()*unit, rect.height()*unit)
        painter.drawImage(target, self.frame, QRectF(rect))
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
            return
        if self.turn_view is None:
            from deskpet.animation.dance_turn import DanceTurn
            self.turn_view = DanceTurn(self.name)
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

    def aim_hand(self, side, target, weight=1., *, redraw=True):
        """以 side 指定的一侧手臂做 IK，使手掌伸向 target。

        target 为骨骼局部的逻辑像素。weight 控制混合比例，redraw 控制立即绘制。
        """
        if weight <= 0.:
            return
        if self.turn_projection:
            inverse, valid = self.turn_projection.inverted()
            if not valid:
                return
            target = inverse.map(target)
        factor = DENSITY / self.scale
        self.api.model_aim_hand(self.handle, side, target.x()*factor, -target.y()*factor, min(1., weight))
        if redraw:
            self.draw()

    def crouch(self, depth=0., *, redraw=True):
        """将髋部压低 depth 个逻辑像素并尽量保持脚底位置。

        redraw 为假时可在重绘之前继续读取新的肩部或髋部位置。
        """
        if depth > 0.:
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

    def _arm_tile(self, side):
        """将指定一侧手臂单独渲染到用于遮挡合成的像素图块。"""
        points = (ct.c_float * 4)()
        if not self.api.model_arm_bounds(self.handle, side, points):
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
        if self.costume:
            rect = self.costume.arm_bounds(side)
            factor = self.scale / DENSITY
            rect = QRectF(rect.topLeft()*factor, rect.bottomRight()*factor).adjusted(-1., -1., 1., 1.)
        else:
            _, rect = self._arm_tile(side)
        return self.turn_projection.mapRect(rect) if self.turn_projection else rect

    def paint_arm(self, painter, side):
        """沿用骨骼的绘制变换，将指定一侧手臂叠画到其他精灵上。"""
        painter.save()
        if self.turn_projection:
            painter.setTransform(self.turn_projection, True)
        if self.costume:
            factor = self.scale / DENSITY
            painter.scale(factor, factor)
            self.costume.paint_arm(painter, side)
            target = self.arm_bounds(side)
        else:
            rect, target = self._arm_tile(side)
            if not rect.isEmpty():
                tile = QImage(rect.size(), QImage.Format_RGBA8888_Premultiplied)
                tile.fill(Qt.transparent)
                multiplier = self.frame.width() / self.size
                origin = self.base * multiplier
                self.api.model_draw_arm_tile(self.handle, ct.addressof(ct.c_ubyte.from_buffer(tile.bits())),
                                             tile.width(), tile.height(), tile.bytesPerLine()//4, self.texture,
                                             self.width, self.height, self.scale*multiplier,
                                             origin.x()-rect.x(), origin.y()-rect.y(), side)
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

    def sit(self, arrival_duration=0.):
        """切入坐姿，可指定坐下过渡持续的秒数。"""
        if arrival_duration:
            self.api.model_perch(self.handle, arrival_duration)
        else:
            self.api.model_motion(self.handle, 2)

    def walk(self, enabled):
        """根据开关切换骨骼的原始走路与待机动画。"""
        self.api.model_motion(self.handle, enabled)

    def close(self):
        """释放该骨骼所持有的原生模型句柄。"""
        self.api.model_close(self.handle)
        self.handle = None
