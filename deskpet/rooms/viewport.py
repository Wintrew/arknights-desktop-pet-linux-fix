"""A fixed room grid with a moving crop on a narrow work area."""
import json
import math

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QPainter, QRegion
from . import raster, scene, store


MIN_WIDTH = 1200.
# The last rendered room is immutable, so re-entering it should not rasterize
# the whole scene again. Only the camera crop follows the current work area.
_ROOM_CACHE = {}


class Camera:
    """Keep the actor's relative coordinates fixed when panning or changing scale."""

    def __init__(self, area, columns, *, far_scale=scene.FAR_SCALE, span=scene.SPAN):
        self.columns = columns
        self.set_projection(far_scale, span)
        self.u = None
        self._entry_offset = 0.
        self.zoom = 1.
        self.pause = 0.
        self.travel = 0.
        self.resize(area)

    def resize(self, area):
        self.area = area
        self.rest_width = min(max(area.width(), MIN_WIDTH), area.height()*scene.REFERENCE/912.)
        self.travel_width = max(min(area.width(), self.rest_width), self.rest_width*.84)
        self.zoom = max(self.zoom, self.travel_width/self.rest_width)

    def reset(self, area=None):
        """回到未跟随的初始取景，复用缓存的房间时沿用全新房间的行为。"""
        if area is not None:
            self.resize(area)
        self.zoom = 1.
        self.u = None
        self._entry_offset = 0.
        self.pause = 0.
        self.travel = 0.

    @property
    def width(self):
        return self.rest_width*self.zoom

    @property
    def scale(self):
        # Meeting rooms have 46 columns, dormitories have 34.
        return self.width / scene.REFERENCE * (34/self.columns)

    @property
    def span(self):
        return self.width*self._span

    def set_projection(self, far_scale, span):
        self.far_scale, self._span = far_scale, span

    @property
    def projection(self):
        """Use the same lens for full-resolution rendering and editor drags."""
        return dict(far_scale=self.far_scale, span=self._span)

    def advance(self, dt, moving):
        # Brief changes in direction should not start another zoom-in.
        self.pause = .20 if moving else max(0., self.pause-dt)
        target = self.travel_width/self.rest_width if self.pause else 1.
        self.zoom += (target-self.zoom)*(-math.expm1(-dt*(9 if self.pause else 6)))
        if abs(target-self.zoom)*self.rest_width < .25:
            self.zoom = target

    def actor_x(self, fraction):
        plane = scene.NEAR*self.width*(1-(1-self.far_scale)*fraction)
        return self.left+self.width/2+(self.u-.5)*plane

    def follow(self, previous_x, dx, fraction, margin):
        """Return the screen position, maintaining a world-space x even at a zoom limit."""
        w = self.width
        screen = self.area.width()
        center = self.area.x()+screen/2
        plane = scene.NEAR*w*(1-(1-self.far_scale)*fraction)
        if self.u is None:
            self.u = .5 + (previous_x-center)/plane
            # Switching residents should not pull an off-centre operator to the
            # middle of a narrow screen. Resume centred tracking on crossing it.
            self._entry_offset = previous_x-center if w > screen else 0.
        limit = min(.5, margin/plane)
        previous = self.u
        self.u = min(1-limit, max(limit, self.u+dx/plane))
        self.travel = (self.u-previous)*plane
        local = w/2+(self.u-.5)*plane
        if w <= screen:
            self.left = center-w/2
            self._entry_offset = 0.
        else:
            offset = local-w/2
            self._entry_offset = min(max(self._entry_offset, min(0., offset)), max(0., offset))
            self.left = self.area.x() + min(0., max(screen-w, screen/2+self._entry_offset-local))
        return self.left+local


class Room:
    """Rasterize once. Movement only samples the cached colour and depth buffers."""

    def __init__(self, layout, area, density, *, view_name=""):
        self.layout = layout
        self.view_index = next((i for i, view in enumerate(scene.VIEWS) if view[0] == view_name), 0)
        _, far_scale, span = scene.VIEWS[self.view_index]
        self.camera = Camera(area, store.catalog()[layout["theme"]]["width"], far_scale=far_scale, span=span)
        width = min(3072, max(1200, round(self.camera.width*density)))
        self.frame = scene.render(layout, width, frame=False, **self.camera.projection)
        self.rect = QRectF()

    def position(self, base):
        frame = self.frame
        ratio = self.camera.width/frame.image.width()
        self.rect = QRectF(self.camera.left, base-frame.near*ratio,
                           self.camera.width, frame.image.height()*ratio)

    def paint(self, painter, origin):
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(self.rect.translated(-origin), self.frame.image)

    def occluded(self, geometry, fraction):
        # The depth buffer is immutable for a frame. Idle and seated animation
        # can reuse its last mask until the sprite bounds or camera change.
        frame = self.frame
        key = QRectF(self.rect), QRect(geometry), fraction
        cached = getattr(frame, "_occlusion", None)
        if cached is None or cached[0] != key:
            img = frame.image
            region = raster.occluded(frame.depth, img.width(), img.height(), self.rect, geometry, fraction)
            cached = frame._occlusion = (key, region)
        return QRegion(cached[1])


def open_selected(area, density, *, view_name=""):
    layout = store.selected()
    if layout is None:
        return None
    key = (json.dumps(layout, sort_keys=True, ensure_ascii=False), area.size().toTuple(),
           round(density, 3), view_name, scene.render)
    cached = _ROOM_CACHE.get(key)
    if cached is not None:
        # Reuse the rasterized colour and depth buffers, but restore the view
        # the caller asked for: editing or cycling views mutates the instance.
        cached.view_index = next((i for i, view in enumerate(scene.VIEWS) if view[0] == view_name), 0)
        _, far_scale, span = scene.VIEWS[cached.view_index]
        cached.camera.reset(area)
        cached.camera.set_projection(far_scale, span)
        cached.rect = QRectF()
        return cached
    room = Room(layout, area, density, view_name=view_name)
    _ROOM_CACHE.clear()
    _ROOM_CACHE[key] = room
    return room
