"""A seated passenger between the far and near layers of Lemuen's chair."""
from dataclasses import dataclass
from functools import lru_cache
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTransform

from deskpet import ROOT
from deskpet.animation.role_assets import WHEELCHAIR_FILES as FILES


# Coordinates in the unscaled extraction, shared with packaging/extract_wheelchair.py.
CANVAS = (44, 250, 356, 248)
CONTACT = (254, 492)
HANDLES = ((79, 307), (111, 284))
COLS, ROWS = 4, 3
LEMUEN = "蕾缪安"
UOFFICIAL = "尤里卡"
RUNNING_PUSHERS = ("能天使", "新约能天使")


def has_fixed_seat(rig):
    """The seat is part of the character's own moving and idle poses."""
    return rig.name == LEMUEN or (rig.name == UOFFICIAL and not getattr(rig, "outfit", ""))


def uses_seat(rig):
    """Seated movement restrictions apply to both chairs and wheelchairs."""
    return has_fixed_seat(rig) or getattr(rig, "wheelchair", False) or bool(getattr(rig, "stool", None))


def uses_wheelchair(rig):
    """Both Lemuen outfits have their own chair. Other riders opt in."""
    return not getattr(rig, "stool", None) and (rig.name == LEMUEN or getattr(rig, "wheelchair", False))


def seat_projection(rig):
    """Two Sit clips face left. Mirror their hands and hit targets with the passenger."""
    if rig.name in ("予愿安洁莉娜", "十四行诗"):
        return QTransform().translate(2.*rig.hip().x(), 0.).scale(-1., 1.)
    return None


def pair_allowed(action, actor, passenger=None):
    """Apply the same mobility rules to menus, scripts and automatic encounters."""
    seated = uses_seat(actor.rig)
    rider = passenger is not None and uses_seat(passenger.rig)
    if action == "push_wheelchair":
        return not seated and rider and uses_wheelchair(passenger.rig)
    if action in ("drag", "carry", "hand_run", "broom_ride"):
        return not (seated or rider)
    return True


# Some Sit clips cross the ankles or tuck the boot sprites several pixels
# above the support mesh. Keep these small offsets constant for the entire ride.
# Values are seat X in source units and the correction to seated height at 100%.
_FIT = {
    "build_char_4031_liesel": (289, -7),
    "build_char_4037_demetr": (275, -4),
    "build_char_4179_monstr_boc#11": (250, -7),
    "build_char_1035_wisdel_game#9": (286, -9),
    "build_char_4195_radian": (282, 0),
    "build_char_4182_oblvns": (287, -5),
    "build_char_4182_oblvns_avemujica#1": (284, 0),
    "build_char_2013_cerber_whirlwind#2": (267, -5),
    "build_char_2013_cerber_summer#4": (240, -3),
    "build_char_2026_yu_nian#12": (275, -3),
    "build_char_4193_lemuen": (261, -6),
    "build_char_293_thorns": (282, 0),
    "build_char_1040_blaze2": (281, 0),
    "build_char_003_kalts_sale#14": (281, 0),
    "re1999_302301_sonetto": (251, 0),
    "dafeiyu": (272, -3),
}


@dataclass(frozen=True)
class WheelchairLayout:
    """All coordinates are in the rig's logical space, before screen mirroring."""

    rect: QRectF
    seat: QPointF
    handles: tuple[QPointF, QPointF]
    ground: QPointF
    footrest: QPointF
    unit: float


def wheelchair_layout(rig):
    """Fit to the authored seated height, independent of breathing or foot kicks."""
    hip = rig.hip()
    seat_x, adjustment = _FIT.get(rig.profile.asset, (267, 0))
    leg_length = rig.seated_height + adjustment * rig.scale
    # Ground clearance for long coats and the hems of floor-length dresses.
    unit = min(.86 * rig.scale, max(.5 * rig.scale, leg_length/108., (rig.seat_bounds[3]+4*rig.scale)/137.))
    origin = hip - QPointF(seat_x, 355.) * unit

    def point(x, y):
        return origin + QPointF(x, y) * unit

    x, y, width, height = CANVAS
    foot_y = 355. + min(108., leg_length/unit)
    return WheelchairLayout(
        QRectF(point(x, y), point(x+width, y+height)), point(seat_x, 368),
        tuple(point(*handle) for handle in HANDLES), point(*CONTACT), point(318, foot_y), unit,
    )


@lru_cache(maxsize=1)
def wheelchair_layers():
    images = []
    for filename in FILES:
        image = QImage(str(ROOT / "assets" / filename))
        if image.isNull() or image.width() % COLS or image.height() % ROWS:
            raise RuntimeError(f"无法读取轮椅图层 {filename}")
        images.append(image.convertToFormat(QImage.Format_RGBA8888_Premultiplied))
    return tuple(images)


def compose_wheelchair(rig, travel=0.):
    """Composite once after a fresh CPU draw. Travel is forward distance in logical pixels."""
    layout = wheelchair_layout(rig)
    # The three-fold pattern repeats after a third of a turn. The original
    # Move clip turns twice and the projected wheel diameter is 110 units.
    index = round(travel * (COLS * ROWS * 3) / (math.pi * 110. * layout.unit)) % (COLS * ROWS)
    back, front = wheelchair_layers()
    width, height = back.width() // COLS, back.height() // ROWS
    source = QRectF(index % COLS * width, index // COLS * height, width, height)
    ratio = rig.frame.width() / rig.size
    scale = 2. * ratio
    target = QRectF(layout.rect.topLeft() * scale + rig.base * ratio, layout.rect.size() * scale)
    old = rig.paint_region
    # Two rigs face left in their authored Sit clips. Only mirror the
    # passenger; both wheels and the pusher must share the same direction.
    flip = seat_projection(rig) is not None
    passenger = rig.frame.copy(old) if flip else None
    painter = QPainter(rig.frame)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    if flip:
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(old, Qt.transparent)
        centre = rig.hip().x()*scale + rig.base.x()*ratio
        old.moveLeft(round(2.*centre) - old.x() - old.width())
        painter.drawImage(old.topLeft(), passenger.mirrored(True, False))
    painter.setCompositionMode(QPainter.CompositionMode_DestinationOver)
    # A raised footplate keeps short legs supported without shrinking the
    # entire wheelchair around the passenger's head.
    if layout.footrest.y() < layout.ground.y() - 33.*layout.unit:
        painter.save()
        painter.translate(layout.footrest*scale + rig.base*ratio)
        painter.scale(layout.unit*scale, layout.unit*scale)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#393640"), 2))
        painter.setBrush(QColor("#e5e5e9"))
        painter.drawRoundedRect(QRectF(-33, 0, 66, 7), 3, 3)
        painter.setBrush(QColor("#a4a4ab"))
        painter.drawRect(QRectF(-6, 5, 11, (layout.ground.y()-layout.footrest.y())/layout.unit-34))
        painter.restore()
    painter.drawImage(target, back, source)
    painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
    painter.drawImage(target, front, source)
    painter.end()
    rig.paint_region = old.united(target.toAlignedRect()).intersected(rig.frame.rect())
    return layout
