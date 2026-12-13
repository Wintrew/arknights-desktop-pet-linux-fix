"""Rear-view window descent frames anchored at the hands and the bottom of the boots."""
import json
from functools import cached_property, lru_cache

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QImage

from deskpet import ROOT
from deskpet.animation.role_assets import asset_path
from deskpet.animation.roster import ROSTER


ASSETS = ROOT / "assets" / "hang"


@lru_cache(maxsize=1)
def _layout():
    """读取并缓存所有角色的悬挂图集布局与锚点。"""
    try:
        return json.loads((ASSETS / "frames.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=2)
def _sheet(path):
    """读取并缓存指定角色的悬挂动作图集。"""
    image = QImage(str(path))
    if image.isNull():
        raise RuntimeError(f"无法读取扒窗动作 {path.stem}")
    return image


class WindowHang:
    def __init__(self, name, *, outfit=""):
        """载入角色对应的悬挂图集布局，并初始化缩放缓存。"""
        self.asset = outfit or ROSTER[name].asset
        self.path = asset_path(name, f"hang/{self.asset}.png", outfit=outfit)
        self.layout = _layout().get(self.asset)
        self.standing = self.layout["standing"] if self.layout else 0
        self.last_key = None
        self.last_frame = None

    @cached_property
    def sheet(self):
        """返回当前角色的原始悬挂图集。"""
        return _sheet(self.path)

    @property
    def available(self):
        """缺少图集或锚点时，由桌宠改为直接下落。"""
        if not self.layout or not self.path.is_file():
            return False
        try:
            return not self.sheet.isNull()
        except RuntimeError:
            return False

    def cell(self, progress):
        """返回对应进度的图集帧区域，以及相对于帧左上角的手部和脚底坐标。"""
        anchors = self.layout["anchors"]
        index = round(max(0., min(1., progress)) * (len(anchors) - 1))
        width, height = self.layout["cell"]
        cols = self.layout["columns"]
        gx, gy, fx, fy = anchors[index]
        return (QRect(index % cols * width, index // cols * height, width, height),
                QPointF(gx, gy), QPointF(fx, fy))

    def texture(self, progress, cell, device_scale):
        """为绘制选择原始悬挂帧或预缩小的纹理，保留足够的投影采样质量。"""
        if device_scale >= .5:
            return self.sheet, cell
        divisor = 2
        while device_scale * divisor < .5:
            divisor *= 2
        image, _, _ = self.frame(progress, self.standing/divisor)
        return image, image.rect()

    def frame(self, progress, standing_height_px):
        """导出指定像素高度的独立悬挂画面及其手部和脚底锚点。"""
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
