"""Foot-centred rear-view frames rendered from the default Spine outfits."""
import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from deskpet.animation.role_assets import asset_path
from deskpet.animation.roster import ROSTER


class BackView:
    """A phase of one plays one complete rear-pose loop."""

    def __init__(self, name, move=None, *, outfit=""):
        """确定角色背面图集的路径和行列数，准备按需读取帧。"""
        asset = outfit or ROSTER[name].asset
        self.columns, self.rows = (6, 4) if move else (4, 2)
        if move:
            suffix = {"背身踏拍": "step", "背身回望": "glance"}[move]
            relative = f"back-dance/{asset.removeprefix('build_')}-{suffix}.webp"
        else:
            relative = f"back/{asset}.png"
        self.path = asset_path(name, relative, outfit=outfit)
        self.available = self.path.is_file()
        self.sheet = QImage()
        self.last_index = None
        self.cell = QImage()

    def frame(self, phase, pixel_height=None):
        """按归一化相位取出背面原始帧，可按指定的像素高度缩放为缩略图。"""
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
