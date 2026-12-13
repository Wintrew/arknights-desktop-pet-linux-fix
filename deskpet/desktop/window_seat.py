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
    """从窗口堆叠中选择有足够空间的可坐上沿。

    窗口、屏幕、搜索范围和左右上下余量都使用逻辑像素。没有符合范围和可见性要求的窗沿时返回 None。
    """
    left, right, above, below = margins
    foreground = []
    best = None
    best_distance = math.inf
    for window in windows:
        rect = window.rect
        y = rect.top()
        dy = 0. if near_y is None else abs(y-near_y)
        # Reconstructing the hip position through a transform can round an
        # exact boundary down. At that distance the candidate must stay out.
        within_vertical_range = near_y is None or dy + 1e-9 < max_dy
        if (window.seatable and (window_id is None or window.id == window_id)
                and within_vertical_range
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
