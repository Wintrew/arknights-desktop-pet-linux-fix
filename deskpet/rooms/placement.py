"""Furniture occupancy in the original room grid, independent of the camera."""
from dataclasses import dataclass

from .store import RoomError


HEIGHT = 10
WALL = ("WALL", "POSTER")
CEILING = ("CEILING", "CEILINGDECAL")
# A painted surface occupies its own layer. Even a one-cell solid wall lamp
# can protrude into a tall cabinet, so thickness alone cannot identify decals.
_DECALS = ("CARPET", "POSTER", "CEILINGDECAL")


def footprint(meta, direction):
    if meta["location"] in WALL:
        return meta["width"], meta["height"]
    w, d = meta["width"], meta["depth"]
    return (d, w) if direction % 2 else (w, d)


def limits(meta, direction, dimensions):
    width, depth = dimensions
    w, d = footprint(meta, direction)
    return width-w, (HEIGHT if meta["location"] in WALL else depth)-d


@dataclass(frozen=True)
class Volume:
    name: str
    layer: str
    left: int
    right: int
    back: int
    front: int
    bottom: int
    top: int

    def overlaps(self, other):
        # Use half-open intervals so two objects may touch on any face.
        return (self.layer == other.layer
                and self.left < other.right and other.left < self.right
                and self.back < other.front and other.back < self.front
                and self.bottom < other.top and other.bottom < self.top)

    def conflict(self, occupied):
        for other in occupied:
            if self.overlaps(other):
                return f"「{self.name}」与「{other.name}」重叠，请调整位置"
        return ""


def volume(meta, direction, x, y):
    location = meta["location"]
    if location == "NONE":
        return None
    w, d = footprint(meta, direction)
    if location in WALL:
        back, front, bottom, top = 0, meta["depth"], y, y+d
    else:
        back, front = y, y+d
        bottom = HEIGHT-meta["height"] if location in CEILING else 0
        top = bottom+meta["height"]
    layer = location if location in _DECALS else "solid"
    return Volume(meta["name"], layer, x, x+w, back, front, bottom, top)


def free_position(meta, dimensions, occupied):
    """Prefer the default orientation, then try a quarter turn if necessary."""
    directions = (0, 1) if meta["rotate"] and meta["location"] not in WALL else (0,)
    for direction in directions:
        xmax, ymax = limits(meta, direction, dimensions)
        # Squared distance from the centre, with a stable tie break.
        choices = ((x, y) for y in range(ymax+1) for x in range(xmax+1))
        for x, y in sorted(choices, key=lambda p: (2*p[0]-xmax)**2 + (2*p[1]-ymax)**2):
            candidate = volume(meta, direction, x, y)
            if not any(candidate.overlaps(other) for other in occupied):
                return dict(x=x, y=y, dir=direction)
    raise RoomError(f"没有足够的空位放置「{meta['name']}」，请先移开其他家具")
