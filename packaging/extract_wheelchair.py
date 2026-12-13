"""Bake the two chair layers from the installed default Lemuen Spine model.

Run from the project root with PYTHONPATH=. and the desktop pet's Python
environment. The source assets are build_char_4193_lemuen.{atlas,skel,png}.
"""
import argparse
import ctypes as ct
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

from deskpet.animation.rig import Rig
from deskpet.animation.wheelchair import CANVAS, COLS, FILES, HANDLES, ROWS


# Prefixes of the native Model and vendored Spine 3.8 structs. This is an
# offline tool only. The shipped renderer never needs to inspect a skeleton.
class SlotData(ct.Structure):
    _fields_ = [("index", ct.c_int), ("name", ct.c_char_p)]


class Slot(ct.Structure):
    _fields_ = [("data", ct.POINTER(SlotData)), ("bone", ct.c_void_p),
                ("color", ct.c_float * 4), ("dark", ct.c_void_p), ("attachment", ct.c_void_p)]


class Skeleton(ct.Structure):
    _fields_ = [("data", ct.c_void_p), ("bone_count", ct.c_int), ("bones", ct.c_void_p),
                ("root", ct.c_void_p), ("slot_count", ct.c_int), ("slots", ct.c_void_p),
                ("draw_order", ct.POINTER(ct.POINTER(Slot)))]


class Model(ct.Structure):
    _fields_ = [("atlas", ct.c_void_p), ("data", ct.c_void_p), ("skeleton", ct.POINTER(Skeleton))]


# F_Run_28 is luggage. The C_X slots are the passenger's legs and boots.
# Use actual slot names rather than attachment names, which change with poses.
BACK = {f"F_Run_{i}" for i in (1, *range(10, 24), 25)} | {f"F_CX_{i}" for i in range(19, 25)}
FRONT = {"C_G_1", "C_E_1", "C_D_1", "C_C_1", "F_Run_2"} | {f"F_CX_{i}" for i in range(7, 13)}
ZOOM = 2


def push_handles(painter):
    """Extend the stock curved rail with a pair of padded grips for the pusher."""
    def tube(path, width, color):
        painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)

    for (x, y), (end_x, end_y) in zip(reversed(HANDLES), ((195, 268), (155, 314))):
        bar = QPainterPath(QPointF(x, y))
        bar.lineTo(x+33, y)
        bar.cubicTo(x+54, y, end_x-23, end_y, end_x, end_y)
        tube(bar, 12, "#38343d")
        tube(bar, 9, "#9b9ba4")
        tube(bar.translated(0, -2), 5, "#eeedf1")
        grip = QPainterPath(QPointF(x-18, y))
        grip.lineTo(x+17, y)
        tube(grip, 16, "#25242c")
        tube(grip, 12, "#474650")
        tube(grip.translated(0, -3), 3, "#85848f")
        for offset in (-15, 14):
            seam = QPainterPath(QPointF(x+offset, y-5))
            seam.lineTo(x+offset, y+5)
            tube(seam, 2, "#292932")


def render(rig, skeleton, layer):
    """Render the original meshes in native draw order with the requested slots visible."""
    found = set()
    for i in range(skeleton.slot_count):
        slot = skeleton.draw_order[i].contents
        name = slot.data.contents.name.decode()
        if name not in layer:
            slot.color[3] = 0.
        elif slot.attachment and slot.color[3] > 0.:
            found.add(name)
    if layer != found:
        raise ValueError(f"Missing wheel attachments: {layer-found}")
    x, y, width, height = CANVAS
    image = QImage(width*ZOOM, height*ZOOM, QImage.Format_RGBA8888_Premultiplied)
    image.fill(Qt.transparent)
    rig.api.model_draw_tile(rig.handle, ct.addressof(ct.c_ubyte.from_buffer(image.bits())),
                            image.width(), image.height(), image.bytesPerLine()//4,
                            rig.texture, rig.width, rig.height, ZOOM, (256-x)*ZOOM, (490-y)*ZOOM)
    if layer == BACK:
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
        # Paint the handle strokes into their own layer before tucking them behind the rim.
        grips = QImage(image.size(), image.format())
        grips.fill(Qt.transparent)
        tool = QPainter(grips)
        tool.setRenderHint(QPainter.Antialiasing)
        tool.scale(ZOOM, ZOOM)
        tool.translate(-x, -y)
        push_handles(tool)
        tool.end()
        painter.drawImage(0, 0, grips)
        painter.end()
    return image


def extract(output):
    rig = Rig("蕾缪安")
    try:
        rig.walk(True)
        rig.step(.5, 0, 0., 0., redraw=False)
        skeleton = ct.cast(rig.handle, ct.POINTER(Model)).contents.skeleton.contents
        if not len(FRONT | BACK) <= skeleton.slot_count < 1024:
            raise ValueError("Unexpected spine-c layout")
        for filename, layer in zip(FILES, (BACK, FRONT)):
            width, height = CANVAS[2]*ZOOM, CANVAS[3]*ZOOM
            sheet = QImage(COLS*width, ROWS*height, QImage.Format_RGBA8888_Premultiplied)
            sheet.fill(Qt.transparent)
            for i in range(COLS*ROWS):
                # Sample one spoke period. Each step restores the authored slot alphas.
                rig.set_walk_phase(i / (6*COLS*ROWS))
                rig.step(0., 0, 0., 0., redraw=False)
                frame = render(rig, skeleton, layer)
                painter = QPainter(sheet)
                painter.drawImage(i%COLS*width, i//COLS*height, frame)
                painter.end()
            target = output / Path(filename).name
            output.mkdir(parents=True, exist_ok=True)
            if not sheet.save(str(target)):
                raise OSError(target)
            print(target)
    finally:
        rig.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("assets/wheelchair"))
    extract(parser.parse_args().output)
