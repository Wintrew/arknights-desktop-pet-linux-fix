"""Read a posed body without badges, hit regions, or changes to its render path."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage
from shiboken6 import VoidPtr

from deskpet.animation.rig import DENSITY


def pose_sprite(rig):
    """Return an independent premultiplied image and its local drawing rectangle."""
    if rig.mesh_frame is None:
        if rig.paint_region.isEmpty():
            return QImage(), QRectF()
        return rig.frame.copy(rig.paint_region), rig.paint_rect()

    # Mesh rendering only writes alpha to the CPU hit image, or even leaves
    # the previous hit image in place. Sample the current pose into a private
    # tile after the batched draws finish.
    multiplier = rig.frame.width() / rig.size
    rect = rig.front_region(multiplier)
    if rect.isEmpty():
        return QImage(), QRectF()
    origin = rig.base * multiplier - rect.topLeft()
    image = QImage(rect.size(), QImage.Format_RGBA8888_Premultiplied)
    image.fill(Qt.transparent)
    rig.api.model_draw_tile(rig.handle, int(VoidPtr(image.bits())), image.width(), image.height(),
                            image.bytesPerLine() // 4, rig.texture, rig.width, rig.height,
                            rig.scale * multiplier, origin.x(), origin.y())
    density = DENSITY * multiplier
    local = QRectF(-origin.x()/density, -origin.y()/density, rect.width()/density, rect.height()/density)
    return image, local
