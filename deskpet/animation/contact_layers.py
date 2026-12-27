"""Resolve overlapping limbs in the same logical coordinates as pair IK."""
from dataclasses import dataclass

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter

from deskpet.animation.rig import FOREARM, PALM, SHIN, FOOT, HEAD


@dataclass(frozen=True)
class ContactLayers:
    """Joint passes from back to front, relative to the two body sprites.

    The upper arms stay attached to their own shoulders. Only the parts which
    cross the other silhouette are reinserted. A separate face pass keeps a
    cuff from clipping the eyes when a pose or costume changes.
    """

    passes: tuple[tuple[int, int], ...]
    protected: int = HEAD
    protect_back_head: bool = False


def contact_layers(pair):
    """同一个动作的桌宠与视频按相同的关节顺序合成。"""
    i = pair.front_index
    if pair.action == "hug":
        wrap = pair.hands[1-i][0]
        # The far hand slips behind the torso. The nearer forearm comes
        # around the ribs, below the partner's face.
        return ContactLayers(((0, FOREARM[wrap] | PALM[wrap]),))
    if pair.action in ("hand_run", "high_five"):
        back, front = pair.hands[1-i], pair.hands[i]
        # Interleave the forearms before the palms. Do not repaint either
        # whole arm over its own head or bring the swinging arm forward.
        return ContactLayers(((0, FOREARM[back]), (1, FOREARM[front]),
                              (0, PALM[back]), (1, PALM[front])), protect_back_head=True)
    if pair.action == "carry":
        # Both legs hang behind the carrier. Only the passenger's head
        # and dangling forearms can overlap the supporting shoulder.
        return ContactLayers(((0, HEAD | FOREARM[0] | FOREARM[1] | PALM[0] | PALM[1]),))
    if pair.action == "drag":
        # The ankle sits between the pulling forearm and the fingers.
        return ContactLayers(((0, SHIN[pair.leg] | FOOT[pair.leg]), (1, PALM[pair.hand])))
    if pair.action == "push_wheelchair":
        # Only the nearer forearm clears the backrest. Both hands close
        # over the handles, including the single-free-hand case.
        near = pair.hands[0]
        return ContactLayers(((0, FOREARM[near] | PALM[near] | PALM[pair.hands[-1]]),))
    return None


def overlap_rect(back, front):
    """只在两张实际骨骼图像重叠处绘制，不纳入名牌和透明窗口边距。"""
    def bounds(pet):
        return pet.basis().mapRect(pet.rig.paint_rect()).translated(pet.root)

    return bounds(back).intersected(bounds(front)).toAlignedRect()


def paint_layers(painter, back, front, layers):
    """Paint into an empty transparent tile, with the painter in world space."""
    def draw(target, pet, mask):
        target.save()
        target.translate(pet.root)
        target.setTransform(pet.basis(), True)
        if mask is None:
            pet.rig.paint(target)
        elif mask:
            pet.rig.paint_parts(target, mask)
        target.restore()

    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    for owner, mask in layers.passes:
        # The front sprite is already complete. Restore its sleeve or
        # fingers only where the previous pass actually crossed them.
        painter.setCompositionMode(QPainter.CompositionMode_SourceAtop if owner
                                   else QPainter.CompositionMode_SourceOver)
        draw(painter, front if owner else back, mask)
    # Do not duplicate the rear arm beyond the front silhouette. Subtract
    # real, posed alpha rather than clipping to a head-sized rectangle.
    # DestinationIn only modifies covered pixels. Draw the *whole* mask
    # tile, including its transparent corners, even when the pet is rotated.
    target = painter.device()
    matte = QImage(target.width(), target.height(), QImage.Format_ARGB32_Premultiplied)
    matte.setDevicePixelRatio(target.devicePixelRatioF())
    matte.fill(Qt.transparent)
    p = QPainter(matte)
    try:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setWorldTransform(painter.worldTransform())
        draw(p, front, None)
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        draw(p, front, layers.protected)
        if layers.protect_back_head:
            draw(p, back, HEAD)
    finally:
        p.end()
    painter.resetTransform()
    painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, matte)
    painter.restore()


def paint_contact(painter, pair, ratio):
    """Composite on a projected viewport or on the transparent film stage."""
    if not pair.contact_active:
        return
    front, back = pair.pets[pair.front_index], pair.pets[1-pair.front_index]
    area = overlap_rect(back, front)
    if area.isEmpty():
        return
    layers = contact_layers(pair)
    if layers is None:
        return
    tile = QImage(area.size()*ratio, QImage.Format_ARGB32_Premultiplied)
    tile.setDevicePixelRatio(ratio)
    tile.fill(Qt.transparent)
    p = QPainter(tile)
    try:
        p.translate(-QPointF(area.topLeft()))
        paint_layers(p, back, front, layers)
    finally:
        p.end()
    origin = QPointF(area.topLeft())
    painter.drawImage(origin, tile)
    # Reuse exactly the same clipped hands on the GPU mesh and input surfaces.
    return origin, tile
