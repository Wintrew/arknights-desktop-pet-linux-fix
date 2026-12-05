"""Portraits shared by the operator and device pickers."""
from PySide6.QtGui import QPixmap

from deskpet import ROOT
from deskpet.animation.roster import ROSTER


def portrait(role):
    profile = ROSTER.get(role)
    if profile is None:
        return QPixmap()
    return QPixmap(str(ROOT / "assets" / "portraits" / f"{profile.asset}.png"))
