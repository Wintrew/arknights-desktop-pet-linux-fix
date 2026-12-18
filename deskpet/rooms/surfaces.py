"""Walkable furniture tops in the room's unprojected grid coordinates."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import math
from statistics import median
import struct

from . import scene, store


@dataclass(frozen=True)
class Surface:
    index: int
    name: str
    kind: str
    x0: float
    x1: float
    z0: float
    z1: float
    height: float
    can_land: bool = True


# Sample a tenth of a game grid cell. A narrow rail or shelf edge cannot
# support both feet even when the rail runs the full length of a sofa.
_RES = 10
_MIN_SIDE = 7


def _sample(grid, a, b, c):
    """Top-down depth test. Steep faces occlude the furniture beneath them."""
    x, y, z = a
    dx, dy, dz = b[0]-x, b[1]-y, b[2]-z
    ex, ey, ez = c[0]-x, c[1]-y, c[2]-z
    det = dx*ez-ex*dz
    if abs(det) < 1e-8:
        return
    flat = (dy*ez-ey*dz)**2 + (dx*ey-ex*dy)**2 <= (.24*det)**2
    left = max(0, math.floor(min(x, b[0], c[0])*_RES))
    right = min(len(grid[0]), math.ceil(max(x, b[0], c[0])*_RES))
    back = max(0, math.floor(min(z, b[2], c[2])*_RES))
    front = min(len(grid), math.ceil(max(z, b[2], c[2])*_RES))
    for j in range(back, front):
        row = grid[j]
        v = (j+.5)/_RES-z
        for i in range(left, right):
            u = (i+.5)/_RES-x
            s, t = (u*ez-v*ex)/det, (v*dx-u*dz)/det
            if s >= -1e-7 and t >= -1e-7 and s+t <= 1.0000001:
                h = y+s*dy+t*ey
                if h > abs(row[i]):
                    row[i] = h if flat else -h


def _rectangle(grid, bed, tolerance=.10, min_side=_MIN_SIDE):
    """Find the largest exposed rectangle at one elevation, excluding holes."""
    layers = Counter(round(h*_RES) for row in grid for h in row if h >= (.15 if bed else .25))
    best, bounds = 0, None
    for rank, (level, count) in enumerate(layers.most_common()):
        if count < min_side**2 // 2:
            break
        cushion = bed and rank == 0
        y = level/_RES
        if cushion:
            y = median(h for row in grid for h in row if round(h*_RES) == level)
        heights = [0]*(len(grid[0])+1)
        for j, row in enumerate(grid, 1):
            # A small raised pillow still belongs to a mattress. Ignore
            # single-sample seams between adjacent cushions.
            inside = [0. < h and abs(h-y) < tolerance or cushion and y-.01 < abs(h) < y+.4 for h in row]
            for i, supported in enumerate(inside):
                if supported or (0 < i < len(row)-1 and inside[i-1] and inside[i+1]):
                    heights[i] += 1
                else:
                    heights[i] = 0
            # Each bar records how many rows of this level are continuous.
            stack = []
            for i, height in enumerate(heights):
                start = i
                while stack and stack[-1][1] > height:
                    start, depth = stack.pop()
                    area = (i-start)*depth
                    if area > best and min(i-start, depth) >= min_side:
                        best, bounds = area, (start, i, j-depth, j)
                if height and (not stack or stack[-1][1] < height):
                    stack.append((start, height))
    if bounds:
        x0, x1, z0, z1 = bounds
        h = median(h for row in grid[z0:z1] for h in row[x0:x1] if h > 0)
        return x0/_RES, x1/_RES, z0/_RES, z1/_RES, h


@lru_cache(maxsize=256)
def _local(pack, fid):
    """Catalogued models are immutable. Moving an item only changes its transform."""
    data, blob = scene._pack(pack)
    meta = data["furniture"][fid]
    category = meta["type"]
    if category not in ("BEDDING", "SEATING", "TABLE", "CABINET"):
        return None
    name = meta["name"]
    kind = "other"
    if category == "BEDDING":
        kind = "bed"
    elif category == "SEATING":
        sofa = "沙发" in name or "sofa" in fid.lower() or "couch" in fid.lower()
        kind = "sofa" if sofa else "chair"
    suspended = category == "SEATING" and meta["location"] == "CEILING"
    wall = category == "SEATING" and meta["location"] == "WALL"
    if meta["location"] != "FLOOR" and not suspended and not wall:
        return None
    w, d = meta["width"], meta["depth"]
    parts = []
    for start, count, size, _, mode, *_ in meta["parts"]:
        if mode not in ("opaque", "mask"):
            continue
        end = start + count*scene._VERTEX.size
        verts = [v[:3] for v in scene._VERTEX.iter_unpack(memoryview(blob)[start:end])]
        if suspended:
            # Ceiling meshes use the ceiling as their local origin, just as in scene._vertices.
            verts = [(x, y+10, z) for x, y, z in verts]
        parts.append((verts, memoryview(blob)[end:end+size*4]))
    # Some seats (e.g. the carved round stool) have a mesh pivot outside
    # their nominal footprint. Keep that offset through rotation and edits.
    offset = 0
    if kind == "chair":
        offset = math.floor(min((v[0] for verts, _ in parts for v in verts), default=0))
        offset = min(0, offset)
    grid = [[0.]*((w-offset)*_RES) for _ in range(d*_RES)]
    # Tall chairs can include a window, cabin roof or other overhead trim.
    # Allow raised seating on stepped platforms (up to 4.1 cells).
    ceiling = 3.5 if kind == "bed" or suspended else 4.2 if kind == "chair" else math.inf
    for verts, indices in parts:
        if offset:
            verts = [(x-offset, y, z) for x, y, z in verts]
        for a, b, c in struct.iter_unpack("<3I", indices):
            if min(verts[a][1], verts[b][1], verts[c][1]) > ceiling:
                continue
            _sample(grid, verts[a], verts[b], verts[c])
    rect = None if suspended else _rectangle(grid, kind == "bed")
    can_land = rect is not None
    if category == "SEATING" and not rect:
        # Curved or hanging seats can support a resting body. Only flat,
        # fixed surfaces qualify as jump targets.
        rect = _rectangle([[abs(h) for h in row] for row in grid], False, tolerance=.32,
                          min_side=5 if kind == "chair" else _MIN_SIDE)
    if rect:
        x0, x1, z0, z1, y = rect
        return name, kind, w, d, (x0+offset, x1+offset, z0, z1, y), can_land, wall


def build(layout) -> tuple[Surface, ...]:
    """Return one contact area per usable item, retaining the original item indices."""
    if not isinstance(layout, dict) or not isinstance(layout.get("items"), list):
        return ()
    result = []
    for index, item in enumerate(layout["items"]):
        try:
            local = _local(item["pack"], item["id"])
            if not local:
                continue
            name, kind, w, d, (x0, x1, z0, z1, height), can_land, wall = local
            # Apply the same quarter turns about the footprint as scene._vertices.
            for _ in range(item["dir"]):
                x0, x1, z0, z1 = d-z1, d-z0, x0, x1
                w, d = d, w
            x, z = item["x"], item["y"]
            if wall:
                # A folding bench moves vertically along the back wall.
                height += z
                z = 0
                if height > 4.2:
                    continue
            if kind == "chair" and layout.get("theme") and (x0 < 0 or z0 < 0 or x1 > w or z1 > d):
                # A displaced mesh can be moved outside the reachable room.
                across, depth = scene._dimensions(layout)
                if not (0 <= x+x0 < x+x1 <= across and 0 <= z+z0 < z+z1 <= depth):
                    continue
            result.append(Surface(index, name, kind, x+x0, x+x1, z+z0, z+z1, height, can_land))
        except (store.RoomError, KeyError, ValueError, TypeError, IndexError, struct.error):
            # A missing optional pack must not disable manual movement.
            continue
    return tuple(result)
