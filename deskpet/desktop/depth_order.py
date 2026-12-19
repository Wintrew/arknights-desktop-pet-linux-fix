"""Keep solo and paired visuals, contact tiles and input windows in the same depth order."""

from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QApplication

from deskpet.desktop.window_edges import _win_order, raise_overlay


_DEPTH_MODES = ("walk", "hover", "gesture")


def actor_depth(pet):
    """手动移动的两名干员共享深度，其余干员保持在前景。"""
    control = pet.control
    return control.depth if pet.mode == "pair" or (control.active and pet.mode in _DEPTH_MODES) else 0.


def _actor_windows(actor):
    if actor.window_seat is not None or actor.host_layer.host:
        return  # The host application owns the stacking order of seated pets.
    for view in (actor, actor.edge_view):
        if view is None or not view.isVisible() or view.isMinimized():
            continue
        yield view
        yield view.background_layer
        # In GPU mode the QWidget receives input and a transparent, owned
        # QQuickWindow draws the sprite. Keep both on the same side of peers.
        if view.gpu_display is not None and view.gpu_display.available:
            yield view.gpu_display.window


def _pair_windows(pair):
    """动作选定的前景角色承载关节合成，独立接触层始终位于双方之上。"""
    if len(pair.pets) == 2:
        yield from _actor_windows(pair.pets[1-pair.front_index])
    yield from _actor_windows(pair.pets[pair.front_index])
    yield pair.overlay


def _stack(pet):
    """从后往前排列。访客与落地物都处在深度零，同深度时玩家在前。"""
    desk = pet.desktop
    yield pet.control.guide
    pair = desk.pair_contact if desk else None
    members = pair.pets if pair else ()
    # The player may be the passenger, and automatic actions have no manual
    # controller. Move the two bodies and their contact overlay as one group.
    home = _pair_windows(pair) if pet in members else _actor_windows(pet)
    behind = actor_depth(pet) > 0.
    if behind:
        yield from home
    if desk:
        for guest in (*desk.visitor_pets, *desk.leaving):
            if guest not in members:
                yield from _actor_windows(guest)
        if pair and pet not in members:
            yield from _pair_windows(pair)
        yield from desk.files.fallen_packets.values()
    if not behind:
        yield from home
    if desk:
        for item in desk.files.parcels:
            if not item.layer.host and not item.shelf.dragging:
                yield item.shelf
    yield pet.control.hint
    yield getattr(pet.control, "edit_button", None)
    yield getattr(pet.control, "editor", None)


def raise_on_fullscreen(pet, screens):
    """Windows may move a newly fullscreen application above existing topmost tools."""
    for window in _stack(pet):
        if window is not None and window.isVisible() and any(
                screen.geometry().intersects(window.geometry()) for screen in screens):
            _win_order(int(window.winId()), 0)


class DepthOrder:
    """仅在可见窗口或相对前后关系改变时重排，不随坐标或缩放逐帧置顶。"""

    def __init__(self):
        self.clear()

    def clear(self):
        self._order = ()

    def sync(self, pet, *, force=False):
        pair = pet.desktop.pair_contact if pet.desktop else None
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            self.clear()
            return
        if pet.control.active and (pet.mode in _DEPTH_MODES or (pair and pet in pair.pets)):
            windows = _stack(pet)
            area = pet.display.availableGeometry()
            if pair and pair.screen != pet.display:
                # Two visitors may be interacting on another display.
                area = QRegion(area) | QRegion(pair.screen.availableGeometry())
        elif pair and len(pair.pets) == 2:
            # Outside keyboard control, leave unrelated pets and tools alone.
            windows = _pair_windows(pair)
            area = pair.screen.availableGeometry()
        else:
            self.clear()
            return
        visible = [w for w in windows
                   if w is not None and w.isVisible() and area.intersects(w.geometry())]
        # Cache native IDs only. The same Qt object may recreate its surface,
        # and a departed visitor must not stay alive through this cache.
        order = tuple(int(w.winId()) for w in visible)
        if not force and order == self._order:
            return
        self._order = order
        if QApplication.platformName() == "windows":
            for wid in order:
                _win_order(wid, 0)  # SWP_NOACTIVATE preserves the guide's keyboard focus.
        else:
            for window in visible:
                raise_overlay(window)
