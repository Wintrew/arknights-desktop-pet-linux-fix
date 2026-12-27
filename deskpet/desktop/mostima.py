"""Slow a local walker's last few steps before passing Mostima."""
import math
from weakref import ref

from shiboken6 import isValid

from deskpet.animation.wheelchair import uses_seat


def walk_delta(pet, dt):
    """Scale just the walk clip and its matching stride, never the desktop clock."""
    desk = pet.desktop
    home = desk.home
    if pet is not home and not pet.local_guest:
        return dt
    # Local roles are unique. Have Mostima announce herself to the primary
    # instead of making every walker search all the other windows every frame.
    if pet.rig.name == "莫斯提马":
        home.mostima_walker = ref(pet)
        return dt
    if home.mostima_walker is None:
        return dt
    caster = home.mostima_walker()
    if caster is None or not isValid(caster) or caster.rig.name != "莫斯提马":
        home.mostima_walker = None
        return dt
    if ((caster is not home and not caster.local_guest) or caster.facing == pet.facing
            or caster.display != pet.display):
        return dt
    gap = (caster.root.x() - pet.root.x()) * pet.facing
    reach = 1.1 * min(caster.rig.standing_height, pet.rig.standing_height)
    if not 0. < gap < reach:
        return dt
    if (desk.cup or desk.stool_race or home.control.active or desk.eggs.current
            or uses_seat(caster.rig) or uses_seat(pet.rig)
            or not desk.eggs.available(caster) or not desk.eggs.available(pet)):
        return dt
    # Ease in as they approach and out at the crossing. Turning around,
    # grabbing either actor or leaving the screen cancels it without a timer.
    return dt * (1. - .82 * math.sin(math.pi * gap / reach) ** 2)
