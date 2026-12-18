"""Perspective-correct software rendering for a static room and its hit map."""
from array import array
import ctypes as ct
from functools import lru_cache
import math

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QBitmap, QImage, QRegion
from shiboken6 import VoidPtr

from deskpet.animation.rig import load_library


_MODES = ("opaque", "mask", "blend", "shadow", "light", "wall", "floor", "frame")
_Color = ct.c_float * 4


class _Material(ct.Structure):
    _fields_ = [
        ("pixels", ct.c_void_p), ("width", ct.c_int), ("height", ct.c_int),
        ("stride", ct.c_int), ("mode", ct.c_int), ("cutoff", ct.c_float), ("tint", _Color),
        ("far_scale", ct.c_float),
    ]


@lru_cache(maxsize=1)
def _project_mesh():
    project = getattr(load_library(), "room_project", None)
    if project is None:
        raise ValueError("家具绘图库版本过旧，请更新完整程序")
    project.argtypes = [ct.c_char_p, ct.c_void_p, ct.c_int, ct.c_int] + [ct.c_double]*12
    project.restype = None
    return project


def project(vertices, direction, model_w, model_d, x, y, z, center, half_cols,
            depth, unit, near, far_scale, span):
    raw = bytes(vertices)
    if len(raw) % 20 or len(raw) > 128 * 1024 * 1024:
        raise ValueError("家具顶点数据无效")
    output = ct.create_string_buffer(len(raw))
    _project_mesh()(raw, output, len(raw)//20, direction, model_w, model_d, x, y, z,
                    center, half_cols, depth, unit, near, far_scale, span)
    return output.raw


@lru_cache(maxsize=2)
def _draw_mesh(clipped=False):
    lib = load_library()
    mesh = getattr(lib, "room_draw_region" if clipped else "room_draw", None)
    if mesh is None:
        raise ValueError("家具绘图库版本过旧，请更新完整程序")
    i, ptr = ct.c_int, ct.c_void_p
    args = [i, i, ptr, ptr, ptr, ptr, i, ct.c_char_p, i, ct.c_char_p, i, ct.POINTER(_Material)]
    mesh.argtypes = args + ([i]*4 if clipped else [])
    mesh.restype = i
    return mesh


def draw(width, height, batches, *, far_scale=.60, foreground=0, background=None, clip=None):
    """Draw sorted XYZUV batches; t=0 is near. Return RGBA, byte depth and uint16 item IDs."""
    count = width * height
    if not (0 < width <= 16384 and 0 < height <= 16384 and count <= 16_777_216):
        raise ValueError("房间画布尺寸无效")
    if not 0 < far_scale <= 1:
        raise ValueError("房间透视比例无效")
    if background is None:
        image = QImage(width, height, QImage.Format_RGBA8888_Premultiplied)
        image.fill(Qt.transparent)
        depth = bytearray([255]) * count
        pick = bytearray(2 * count)
    else:
        base, depths, ids = background
        if (base.width() != width or base.height() != height or len(depths) != count
                or len(ids) != count*2 or base.format() != QImage.Format_RGBA8888_Premultiplied):
            raise ValueError("房间背景尺寸或格式无效")
        image, depth, pick = base.copy(), depths.copy(), ids.copy()
    if image.isNull():
        raise MemoryError("无法创建房间画布")
    bounds = ()
    if clip is not None:
        clip = clip.intersected(image.rect())
        if clip.isEmpty():
            return image, depth, pick
        bounds = (clip.left(), clip.top(), clip.right()+1, clip.bottom()+1)
        # Replay the original draw order here, including glass, light and shadow.
        # Clearing all three channels avoids double-blending translucent details.
        pixels = image.bits()
        row = bytes(4*clip.width())
        far = bytes([255])*clip.width()
        empty = bytes(2*clip.width())
        for y in range(bounds[1], bounds[3]):
            a, b = y*width+bounds[0], y*width+bounds[2]
            pixels[a*4:b*4], depth[a:b], pick[a*2:b*2] = row, far, empty
    z = array("f", [math.inf]) * count
    dst = int(VoidPtr(image.bits()))
    depths = ct.c_ubyte.from_buffer(depth)
    ids = ct.c_ubyte.from_buffer(pick)
    mesh = _draw_mesh(bool(bounds))
    if foreground:
        # Draw the dragged model last, even when it would be completely hidden.
        batches = sorted(batches, key=lambda batch: batch[3] == foreground)
    for vertices, indices, texture, item, mode, cutoff, tint in batches:
        if foreground and item == foreground:
            z = array("f", [math.inf]) * count
            foreground = 0
        if (not isinstance(vertices, bytes) or not isinstance(indices, bytes)
                or len(vertices) % 20 or len(indices) % 12
                or max(len(vertices), len(indices)) > 128 * 1024 * 1024
                or not 0 <= item <= 65535 or len(tint) != 4
                or not all(0 <= x <= 1 for x in (*tint, cutoff))):
            raise ValueError("家具网格或材质无效")
        if texture.format() != QImage.Format_RGBA8888:
            texture = texture.convertToFormat(QImage.Format_RGBA8888)
        if texture.isNull():
            raise ValueError("家具贴图为空")
        material = _Material(int(VoidPtr(texture.constBits())), texture.width(), texture.height(),
                             texture.bytesPerLine(), _MODES.index(mode), cutoff, _Color(*tint), far_scale)
        if not mesh(width, height, dst, z.buffer_info()[0], ct.byref(depths), ct.byref(ids), item,
                    vertices, len(vertices) // 20, indices, len(indices) // 4, ct.byref(material), *bounds):
            raise ValueError("家具三角形引用了不存在的顶点")
    return image, depth, pick


@lru_cache(maxsize=1)
def _outline():
    fn = load_library().room_outline
    i, ptr = ct.c_int, ct.c_void_p
    fn.argtypes = [i, i, ptr, i, i, ptr, ct.c_float]
    fn.restype = None
    return fn


def outline(ids, size, rect, item, scale):
    """Draw a transparent overlay for one visible item, leaving the hit map intact."""
    if (len(ids) != size.width()*size.height()*2 or rect.isEmpty()
            or not QRect(0, 0, size.width(), size.height()).contains(rect)
            or not 1 <= item <= 65535 or not math.isfinite(scale) or scale <= 0):
        raise ValueError("家具轮廓区域无效")
    image = QImage(rect.size(), QImage.Format_RGBA8888_Premultiplied)
    if image.isNull():
        raise MemoryError("无法创建家具轮廓")
    offset = (rect.y()*size.width()+rect.x())*2
    source = ct.c_ushort.from_buffer(ids, offset)
    _outline()(rect.width(), rect.height(), ct.byref(source), size.width(), item,
               int(VoidPtr(image.bits())), scale)
    return image


@lru_cache(maxsize=1)
def _depth_mask():
    fn = load_library().room_occluded
    i, ptr, d = ct.c_int, ct.c_void_p, ct.c_double
    fn.argtypes = [ptr, i, i, i, d, d, d, d, ptr, i, i, i]
    fn.restype = i
    return fn


def check_backend():
    """Verify the bundled native APIs even when no optional room is installed."""
    _project_mesh()
    _draw_mesh()
    _draw_mesh(True)
    _outline()
    _depth_mask()


def occluded(depth: bytearray, width: int, height: int, rect: QRectF,
             target: QRect, fraction: float) -> QRegion:
    """Return the part of a pet window hidden by nearer room objects, in local coordinates."""
    if width <= 0 or height <= 0 or len(depth) != width * height:
        raise ValueError("房间深度图尺寸无效")
    area = QRectF(rect)
    overlap = target.intersected(area.toAlignedRect())
    if area.isEmpty() or overlap.isEmpty() or fraction <= 0:
        return QRegion()
    # A one-step bias prevents the carpet under the feet from hiding the soles.
    limit = math.ceil(255 * min(1., fraction) - 1)
    dx, dy = width / area.width(), height / area.height()
    x0 = (overlap.left() + .5 - area.left()) * dx
    y0 = (overlap.top() + .5 - area.top()) * dy
    mask = QImage(overlap.size(), QImage.Format_MonoLSB)
    if mask.isNull():
        raise MemoryError("无法创建家具遮挡区域")
    mask.setColorTable([0xffffffff, 0xff000000])
    mask.fill(0)
    src = ct.c_ubyte.from_buffer(depth)
    if not _depth_mask()(ct.byref(src), width, height, limit, x0, y0, dx, dy,
                         int(VoidPtr(mask.bits())), mask.bytesPerLine(), mask.width(), mask.height()):
        return QRegion()
    return QRegion(QBitmap.fromImage(mask)).translated(overlap.topLeft() - target.topLeft())
