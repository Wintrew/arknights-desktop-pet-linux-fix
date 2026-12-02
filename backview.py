"""Foot-centred rear-view frames rendered from the default Spine outfits."""
import math
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from roster import ROSTER


class BackView:
    """A phase of one plays one complete rear-pose loop."""

    def __init__(self, name, move=None):
        profile = ROSTER[name]
        assets = Path(__file__).resolve().parent / "assets"
        self.columns, self.rows = (6, 4) if move else (4, 2)
        if move:
            suffix = {"背身踏拍": "step", "背身回望": "glance"}[move]
            self.path = assets / "back-dance" / (profile.asset.removeprefix("build_") + "-" + suffix + ".webp")
        else:
            self.path = assets / "back" / (profile.asset + ".png")
        self.available = self.path.is_file()
        self.sheet = QImage()
        self.height = 0
        self.frames = {}

    def frame(self, phase, pixel_height):
        height = round(pixel_height)
        if height < 1 or not self.available:
            return QImage()
        if self.sheet.isNull():
            self.sheet = QImage(str(self.path)).convertToFormat(QImage.Format_RGBA8888_Premultiplied)
            if self.sheet.isNull():
                self.available = False
                return QImage()
        if self.height != height:
            self.height = height
            self.frames.clear()
        index = math.floor((phase % 1.) * (self.columns*self.rows))
        if index not in self.frames:
            w, h = self.sheet.width() // self.columns, self.sheet.height() // self.rows
            cell = self.sheet.copy((index % self.columns)*w, (index // self.columns)*h, w, h)
            self.frames[index] = cell.scaledToHeight(height, Qt.SmoothTransformation)
        return self.frames[index]
