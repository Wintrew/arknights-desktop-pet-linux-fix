"""Resolve only verified clips using the regular role pack catalog and installation."""
import hashlib

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
from PySide6.QtGui import QImageReader

from deskpet.animation import role_assets as assets
from deskpet.animation.performances import IDLES, IDLE_SHEET, PERFORMANCES, SHEET
from deskpet.animation.role_assets import PackError


SIZE, COLS, ROWS = 240, 8, 6

# Union of the source poses at Spine scale 1, measured before the 4 px
# padding and per-sheet normalization in packaging/bake-ensemble.py.
# The drum kit is much wider than a standing musician. Its width must not
# determine how tall its player appears on the desktop.
SOURCE_EXTENTS = {
    "char_1037_amiya3": (410, 445),
    "char_245_cello": (427, 431),
    "char_4182_oblvns": (351, 355),
    "char_4183_mortis": (292, 392),
    "char_4184_dolris": (298, 374),
    "char_4185_amoris": (510, 393),
    "char_4186_tmoris": (315, 366),
}


def source_extents(role):
    for key, action in PERFORMANCES.items():
        if action.role == role:
            return SOURCE_EXTENTS[key]
    return (SIZE, SIZE)


def candidates(slot):
    return tuple(dict.fromkeys(action.role for key, action in PERFORMANCES.items()
                               if action.supports(slot) and assets.action_source(key)))


def load(slot, role, *, idle=False):
    name = IDLE_SHEET if idle else SHEET
    for key, action in PERFORMANCES.items():
        if action.role != role or not action.supports(slot):
            continue
        path = assets.action_source(key, name)
        if path is None:
            continue
        clip = IDLES[key] if idle else action
        rows = clip.rows if idle else ROWS
        try:
            if path.name == name:
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != clip.sha256:
                    raise PackError("角色动作校验失败")
            else:
                data = assets.read_action_archive(path, key, name)
        except OSError as error:
            raise PackError("无法读取角色资源") from error
        buffer = QBuffer()
        buffer.setData(QByteArray(data))
        buffer.open(QIODevice.ReadOnly)
        reader = QImageReader(buffer, b"webp")
        if reader.size() != QSize(COLS*SIZE, rows*SIZE):
            raise PackError("角色动作图集尺寸不匹配")
        sheet = reader.read()
        if sheet.isNull() or not sheet.hasAlphaChannel():
            raise PackError("无法解码角色动作图集")
        return sheet, clip.seconds
    raise PackError("该干员没有此声部的演奏动作")
