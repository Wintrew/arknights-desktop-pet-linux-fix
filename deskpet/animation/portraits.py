"""Portraits shared by the operator and device pickers."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from deskpet.animation import role_assets
from deskpet.animation.outfits import valid_outfit
from deskpet.animation.roster import ROSTER


def portrait_preview(role):
    """绘制随应用安装的轻量头像。"""
    asset = ROSTER[role].asset
    path = role_assets.ASSET_ROOT / role_assets.PORTRAIT_PREVIEWS / f"{asset}.svg"
    svg = QSvgRenderer(str(path))
    if not svg.isValid():
        return QPixmap()
    image = QPixmap(64, 64)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    svg.render(painter)
    painter.end()
    return image


def portrait(role, outfit=""):
    """优先使用已安装的头像，资源缺失时显示预览。"""
    profile = ROSTER.get(role)
    if profile is None or not valid_outfit(role, outfit, studio=True):
        return QPixmap()
    relative = f"portraits/{outfit or profile.asset}.png"
    path = role_assets.ASSET_ROOT / relative
    if not outfit or not path.is_file():
        path = role_assets.asset_path(role, relative, outfit=outfit)
    image = QPixmap(str(path))
    return portrait_preview(role) if image.isNull() else image
