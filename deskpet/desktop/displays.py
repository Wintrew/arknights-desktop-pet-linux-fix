"""Walking routes across Qt virtual desktops."""


def ordered_displays(siblings):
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
    screens = ordered_displays(current.virtualSiblings())
    for index, screen in enumerate(screens):
        if screen.geometry() == current.geometry():
            neighbor = index + direction
            return screens[neighbor] if 0 <= neighbor < len(screens) else None
    return None


def display_distance(current, target):
    """Signed number of crossings on one virtual desktop, including mirrored displays."""
    if current == target:
        return 0
    siblings = current.virtualSiblings()
    if target not in siblings or current not in siblings:
        return None
    rectangles = [s.geometry().getRect() for s in ordered_displays(siblings)]
    return rectangles.index(target.geometry().getRect()) - rectangles.index(current.geometry().getRect())
