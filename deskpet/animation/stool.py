"""The white workshop stool behind an operator's existing Sit pose."""
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from deskpet import ROOT
from deskpet.animation.wheelchair import seat_projection


# Projected coordinates of the seat centre and the nearest wheel's contact.
# See packaging/render_stool.py. No furniture pack is needed at run time.
SIZE = (384, 512)
SEAT_Y, FLOOR_Y = 59., 484.


@dataclass(frozen=True)
class StoolLayout:
    rect: QRectF
    seat: QPointF
    ground: QPointF
    unit: float


@lru_cache(maxsize=1)
def stool_image():
    image = QImage(str(ROOT / "assets/logos_stool.png"))
    if (image.width(), image.height()) != SIZE or not image.hasAlphaChannel():
        raise RuntimeError("无法读取白色圆凳图层")
    return image.convertToFormat(QImage.Format_RGBA8888_Premultiplied)


def stool_layout(rig):
    """Keep the stool anchored to the hips as the feet swing."""
    seat = rig.hip() + QPointF(0., 7. * rig.scale)
    # Use the measured Sit clip, including long hems, instead of fitting to
    # each frame's bounds. This keeps the casters still when the rider blinks.
    rise = max(76. * rig.scale, rig.seated_height + 9. * rig.scale, rig.seat_bounds[3])
    pixel = rise / (FLOOR_Y - SEAT_Y)
    width, height = SIZE
    rect = QRectF(seat.x() - width * pixel / 2, seat.y() - SEAT_Y * pixel,
                  width * pixel, height * pixel)
    # Rig.support measures each side of a rolling base as 65 layout units.
    return StoolLayout(rect, seat, seat + QPointF(0., rise), 145. * pixel / 65.)


def compose_stool(rig):
    """Composite over a freshly rasterized passenger, before world mirroring."""
    image = stool_image()
    layout = stool_layout(rig)
    ratio = rig.frame.width() / rig.size
    scale = 2. * ratio
    target = QRectF(layout.rect.topLeft() * scale + rig.base * ratio, layout.rect.size() * scale)
    old = rig.paint_region
    # Two actors have authored left-facing Sit clips. Correct the rider in
    # model space so input projection, the seat and the on-screen facing agree.
    flipped = seat_projection(rig) is not None
    # Blend the two seated silhouettes briefly as the swivel crosses centre.
    # Do not mix the casters, or pay for another image on straight stretches.
    turn = max(0., 1.-abs(getattr(rig.stool, "direction", 1.))/.20)
    passenger = rig.frame.copy(old) if flipped or turn else None
    painter = QPainter(rig.frame)
    if passenger is not None:
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(old, Qt.transparent)
        centre = layout.seat.x() * scale + rig.base.x() * ratio
        mirror = old.translated(round(2. * centre) - 2*old.x() - old.width(), 0)
        weight = .5*turn*turn*(3.-2.*turn)
        painter.setOpacity(1.-weight if flipped else weight)
        painter.drawImage(mirror.topLeft(), passenger.mirrored(True, False))
        if turn:
            painter.setCompositionMode(QPainter.CompositionMode_Plus)
            painter.setOpacity(weight if flipped else 1.-weight)
            painter.drawImage(old.topLeft(), passenger)
            old = old.united(mirror)
        else:
            old = mirror
        painter.setOpacity(1.)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
    painter.drawImage(target, image)
    painter.end()
    rig.paint_region = old.united(target.toAlignedRect()).intersected(rig.frame.rect())
    return layout
