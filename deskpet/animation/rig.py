"""Spine 3.8 adapter for the default Amiya model."""
import ctypes as ct
import math
import os
import subprocess
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from deskpet import ROOT
from deskpet.animation.roster import ROSTER

SIZE = 576  # Leave room below the origin for Amiya's seated boots.
BASE = QPointF(256, 456)
SCALE = 0.94
DENSITY = 2
HAND, CHEST, LEG = range(3)
DANCE_AUTO_FACE = 7


def library_path():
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


def load_library():
    api = ct.CDLL(str(library_path()))
    ptr, f, i = ct.c_void_p, ct.c_float, ct.c_int
    for name, result, args in [
        ("model_open", ptr, [ct.c_char_p, i, ct.c_char_p, i, ct.POINTER(ct.c_char_p), ct.POINTER(f), i, i]),
        ("model_prepare_atlas", None, [ptr, i]),
        ("model_pose_bounds", None, [ptr, ct.POINTER(f)]),
        ("model_costume_pose", None, [ptr, ct.POINTER(f)]),
        ("model_head_bounds", None, [ptr, ct.POINTER(f)]),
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
        ("model_flip_center", None, [ptr, ct.POINTER(f)]),
        ("model_support", None, [ptr, f, ct.POINTER(f)]),
        ("model_grip", None, [ptr, i, i, ct.POINTER(f)]),
        ("model_carry", None, [ptr, i, f]),
        ("model_draw", None, [ptr, ptr, i, ptr, i, i, f, f, f]),
        ("model_draw_tile", None, [ptr, ptr, i, i, i, ptr, i, i, f, f, f]),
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


class Rig:
    def __init__(self, name="阿米娅", factor=1.):
        self.name = name
        profile = ROSTER[name]
        asset = ROOT / "assets" / (profile.motion_asset or profile.asset)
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
        self.size, self.base, self.full_scale = SIZE, BASE, SCALE
        layout = (ct.c_float * 2)()
        self.api.model_layout(self.handle, layout)
        self.standing_reach = layout[1]-g.floor
        if bindings:
            self.size, self.base = 1024, QPointF(512, 800)
            self.full_scale = min(1.15, 425 / layout[1], 450 / layout[0])
        style = (ct.c_float * len(profile.dance))(*profile.dance)
        self.api.model_dance_style(self.handle, style, SCALE/self.full_scale)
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
            self.costume = WhaleCostume(self)
        self.set_scale(factor)
        self.frame = QImage()
        self.set_render_density(1.)

    def set_render_density(self, device_ratio):
        # Keep the source denser than the physical display. At a 1:1 ratio
        # Qt snaps the image to a whole pixel instead of filtering subpixel motion.
        density = max(DENSITY, device_ratio)
        if self.costume is None:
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
        self.scale = self.full_scale * factor
        self.standing_height = self.standing_reach * self.scale / DENSITY
        if self.turn_view:
            self.turn_view.height = None
        self.seated_height = self.seated_reach * self.scale / DENSITY
        self.seat_bounds = tuple(v * self.scale / DENSITY for v in self.seat_extents)
        self.walk_speed = self.api.model_walk_speed(self.handle) * self.scale / DENSITY

    def step(self, dt, side, weight, tilt, air=0., lag=0., impact=0., face=0, flip=None, hands=0., grip=HAND, dance=None, tracks=None, turn=None, quiet=0., footwork=(0., 0.), soft=(0., 0.), stage=(0., 0., 0., 0., 0.), seat_swing=0., rear_pose=None):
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
        self.draw()
        return lift

    def head_bounds(self):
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

    def halo_bounds(self, mode):
        points = (ct.c_float * 4)()
        if not self.api.model_halo(self.handle, mode, points):
            return QRectF()
        x, y, right, top = points
        factor = self.scale/DENSITY
        return QRectF(x*factor, -top*factor, (right-x)*factor, (top-y)*factor)

    def dance_travel(self, beat):
        """Unmirrored side-step displacement in logical desktop pixels."""
        return self.api.model_dance_travel(self.handle, beat) * self.scale / DENSITY

    def walk_phase(self):
        return self.api.model_walk_phase(self.handle)

    def set_walk_phase(self, phase):
        self.api.model_set_walk_phase(self.handle, phase)

    def paint(self, painter):
        # Keep the skeleton origin fixed while skipping the transparent atlas margins.
        unit = self.size / (DENSITY * self.frame.width())
        rect = self.paint_region
        target = QRectF(rect.x()*unit-self.base.x()/DENSITY, rect.y()*unit-self.base.y()/DENSITY,
                        rect.width()*unit, rect.height()*unit)
        painter.drawImage(target, self.frame, QRectF(rect))
        return target

    def front_region(self, multiplier):
        self.api.model_pose_bounds(self.handle, self.pose_bounds)
        left, top, right, bottom = self.pose_bounds
        scale = self.scale*multiplier
        ox, oy = self.base.x()*multiplier, self.base.y()*multiplier
        rect = QRectF(ox+left*scale, oy-top*scale, (right-left)*scale, (top-bottom)*scale)
        return rect.toAlignedRect().adjusted(-2, -2, 2, 2).intersected(self.frame.rect())

    def draw(self):
        self.turn_projection = None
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

    def draw_front(self):
        pixels = self.frame.width()
        multiplier = pixels / self.size
        if self.costume:
            self.costume.draw(self, multiplier)
            self.paint_region = self.frame.rect()
        else:
            # Clear the old footprint too, so that moving or switching poses
            # cannot leave stray pixels for hit tests or a later turn.
            painter = QPainter(self.frame)
            painter.setCompositionMode(QPainter.CompositionMode_Source)
            painter.fillRect(self.paint_region, Qt.transparent)
            painter.end()
            self.paint_region = rect = self.front_region(multiplier)
            if rect.isEmpty():
                return
            x, y = rect.x(), rect.y()
            stride = self.frame.bytesPerLine()
            address = ct.addressof(ct.c_ubyte.from_buffer(self.frame.bits())) + y*stride + x*4
            self.api.model_draw_tile(self.handle, address, rect.width(), rect.height(), stride//4,
                                     self.texture, self.width, self.height, self.scale*multiplier,
                                     self.base.x()*multiplier-x, self.base.y()*multiplier-y)


    def flip_center(self):
        xy = (ct.c_float * 2)()
        self.api.model_flip_center(self.handle, xy)
        return QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)

    def support(self, angle=0.):
        feet = (ct.c_float * 4)()
        self.api.model_support(self.handle, angle, feet)
        scale = self.scale / DENSITY
        return feet[0] * scale, feet[1] * scale, feet[2] * scale, feet[3]

    def palm(self, side):
        return self.grip_point(HAND, side)

    def grip_point(self, grip, side):
        xy = (ct.c_float * 2)()
        self.api.model_grip(self.handle, grip, side, xy)
        point = QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)
        return self.turn_projection.map(point) if self.turn_projection else point

    def hip(self):
        xy = (ct.c_float * 2)()
        self.api.model_hip(self.handle, xy)
        return QPointF(xy[0], -xy[1]) * (self.scale / DENSITY)

    def sit(self, arrival_duration=0.):
        if arrival_duration:
            self.api.model_perch(self.handle, arrival_duration)
        else:
            self.api.model_motion(self.handle, 2)

    def walk(self, enabled):
        self.api.model_motion(self.handle, enabled)

    def close(self):
        self.api.model_close(self.handle)
        self.handle = None
