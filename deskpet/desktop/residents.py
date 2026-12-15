"""Persist the local roster independently of the random visitor pool."""
from PySide6.QtCore import QPointF

from deskpet.animation.role_assets import role_available
from deskpet.animation.roster import ROSTER
from deskpet.desktop.screen_edges import WALK_DIRECTION, along, project


MAX_RESIDENTS = 3
RESIDENTS_KEY = "residentRoles"


def saved_companions(settings, primary):
    """A missing optional pack should not stop the other residents from loading."""
    saved = settings.value(RESIDENTS_KEY, [])
    if isinstance(saved, str):
        saved = [saved]
    if isinstance(saved, (list, tuple)):
        seen = {primary}
        for name in saved:
            if len(seen) >= MAX_RESIDENTS:
                break
            if isinstance(name, str) and name in ROSTER and name not in seen and role_available(name):
                seen.add(name)
                yield name


def validate_roster(roles, primary):
    if not 1 <= len(roles) <= MAX_RESIDENTS or roles[0] != primary:
        raise ValueError(f"请保留当前主控，常驻干员最多 {MAX_RESIDENTS} 位")
    if not all(isinstance(role, str) and role in ROSTER for role in roles):
        raise ValueError("请选择列表中的干员")
    if len(set(roles)) != len(roles):
        raise ValueError("同一位干员只能常驻一次")
    for role in roles[1:]:
        if not role_available(role):
            raise ValueError(f"请先在「切换干员」中安装{role}的资源")


def place_resident(pet, home, present):
    """Start in a free spot along the current edge without moving existing pets."""
    pet.display = home.display
    pet.surface = home.surface if home.surface in WALK_DIRECTION else home.gravity_direction
    area = pet.display.availableGeometry()
    pet.root = QPointF(area.center())
    pet.align_to_surface(area, pet.ground_offset())
    axis = WALK_DIRECTION[pet.surface]
    span = area.width() if abs(axis) == 1 else area.height()
    others = [project(other.root-pet.root, axis) for other in present
              if other.display == pet.display and other.surface == pet.surface]
    offsets = (0., -.25*span, .25*span, -.36*span, .36*span)
    target = min(.25*span, 1.05*pet.rig.standing_height)
    offset = max(offsets, key=lambda x: min(target, min((abs(x-y) for y in others), default=target)))
    pet.root += along(axis, offset)
    pet.facing = -1 if offset < 0. else 1
    pet.redraw()
    pet.show()
