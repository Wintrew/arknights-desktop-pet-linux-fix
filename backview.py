"""Foot-centred rear-view frames rendered from the default Spine outfits."""
import math
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from roster import ROSTER


class BackView:
    """A phase of one plays one complete rear-pose loop."""

    def __init__(self, name):
        profile = ROSTER[name]
        self.path = Path(__file__).resolve().parent / "assets" / "back" / (profile.asset + ".png")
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
        index = math.floor((phase % 1.) * 8)
        if index not in self.frames:
            w, h = self.sheet.width() // 4, self.sheet.height() // 2
            cell = self.sheet.copy((index % 4)*w, (index // 4)*h, w, h)
            self.frames[index] = cell.scaledToHeight(height, Qt.SmoothTransformation)
        return self.frames[index]
