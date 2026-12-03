"""Rear-view window descent frames anchored at the hands and the bottom of the boots."""
import json
from functools import cached_property, lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, Qt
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
        self.layout = _layout()[self.asset]
        self.standing = self.layout["standing"]
        self.last_key = None
        self.last_frame = None

    @cached_property
    def sheet(self):
        return _sheet(self.asset)

    def cell(self, progress):
        """Sheet rectangle and hand/sole positions measured from its top left."""
        anchors = self.layout["anchors"]
        index = round(max(0., min(1., progress)) * (len(anchors) - 1))
        width, height = self.layout["cell"]
        cols = self.layout["columns"]
        gx, gy, fx, fy = anchors[index]
        return (QRect(index % cols * width, index // cols * height, width, height),
                QPointF(gx, gy), QPointF(fx, fy))

    def texture(self, progress, cell, device_scale):
        """Keep native texels until the final projection. Prefilter large reductions."""
        if device_scale >= .5:
            return self.sheet, cell
        divisor = 2
        while device_scale * divisor < .5:
            divisor *= 2
        image, _, _ = self.frame(progress, self.standing/divisor)
        return image, image.rect()

    def frame(self, progress, standing_height_px):
        """Return a standalone image and its grip and sole anchors in image pixels."""
        cell, grip, feet = self.cell(progress)
        scaled_height = max(1, round(cell.height() * standing_height_px / self.standing))
        key = (cell, scaled_height)
        if key == self.last_key:
            return self.last_frame
        frame = self.sheet.copy(cell)
        if scaled_height != cell.height():
            frame = frame.scaledToHeight(scaled_height, Qt.TransformationMode.SmoothTransformation)
        sx, sy = frame.width() / cell.width(), frame.height() / cell.height()
        self.last_key = key
        self.last_frame = (frame, QPointF(grip.x()*sx, grip.y()*sy),
                           QPointF(feet.x()*sx, feet.y()*sy))
        return self.last_frame
