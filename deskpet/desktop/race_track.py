"""Arc-length coordinates on the outer edge of the available desktop.

The race runs in Qt logical pixels. Points and unit tangents use x + y*j
internally so a quarter turn is a multiplication by +j or -j.
"""
from bisect import bisect_right
import cmath
from dataclasses import dataclass
from itertools import combinations, pairwise
import math


@dataclass(frozen=True, slots=True)
class TrackPoint:
    x: float
    y: float
    angle: float
    screen: int


def _compact(intervals):
    """Collapse empty strips left by different DPI scales, preserving each screen's size."""
    shifts, cuts = {}, []
    end = min(a for a, b in intervals)
    shift = 0.
    for a, b in sorted(intervals):
        if a > end:
            cuts.append(end - shift)
            shift += a - end
        shifts[a] = shift
        end = max(b, end)
    return shifts, cuts


def _work_areas(boxes, margin):
    """Inset exposed edges only. Narrow point contacts get a portal instead of a pinch."""
    # Different taskbar sizes and rounding during DPI conversion can turn a
    # straight into two almost simultaneous 90-degree bends. Keep such outer
    # edges level on the inside of both screens, never in the reserved area.
    def level(values, sign):
        edges = [v*sign for v in values]
        limit = min(edges) + 4*margin
        return sign*max(e for e in edges if e <= limit)

    x0, y0, x1, y1 = (level(coords, sign) for coords, sign in zip(zip(*boxes), (1, 1, -1, -1)))
    boxes = [(max(l, x0), max(t, y0), min(r, x1), min(b, y1)) for l, t, r, b in boxes]
    for l, t, r, b in boxes:
        yield l + margin, t + margin, r - margin, b - margin
    # Connect the inset rectangles along the usable part of each shared seam.
    for a, b in combinations(boxes, 2):
        left, top = max(a[0], b[0]), max(a[1], b[1])
        right, bottom = min(a[2], b[2]), min(a[3], b[3])
        if 0 <= right - left <= 2*margin and bottom - top > 2*margin:
            yield left - margin, top + margin, right + margin, bottom - margin
        if 0 <= bottom - top <= 2*margin and right - left > 2*margin:
            yield left + margin, top - margin, right - margin, bottom + margin


def _outlines(areas):
    """Trace exterior loops of a rectangle union. The grid uses only monitor edges."""
    xs = sorted({x for l, t, r, b in areas for x in (l, r)})
    ys = sorted({y for l, t, r, b in areas for y in (t, b)})
    edges = {}
    for x, right in pairwise(xs):
        for y, bottom in pairwise(ys):
            if not any(l <= x and right <= r and t <= y and bottom <= b for l, t, r, b in areas):
                continue
            # Keep the desktop to the rider's left: on the lower edge we head right.
            cell = (complex(x, bottom), complex(right, bottom), complex(right, y), complex(x, y))
            for a, b in pairwise(cell + cell[:1]):
                if (b, a) in edges:
                    del edges[b, a]
                else:
                    edges[a, b] = None
    outgoing = {}
    for a, b in edges:
        outgoing.setdefault(a, []).append(b)
    while outgoing:
        start = point = next(iter(outgoing))
        path = []
        while True:
            choices = outgoing[point]
            # If two independent loops touch at one vertex, stay on our loop.
            if len(choices) > 1 and path:
                choices.sort(key=lambda q: ((q - point)/(point - path[-1])).imag, reverse=True)
            path.append(point)
            following = choices.pop()
            if not choices:
                del outgoing[point]
            if following == start:
                break
            point = following
        if sum((a.conjugate()*b).imag for a, b in pairwise(path + path[:1])) < 0:
            # Ignore holes, and don't count crossings between aligned screens as turns.
            yield [v for i, v in enumerate(path)
                   if ((path[(i+1) % len(path)] - v)/(v - path[i-1])).imag]


@dataclass(frozen=True, slots=True)
class _Piece:
    start: complex
    tangent: complex
    length: float
    radius: float = 0.  # Signed; negative turns towards the inside of the track.

    def at(self, distance):
        if not self.radius:
            return self.start + self.tangent*distance, self.tangent
        direction = self.tangent * cmath.exp(1j * (distance / self.radius))
        return self.start + 1j*self.radius*(self.tangent - direction), direction

    def cut_distance(self, axis, value):
        # Each line and quarter circle is monotone in x and y.
        a = getattr(self.start, axis)
        b = getattr(self.at(self.length)[0], axis)
        if a == b or not min(a, b) <= value <= max(a, b):
            return None
        if not self.radius:
            return (value - a)/(b - a)*self.length
        lo, hi = 0., self.length
        for _ in range(36):
            middle = (lo + hi)/2
            if (getattr(self.at(middle)[0], axis) < value) == (a < b):
                lo = middle
            else:
                hi = middle
        return (lo + hi)/2


def _round_loop(path, margin):
    steps = [b - a for a, b in pairwise(path + path[:1])]
    tangents = [step / abs(step) for step in steps]
    turns = []
    for i, corner in enumerate(path):
        before, after = tangents[i-1], tangents[i]
        sign = (after / before).imag
        # On inside steps the arc bulges into the notch by (1-sqrt(.5))*r.
        # Limit it so the wheel still sits on a real display throughout.
        limit = min(95., 7*margin) if sign < 0 else 2.8*margin
        radius = min(limit, .45*abs(steps[i-1]), .45*abs(steps[i]))
        turns.append(_Piece(corner - radius*before, before, math.pi*radius/2, sign*radius))
    pieces = []
    for tangent, (turn, following) in zip(tangents, pairwise(turns + turns[:1])):
        pieces.append(turn)
        start = turn.start + abs(turn.radius)*(turn.tangent + tangent)
        pieces.append(_Piece(start, tangent, abs(following.start - start)))
    return pieces


class RaceTrack:
    """A lap in logical pixels, measured from the centre of the first screen's bottom edge."""

    def __init__(self, rects):
        self.rects = tuple(tuple(rect) for rect in rects)
        if not self.rects or any(w <= 0 or h <= 0 for x, y, w, h in self.rects):
            raise ValueError("A race needs non-empty screen work areas")
        dx, xcuts = _compact([(x, x+w) for x, y, w, h in self.rects])
        dy, ycuts = _compact([(y, y+h) for x, y, w, h in self.rects])
        self._boxes = [(x-dx[x], y-dy[y], x+w-dx[x], y+h-dy[y]) for x, y, w, h in self.rects]
        margin = min(14., min(min(w, h) for x, y, w, h in self.rects)/16)
        areas = list(_work_areas(self._boxes, margin))
        self._pieces = []
        self._ends = []
        self.length = 0.
        turns, jumps = [], set()
        for path in _outlines(areas):
            if self._pieces:
                # Truly disjoint monitors: chain the circuits at the top straights.
                jumps.update((0., self.length))
            pieces = _round_loop(path, margin)
            top = max((i for i, part in enumerate(pieces) if not part.radius and part.tangent == -1),
                      key=lambda i: pieces[i].length)
            for piece in pieces[top:] + pieces[:top]:
                if piece.radius:
                    turns.append(self.length + piece.length/2)
                for axis, cuts in (("real", xcuts), ("imag", ycuts)):
                    for cut in cuts:
                        at = piece.cut_distance(axis, cut)
                        if at is not None:
                            jumps.add(self.length + at)
                self._pieces.append(piece)
                self.length += piece.length
                self._ends.append(self.length)
        self._start = self._grid_start()
        self.turns = tuple(sorted((d - self._start) % self.length for d in turns))
        self.jumps = tuple(sorted({(d - self._start) % self.length for d in jumps}))

    def _grid_start(self):
        left, _, right, bottom = self._boxes[0]
        target = complex((left + right)/2, bottom)
        candidates = []
        for end, piece in zip(self._ends, self._pieces):
            if piece.radius or piece.tangent != 1:
                continue
            room = min(200., piece.length/2)
            offset = min(piece.length - room, max(room, (target - piece.start).real))
            score = abs(piece.start + offset - target) + (200. - room)
            candidates.append((score, end - piece.length + offset))
        return min(candidates)[1]

    def sample(self, distance):
        """Return the wheel contact, Qt rotation in degrees and original screen index."""
        s = (distance + self._start) % self.length
        i = bisect_right(self._ends, s)
        if i == len(self._ends):  # Floating-point remainder just below zero.
            i, s = 0, 0.
        point, tangent = self._pieces[i].at(s - (self._ends[i-1] if i else 0.))
        x, y = point.real, point.imag
        for index, (l, t, r, b) in enumerate(self._boxes):
            if l <= x < r and t <= y < b:
                break
        else:
            # A very narrow overlap can leave less room than the rounding radius.
            index = min(range(len(self._boxes)), key=lambda j:
                        max(self._boxes[j][0]-x, 0., x-self._boxes[j][2])**2 +
                        max(self._boxes[j][1]-y, 0., y-self._boxes[j][3])**2)
            l, t, r, b = self._boxes[index]
            x, y = max(l, min(r-1, x)), max(t, min(b-1, y))
        left, top = self.rects[index][:2]
        return TrackPoint(left + (x-l), top + (y-t), math.degrees(cmath.phase(tangent)), index)
