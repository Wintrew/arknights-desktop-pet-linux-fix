"""Solid footprints in unprojected room cells, independent of the walkable tops."""
from dataclasses import dataclass
from functools import lru_cache
import math
import struct

from . import scene, store


@dataclass(frozen=True)
class Block:
    index: int
    x0: float
    x1: float
    z0: float
    z1: float
    height: float


def _extent(values):
    """Discard isolated tips on dense meshes, but keep thin vertical panels solid."""
    values = sorted(values)
    trim = len(values)//100
    lo, hi = values[0], values[-1]
    if trim and values[trim]-lo > .3:
        lo = values[trim]
    if trim and hi-values[-1-trim] > .3:
        hi = values[-1-trim]
    pad = max(0., (.12-(hi-lo))/2)
    return lo-pad, hi+pad


@lru_cache(maxsize=256)
def _local(pack, fid):
    data, blob = scene._pack(pack)
    meta = data["furniture"][fid]
    if meta["location"] != "FLOOR" or meta["type"] in ("CARPET", "FLOOR"):
        return None
    # A translucent divider can consist entirely of glass. On ordinary
    # furniture ignore blended overlays when solid geometry is available.
    modes = ("opaque", "mask")
    if not any(p[4] in modes for p in meta["parts"]):
        modes = ("blend",)
    points = []
    height = 0.
    for start, count, size, _, mode, *_ in meta["parts"]:
        if mode not in modes:
            continue
        end = start + count*scene._VERTEX.size
        verts = [v[:3] for v in scene._VERTEX.iter_unpack(memoryview(blob)[start:end])]
        used = set()
        for a, b, c in struct.iter_unpack("<3I", memoryview(blob)[end:end+size*4]):
            top = max(verts[a][1], verts[b][1], verts[c][1])
            height = max(height, top)
            # Floor trim and flat decals do not block feet. Use only the lower
            # structure for bounds, so a projecting canopy leaves a passage.
            if top > .18:
                used.update((a, b, c))
        points.extend(verts[i] for i in used if verts[i][1] <= 2.65)
    if not points or not math.isfinite(height):
        return None
    return (meta["width"], meta["depth"], *_extent(x for x, _, _ in points),
            *_extent(z for _, _, z in points), height)


def build(layout, supports) -> tuple[Block, ...]:
    """One rectangle per physical object. Keep gaps outside the actual mesh open."""
    if not isinstance(layout, dict) or not isinstance(layout.get("items"), list):
        return ()
    tops = {s.index: s for s in supports}
    result = []
    for index, item in enumerate(layout["items"]):
        try:
            local = _local(item["pack"], item["id"])
            top = tops.get(index)
            if not local:
                # Suspended seats are usable at body height, unlike ceiling trim.
                if (top and top.kind in ("chair", "sofa") and top.height <= 2.65
                        and scene._metadata(item)["location"] == "CEILING"):
                    result.append(Block(index, top.x0, top.x1, top.z0, top.z1, top.height))
                continue
            w, d, x0, x1, z0, z1, height = local
            for _ in range(item["dir"] % 4):
                x0, x1, z0, z1 = d-z1, d-z0, x0, x1
                w, d = d, w
            x0, x1 = x0+item["x"], x1+item["x"]
            z0, z1 = z0+item["y"], z1+item["y"]
            if top and top.can_land:
                x0, x1 = min(x0, top.x0), max(x1, top.x1)
                z0, z1 = min(z0, top.z0), max(z1, top.z1)
                height = top.height
            result.append(Block(index, x0, x1, z0, z1, height))
        except (store.RoomError, KeyError, ValueError, TypeError, IndexError, struct.error):
            continue
    return tuple(result)
