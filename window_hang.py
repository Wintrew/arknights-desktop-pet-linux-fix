"""Rear-view window descent frames anchored at the hands and the bottom of the boots."""
import json
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage

from roster import ROSTER


ASSETS = Path(__file__).resolve().parent / "assets" / "hang"


@lru_cache(maxsize=1)
def _layout():
    return json.loads((ASSETS / "frames.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def _sheet(asset):
    image = QImage(str(ASSETS / (asset + ".png")))
    if image.isNull():
        raise RuntimeError(f"无法读取扒窗动作 {asset}")
    return image


class WindowHang:
    def __init__(self, name):
        self.asset = ROSTER[name].asset
        self.sheet = None
        self.last_key = None
        self.last_frame = None

    def frame(self, progress, standing_height_px):
        """Return the facing-right-source image and its grip and sole anchors in pixels."""
        layout = _layout()[self.asset]
        anchors = layout["anchors"]
        index = round(max(0., min(1., progress)) * (len(anchors) - 1))
        width, height = layout["cell"]
        cols = layout["columns"]
        scaled_height = max(1, round(height * standing_height_px / layout["standing"]))
        key = (index, scaled_height)
        if key == self.last_key:
            return self.last_frame
        if self.sheet is None:
            self.sheet = _sheet(self.asset)
        frame = self.sheet.copy(index % cols * width, index // cols * height, width, height)
        if scaled_height != height:
            frame = frame.scaledToHeight(scaled_height, Qt.TransformationMode.SmoothTransformation)
        sx, sy = frame.width() / width, frame.height() / height
        gx, gy, fx, fy = anchors[index]
        self.last_key = key
        self.last_frame = frame, QPointF(gx * sx, gy * sy), QPointF(fx * sx, fy * sy)
        return self.last_frame
