"""Fit a seated silhouette onto an exposed part of an application window."""
import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect


@dataclass(frozen=True)
class Seat:
    window_id: int
    rect: QRect
    point: QPointF
    edge_left: float
    edge_right: float


def find_seat(windows, area, margins, x, *, near_y=None, max_dy=0., max_dx=0., window_id=None):
    """Coordinates and margins (left, right, up, down) are logical pixels."""
    left, right, above, below = margins
    foreground = []
    best = None
    best_distance = math.inf
    for window in windows:
        rect = window.rect
        y = rect.top()
        dy = 0. if near_y is None else abs(y-near_y)
        if (window.seatable and (window_id is None or window.id == window_id)
                and (near_y is None or dy < max_dy)
                and area.top() <= y-above and y+below <= area.bottom()):
            lo = max(area.left(), rect.left()) + left
            hi = min(area.right(), rect.right()) - right
            spans = [(lo, hi)] if lo <= hi else []
            for front in foreground:
                if front.bottom() < y-above or front.top() > y+below:
                    continue
                # Expand the occluder by the silhouette on each side of the hip.
                a, b = front.left()-right-1, front.right()+left+1
                spans = [(l, h) for l0, h0 in spans
                         for l, h in ((l0, min(a, h0)), (max(b, l0), h0)) if l <= h]
            for lo, hi in spans:
                cx = min(hi, max(lo, x))
                dx = abs(cx-x)
                if near_y is not None and dx > max_dx:
                    continue
                metric = dx*dx + dy*dy
                if metric < best_distance:
                    best = Seat(window.id, rect, QPointF(cx, y), lo-left, hi+right)
                    best_distance = metric
            if best_distance == 0 or window.id == window_id:
                break
        foreground.append(rect)
    return best
