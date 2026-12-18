"""Movement of a small foot contact patch in the horizontal plane of a room."""
from heapq import heappop, heappush
from math import ceil

from .obstacles import Block


RADIUS = .28
_EPS = 1e-6


def _inside(a, x, b):
    return a+_EPS < x < b-_EPS


def _contains(rect, x, z):
    return _inside(rect.x0, x, rect.x1) and _inside(rect.z0, z, rect.z1)


def _clip(start, end, lo, hi):
    if start <= lo+_EPS and end > lo:
        return lo
    if start >= hi-_EPS and end < hi:
        return hi
    return end


class FloorPlan:
    def __init__(self, blocks, columns, rows):
        self.columns = columns
        self.rows = rows
        # Expand once so collision tests operate on the centre of the feet.
        self.walls = tuple(Block(b.index, b.x0-RADIUS, b.x1+RADIUS,
                                b.z0-RADIUS, b.z1+RADIUS, b.height) for b in blocks)

    def move(self, x, z, dx, dz, feet=0., companion=0.):
        """Sweep each axis separately so a diagonal input slides along a face."""
        # Subdivide long diagonal steps so they cannot cut across a thin corner.
        count = max(1, ceil(max(abs(dx), abs(dz))/.14)) if dx and dz else 1
        offsets = (0., companion) if companion else (0.,)
        for _ in range(count):
            nx = x+dx/count
            nz = min(self.rows, max(0., z+dz/count))
            for wall in self.walls:
                if wall.height <= feet+.005 or not _inside(wall.z0, z, wall.z1):
                    continue
                for offset in offsets:
                    nx = _clip(x, nx, wall.x0-offset, wall.x1-offset)
            for wall in self.walls:
                if wall.height <= feet+.005:
                    continue
                if any(_inside(wall.x0, nx+offset, wall.x1) for offset in offsets):
                    nz = _clip(z, nz, wall.z0, wall.z1)
            x, z = nx, nz
        return x, z

    def clear(self, x, z, feet=0.):
        return not any(b.height > feet+.005 and _contains(b, x, z) for b in self.walls)

    def outside(self, x, z, feet, margin):
        """Find a free point after entering, changing the layout or missing a jump."""
        if self.clear(x, z, feet):
            return x, z
        walls = [b for b in self.walls if b.height > feet+.005]
        xs = {x, *(v for b in walls for v in (b.x0, b.x1) if margin <= v <= self.columns-margin)}
        zs = {z, *(v for b in walls for v in (b.z0, b.z1) if 0 <= v <= self.rows)}
        # The nearest free point lies on an exposed edge, possibly at the
        # intersection of two overlapping footprints. Prefer the front on ties.
        best = float("inf")
        result = x, z
        for u in sorted(xs, key=lambda v: abs(x-v)):
            if (x-u)**2 > best:
                break
            for v in sorted(zs, key=lambda v: (abs(z-v), -v)):
                distance = (x-u)**2+(z-v)**2
                if distance >= best:
                    break
                if not any(_contains(b, u, v) for b in walls):
                    best, result = distance, (u, v)
                    break
        return result

    def front_route(self, x, z, margin):
        """Shortest axis-aligned return to the front for bench, flip and pair actions."""
        # Compress the grid to exposed obstacle boundaries. Narrow passages
        # survive without a fixed tile size or quantising the starting point.
        xs = sorted({x, *(v for b in self.walls for v in (b.x0, b.x1)
                          if margin <= v <= self.columns-margin)})
        zs = sorted({z, self.rows, *(v for b in self.walls for v in (b.z0, b.z1)
                                   if 0 <= v <= self.rows)})
        start = xs.index(x), zs.index(z)
        cost = {start: 0.}
        previous = {}
        queue = [(0., 0., start)]
        while queue:
            _, distance, node = heappop(queue)
            if distance > cost[node]:
                continue
            i, j = node
            u, v = xs[i], zs[j]
            if j == len(zs)-1 and self.clear(u, v):
                path = []
                while node != start:
                    a, b = node
                    path.append((xs[a], zs[b]))
                    node = previous[node]
                return path  # The next waypoint is at the end.
            for a, b in ((i, j+1), (i-1, j), (i+1, j), (i, j-1)):
                if not 0 <= a < len(xs) or not 0 <= b < len(zs):
                    continue
                p, q = xs[a], zs[b]
                new = distance+abs(u-p)+abs(v-q)
                if new >= cost.get((a, b), float("inf")):
                    continue
                # Adjacent grid coordinates have no obstacle edges between them.
                # A pet already on a raised surface may walk off that surface.
                if any(_contains(r, (u+p)/2, (v+q)/2) and not _contains(r, x, z)
                       for r in self.walls):
                    continue
                previous[a, b] = node
                cost[a, b] = new
                heappush(queue, (new+self.rows-q, new, (a, b)))
        return None
