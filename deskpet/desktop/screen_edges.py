"""Directions and geometry for walking and transferring at a screen edge."""

from PySide6.QtCore import QPointF


# The sign is the direction on the desktop axis. Legacy horizontal visits use ±1.
LEFT, RIGHT, UP, DOWN = -1, 1, -2, 2
EDGE_LABELS = (("向下", DOWN), ("向上", UP), ("向左", LEFT), ("向右", RIGHT))
# Local +x for a pet whose feet point toward each edge.
WALK_DIRECTION = {DOWN: RIGHT, RIGHT: UP, UP: LEFT, LEFT: DOWN}
SURFACE_ANGLE = {DOWN: 0, RIGHT: -90, UP: 180, LEFT: 90}


def nearest_space(area, occupied, preferred, radius, *, margin=None, gap=12.):
    """Find the nearest free centre among half-open spans in desktop coordinates."""
    margin = radius if margin is None else margin
    left, right = area.left()+margin, area.right()+1-margin
    choices = []
    for start, stop in sorted(occupied):
        end = min(right, start-gap-radius)
        if left <= end:
            choices.append(min(end, max(left, preferred)))
        left = max(left, stop+gap+radius)
    if left <= right:
        choices.append(min(right, max(left, preferred)))
    return min(choices, key=lambda x: abs(x-preferred), default=None)


def project(point, direction):
    """Signed coordinate of a desktop point along a direction."""
    value = point.x() if abs(direction) == 1 else point.y()
    return value if direction > 0 else -value


def edge_position(area, direction):
    """Return the coordinate of the selected edge, including the far pixel."""
    if abs(direction) == 1:
        return area.left() if direction < 0 else area.right()+1
    return area.top() if direction < 0 else area.bottom()+1


def edge_distance(area, point, direction):
    sign = 1 if direction > 0 else -1
    return sign*edge_position(area, direction)-project(point, direction)


def along(direction, distance):
    distance = distance if direction > 0 else -distance
    return QPointF(distance, 0) if abs(direction) == 1 else QPointF(0, distance)


def surface_floor(area, surface):
    """Leave six pixels to the last visible pixel of the work area."""
    edge = edge_position(area, surface)
    return edge-7. if surface > 0 else -edge-6.


def grounded_point(point, surface, floor, offset):
    return point + along(surface, floor+offset-project(point, surface))


def walking_surface(direction, preferred):
    """Choose a surface perpendicular to a visit's direction of travel."""
    if abs(direction) != abs(preferred):
        return preferred
    return DOWN if abs(direction) == 1 else LEFT
