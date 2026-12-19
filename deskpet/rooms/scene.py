"""Geometry, editing and projection shared by the room picker and desktop."""
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import json
import math
import struct
from zipfile import BadZipFile, ZipFile

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QBitmap, QColor, QImage, QPainter, QRegion

from . import placement, store, raster
from .placement import CEILING, HEIGHT, WALL, footprint as _footprint


# Floor depth as a fraction of the projected room width. The vanishing point
# sits SPAN / (1 - FAR_SCALE) room widths above the front floor line.
REFERENCE = 1707
VIEWS = (
    ("均衡", .68, .091),
    ("浅景", .76, .0672),
    ("低视角", .68, .0704),
    ("深景", .58, .1197),
    ("微俯视", .65, .114),
    ("初版", .60, .28*912/REFERENCE),
)
FAR_SCALE, SPAN = VIEWS[0][1:]
NEAR = .93
_VERTEX = struct.Struct("<5f")
_ERRORS = (OSError, BadZipFile, ValueError, TypeError, IndexError, KeyError, struct.error, OverflowError)


@lru_cache(maxsize=16)
def _read(path, digest):
    with ZipFile(path) as z:
        return json.loads(z.read("room.json")), z.read("geometry.bin")


def _pack(tid):
    if not store.installed(tid):
        raise store.RoomError(f"请先安装主题「{store.catalog()[tid]['name']}」")
    try:
        return _read(store.pack_path(tid), store.catalog()[tid]["sha256"])
    except _ERRORS as error:
        raise store.RoomError(f"无法打开房间资源包：{error}") from error


@lru_cache(maxsize=32)
def _texture(path, key):
    with ZipFile(path) as archive:
        image = QImage.fromData(archive.read(key), "WEBP")
    if image.isNull():
        raise store.RoomError("无法读取家具贴图")
    return image.convertToFormat(QImage.Format_RGBA8888)


def default_layout(theme_id):
    return {"theme": theme_id, "items": deepcopy(_pack(theme_id)[0]["layout"])}


def furniture(theme_id):
    return _pack(theme_id)[0]["furniture"]


def _metadata(item, inventory=None):
    try:
        pack = item["pack"]
        if inventory is None:
            return furniture(pack)[item["id"]]
        if pack not in inventory:
            inventory[pack] = furniture(pack)
        return inventory[pack][item["id"]]
    except KeyError as error:
        raise store.RoomError("方案引用了未知家具") from error


def _dimensions(layout):
    theme = store.catalog()[layout["theme"]]
    return theme["width"], theme["depth"]


def _occupied(layout, skip=None):
    # Check each pack once per edit, even for a room full of repeated pieces.
    inventory = {}
    for index, item in enumerate(layout["items"]):
        if index != skip:
            meta = _metadata(item, inventory)
            box = placement.volume(meta, item["dir"], item["x"], item["y"])
            if box is not None:
                yield box


def validate_placement(layout):
    """Allow old drafts to be opened for repair, but check before saving or applying."""
    occupied = []
    for box in _occupied(layout):
        if reason := box.conflict(occupied):
            raise store.RoomError(reason)
        occupied.append(box)


def _clamp(value, limit):
    return max(0, min(round(value), limit))


def _set(layout, index, x, y, meta, *, preview=False, occupied=None):
    item = layout["items"][index]
    xmax, ymax = placement.limits(meta, item["dir"], _dimensions(layout))
    if min(xmax, ymax) < 0:
        raise store.RoomError("家具超出房间范围")
    x, y = _clamp(x, xmax), _clamp(y, ymax)
    reason = ""
    if len(layout["items"]) > 1:
        if occupied is None:
            occupied = _occupied(layout, skip=index)
        reason = placement.volume(meta, item["dir"], x, y).conflict(occupied)
        if reason and not preview:
            raise store.RoomError(reason)
    item.update(x=x, y=y)
    return reason


def _scale(z, depth, far_scale=FAR_SCALE):
    return 1 / (1 + (1-z/depth)*(1/far_scale-1))


def _distance(scale, far_scale=FAR_SCALE):
    return (1-scale)/(1-far_scale)


def _drag_position(layout, index, dx, dy, width, *, far_scale=FAR_SCALE, span=SPAN,
                   meta=None, occupied=None):
    """Unproject a mouse delta at the centre of the selected footprint."""
    if meta is None:
        result = deepcopy(layout)
        meta = _metadata(result["items"][index])
    else:
        # Other items in a drag snapshot are immutable until the mouse is released.
        result = dict(layout, items=layout["items"].copy())
        result["items"][index] = result["items"][index].copy()
    item = result["items"][index]
    location = meta["location"]
    if location == "NONE" or not (dx or dy):
        return result, ""
    across, depth = _dimensions(layout)
    unit = width * NEAR / across
    w, d = _footprint(meta, item["dir"])
    if location in WALL:
        x = item["x"] + dx/(far_scale*unit)
        y = item["y"] - dy/(far_scale*unit)
    else:
        old = _scale(item["y"]+d/2, depth, far_scale)
        # Hanging pieces move along the projected ceiling, not the floor.
        height = HEIGHT-meta["height"]/2 if location in CEILING else 0
        projected = width*span-(1-far_scale)*height*unit
        # At the horizon every depth of this plane projects to the same row.
        delta = dy/projected if abs(projected) > 1.e-6 else 0.
        t = min(1., max(0., _distance(old, far_scale)-delta))
        scale = 1-(1-far_scale)*t
        y = depth*(1-(1/scale-1)/(1/far_scale-1))-d/2
        offset = item["x"] + w/2 - across/2
        x = (offset*old + dx/unit)/scale + across/2 - w/2
    reason = _set(result, index, x, y, meta, preview=True, occupied=occupied)
    return result, reason


def move(layout, index, dx, dy, width, *, far_scale=FAR_SCALE, span=SPAN):
    result, reason = _drag_position(layout, index, dx, dy, width, far_scale=far_scale, span=span)
    if reason:
        raise store.RoomError(reason)
    return result


def rotate(layout, index):
    result = deepcopy(layout)
    item = result["items"][index]
    meta = _metadata(item)
    if not meta["rotate"] or meta["location"] in (*WALL, "NONE"):
        return result
    w, d = _footprint(meta, item["dir"])
    item["dir"] = (item["dir"]+1) % 4
    _set(result, index, item["x"]+(w-d)//2, item["y"]+(d-w)//2, meta)
    return result


def nudge(layout, index, dx, dy):
    """Move one grid cell, including fully occluded objects selected by name."""
    result = deepcopy(layout)
    item = result["items"][index]
    meta = _metadata(item)
    if meta["location"] != "NONE":
        _set(result, index, item["x"]+dx, item["y"]+(-dy if meta["location"] in WALL else dy), meta)
    return result


def add(layout, theme_id, fid):
    result = deepcopy(layout)
    if _dimensions(layout) != _dimensions({"theme": theme_id}):
        raise store.RoomError("宿舍与会客室的家具尺寸不同")
    item = dict(pack=theme_id, id=fid, x=0, y=0, dir=0)
    meta = _metadata(item)
    if meta["location"] == "NONE":
        result["items"] = [other for other in result["items"] if _metadata(other)["type"] != meta["type"]]
    if len(result["items"]) >= 128:
        raise store.RoomError("每间房最多布置 128 件家具")
    if meta["location"] != "NONE":
        item.update(placement.free_position(meta, _dimensions(layout), tuple(_occupied(layout))))
    result["items"].append(item)
    return result


@dataclass
class Frame:
    image: QImage
    depth: bytearray
    ids: bytearray
    near: float
    blocked_index: int = -1
    projection: tuple | None = None

    def pick(self, x, y):
        if not (0 <= x < self.image.width() and 0 <= y < self.image.height()):
            return -1
        return struct.unpack_from("<H", self.ids, 2*(int(y)*self.image.width()+int(x)))[0]-1

    def bounds(self, index):
        if not 0 <= index < 128:
            return QRect()
        # Room layouts are capped at 128 items. Only search the low bytes of
        # uint16 IDs, keeping all row scans out of the Python pixel loop.
        width = self.image.width()
        data = self.ids[::2]
        key = index + 1
        first = data.find(key)
        if first < 0:
            return QRect()
        top, bottom = first // width, data.rfind(key) // width
        left, right = width, -1
        for start in range(top*width, (bottom+1)*width, width):
            x = data.find(key, start, start+width)
            if x >= 0:
                left = min(left, x-start)
                right = max(right, data.rfind(key, start, start+width)-start)
        return QRect(left, top, right-left+1, bottom-top+1)


def paint_selection(painter, frame, index, target):
    """Share the same silhouette in the library and on the transparent desktop layer."""
    if index < 0 or target.isEmpty():
        return
    sx = target.width()/frame.image.width()
    sy = target.height()/frame.image.height()
    # The ID buffer is immutable for a rendered frame. A pan or a repaint can
    # reuse the last glow. A new layout, selection or zoom needs a fresh one.
    cached = getattr(frame, "_glow", None)
    if not cached or cached[:2] != (index, sx):
        bounds = frame.bounds(index)
        if bounds.isEmpty():
            return
        pad = math.ceil(14/sx)
        crop = bounds.adjusted(-pad, -pad, pad, pad).intersected(frame.image.rect())
        glow = raster.outline(frame.ids, frame.image.size(), crop, index+1, sx)
        if frame.blocked_index == index:
            # Tint the halo only. Preserve the native falloff and the furniture's colour.
            tint = QPainter(glow)
            tint.setCompositionMode(QPainter.CompositionMode_SourceIn)
            tint.fillRect(glow.rect(), QColor("#ff3838"))
            tint.end()
        cached = frame._glow = (index, sx, crop, glow)
    _, _, crop, glow = cached
    rect = QRectF(target.x()+crop.x()*sx, target.y()+crop.y()*sy, crop.width()*sx, crop.height()*sy)
    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.drawImage(rect, glow)
    painter.restore()


def _vertices(raw, item, meta, across, depth, width, near, far_scale, span):
    location = meta["location"]
    if location in WALL:
        y, z = item["y"], 0
    else:
        y, z = (HEIGHT if location in CEILING else 0), item["y"]
    return raster.project(raw, item["dir"], meta.get("width", 0), meta.get("depth", 0),
                          item["x"], y, z, width*.5, across*.5, depth, width*NEAR/across,
                          near, far_scale, span)


def _model_batches(i, item, meta, parts, blob, path, projection, surfaces=None):
    for start, count, size, texture, mode, tint, cutoff in parts:
        end = start + count*_VERTEX.size
        vertices = _vertices(memoryview(blob)[start:end], item, meta, *projection)
        indices = blob[end:end+size*4]
        tex_path = path
        if surfaces:
            slot = "FLOOR" if mode == "floor" else "WALLPAPER"
            if slot in surfaces:
                tex_path, texture = surfaces[slot]
        yield vertices, indices, _texture(tex_path, texture), i, mode, cutoff, tint


def _order(batch):
    # Preserve the original layout order even when a moving item is reinserted.
    return {"shadow": 1, "blend": 2, "light": 3}.get(batch[4], 0), batch[3]


def _batches(layout, projection, skip=None, frame=True):
    theme = layout["theme"]
    packs = {tid: _pack(tid) for tid in {theme, *(i["pack"] for i in layout["items"])}}
    inventory = {tid: data["furniture"] for tid, (data, _) in packs.items()}
    paths = {tid: store.pack_path(tid) for tid in packs}
    surfaces = {}
    batches = []
    for i, item in enumerate(layout["items"], 1):
        if i-1 == skip:
            continue
        meta = _metadata(item, inventory)
        tid = item["pack"]
        if meta["location"] == "NONE":
            surfaces[meta["type"]] = (paths[tid], meta["texture"])
        else:
            batches.extend(_model_batches(i, item, meta, meta["parts"], packs[tid][1], paths[tid], projection))
    shell, blob = packs[theme]
    batches.extend(_model_batches(0, dict(x=0, y=0, dir=0), {"location": "ROOM"}, shell["shell"],
                                  blob, paths[theme], projection, surfaces))
    if not frame:
        # 房间外圈的黑框是外壳装饰件，桌面模式下跳过它，露出后面的墙和天花板。
        batches = [batch for batch in batches if batch[4] != "frame"]
    return sorted(batches, key=_order)


def _coverage(batches):
    """Include parts such as cast shadows and glows that do not appear in the ID buffer."""
    rect = QRect()
    for vertices, *_ in batches:
        if vertices:
            values = memoryview(vertices).cast("f")
            x, y = values[::5], values[1::5]
            left, top = math.floor(min(x))-1, math.floor(min(y))-1
            rect |= QRect(left, top, math.ceil(max(x))-left+1, math.ceil(max(y))-top+1)
    return rect


def _render(layout, width, far_scale, span, foreground, drag, frame=True):
    if not 0 < far_scale < 1 or not 0 < span < 1:
        raise ValueError("房间透视参数无效")
    across, depth = _dimensions(layout)
    # At a low horizon the front rim can sit higher than the back rim.
    rim = 11*NEAR/across
    near = math.ceil(width * (max(rim, span+rim*far_scale) + .005))
    height = math.ceil(near + width*(NEAR/across+.005))
    projection = across, depth, width, near, far_scale, span*width
    if drag is not None:
        return drag.render_frame(layout, projection, height, foreground)
    batches = _batches(layout, projection, frame=frame)
    return Frame(*raster.draw(width, height, batches, far_scale=far_scale, foreground=foreground+1),
                 near, foreground, projection)


def render(layout, width=1200, *, far_scale=FAR_SCALE, span=SPAN, foreground=-1, drag=None, frame=True):
    try:
        return _render(layout, int(width), far_scale, span, foreground, drag, frame)
    except _ERRORS as error:
        raise store.RoomError(f"无法绘制当前房间：{error}") from error


def opaque_region(image, size):
    """把一帧房间的非透明像素换算成逻辑坐标下的遮罩区域。

    房间外沿留有透明边距，叠在桌面上的浮层若整块参与合成，缺少
    合成器时这些边距会显示成黑色，并挡住下面的窗口和干员。
    """
    if image is None or image.isNull() or size.isEmpty():
        return QRegion()
    mask = image.createAlphaMask(Qt.ThresholdDither)
    if mask.size() != size:
        mask = mask.scaled(size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    # 黑像素表示保留，白像素表示透明。
    mask.setColorTable([0xffffffff, 0xff000000])
    return QRegion(QBitmap.fromImage(mask))


class Drag:
    """Show a blocked candidate without replacing the last valid layout or its frame."""

    def __init__(self, layout, frame, index):
        self.origin = self.layout = layout
        self.frame = self.valid_frame = frame
        self.index = index
        self.blocked = None
        self.projection = self.occupied = None

    def _parts(self, item, projection):
        return _model_batches(self.index+1, item, self.meta, self.meta["parts"],
                              self.blob, self.path, projection)

    def _visible(self, clip):
        return [batch for bounds, batch in self.static if clip.intersects(bounds)]

    def render_frame(self, layout, projection, height, foreground):
        # Keep the stationary room only for this gesture. A release drops its
        # textures and buffers; layout history contains no rendered frames.
        _, _, width, near, far_scale, _ = projection
        item = layout["items"][self.index]
        if self.projection != projection:
            static = _batches(layout, projection, self.index)
            self.static = [(_coverage([batch]), batch) for batch in static]
            self.blob = _pack(item["pack"])[1]
            self.path = store.pack_path(item["pack"])
            base = self.valid_frame
            if base.projection == projection and base.blocked_index < 0:
                # Erase the old model, including parts missing from the hit map
                # (e.g. shadows), and keep the rest of the current picture.
                old = _coverage(self._parts(self.layout["items"][self.index], projection))
                self.background = raster.draw(width, height, self._visible(old), far_scale=far_scale,
                                              background=(base.image, base.depth, base.ids), clip=old)
            else:
                # Desktop edits may use a smaller canvas than the live room.
                self.background = raster.draw(width, height, static, far_scale=far_scale)
            self.projection = projection
        moving = list(self._parts(item, projection))
        if foreground >= 0:
            # A blocked piece is always in front, even when fully covered.
            batches, clip = sorted(moving, key=_order), None
        else:
            clip = _coverage(moving)
            batches = sorted(self._visible(clip)+moving, key=_order)
        return Frame(*raster.draw(width, height, batches, far_scale=far_scale,
                                  background=self.background, clip=clip), near, foreground, projection)

    def update(self, dx, dy, width, render_width, **projection):
        if self.occupied is None:
            self.meta = _metadata(self.origin["items"][self.index])
            self.occupied = tuple(_occupied(self.origin, self.index))
        draft, reason = _drag_position(self.origin, self.index, dx, dy, width, meta=self.meta,
                                       occupied=self.occupied, **projection)
        if reason:
            if draft != self.blocked:
                self.frame = render(draft, width=render_width, foreground=self.index, drag=self, **projection)
                self.blocked = draft
        else:
            if draft != self.layout:
                self.valid_frame = render(draft, width=render_width, drag=self, **projection)
                self.layout = draft
            self.finish()
        return reason

    def finish(self):
        self.frame = self.valid_frame
        self.blocked = None
