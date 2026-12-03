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
        self.last_index = None
        self.cell = QImage()

    def frame(self, phase, pixel_height=None):
        """Return a native tile for painting, or a thumbnail of the requested height."""
        if not self.available or (pixel_height is not None and round(pixel_height) < 1):
            return QImage()
        if self.sheet.isNull():
            self.sheet = QImage(str(self.path)).convertToFormat(QImage.Format_RGBA8888_Premultiplied)
            if self.sheet.isNull():
                self.available = False
                return QImage()
        index = math.floor((phase % 1.) * (self.columns*self.rows))
        if index != self.last_index:
            w, h = self.sheet.width() // self.columns, self.sheet.height() // self.rows
            self.cell = self.sheet.copy((index % self.columns)*w, (index // self.columns)*h, w, h)
            self.last_index = index
        if pixel_height is None or round(pixel_height) == self.cell.height():
            return self.cell
        return self.cell.scaledToHeight(round(pixel_height), Qt.SmoothTransformation)
