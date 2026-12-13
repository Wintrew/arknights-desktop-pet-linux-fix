"""Walking routes across Qt virtual desktops."""

from deskpet.desktop.screen_edges import DOWN, RIGHT, edge_position, project


def ordered_displays(siblings):
    """合并几何相同的镜像屏，再按桌面上的列与纵向位置排序。"""
    # Qt positions and work areas are already in logical desktop coordinates.
    # Screens in the same column share an x interval (also for centred stacks).
    columns = []
    # Mirrored outputs share a single logical desktop.
    unique = {s.geometry().getRect(): s for s in siblings}
    for screen in sorted(unique.values(), key=lambda s: s.geometry().left()):
        rect = screen.geometry()
        if not columns or rect.left() > column_right:
            columns.append([])
            column_right = rect.right()
        column_right = min(column_right, rect.right())
        columns[-1].append(screen)
    return [s for col in columns for s in sorted(col, key=lambda s: s.geometry().top())]


def display_neighbor(current, direction):
    """沿指定方向返回下一个逻辑显示屏，到达边界时返回 None。"""
    screens = ordered_displays(current.virtualSiblings())
    for index, screen in enumerate(screens):
        if screen.geometry() == current.geometry():
            neighbor = index + direction
            return screens[neighbor] if 0 <= neighbor < len(screens) else None
    return None


def display_distance(current, target):
    """计算虚拟桌面上的有符号跨屏距离，并将镜像屏视作同一位置。"""
    if current == target:
        return 0
    siblings = current.virtualSiblings()
    if target not in siblings or current not in siblings:
        return None
    rectangles = [s.geometry().getRect() for s in ordered_displays(siblings)]
    return rectangles.index(target.geometry().getRect()) - rectangles.index(current.geometry().getRect())


def adjacent_display(current, direction, root):
    """Find a display across the edge where the pet is currently walking."""
    rect = current.geometry()
    edge = edge_position(rect, direction)
    sign = 1 if direction > 0 else -1
    tangent = DOWN if abs(direction) == 1 else RIGHT
    position = project(root, tangent)
    candidates = []
    for screen in ordered_displays(current.virtualSiblings()):
        other = screen.geometry()
        gap = sign*(edge_position(other, -direction)-edge)
        if gap >= 0 and edge_position(other, -tangent) <= position < edge_position(other, tangent):
            candidates.append((gap, screen))
    return min(candidates, key=lambda candidate: candidate[0], default=(0, None))[1]
