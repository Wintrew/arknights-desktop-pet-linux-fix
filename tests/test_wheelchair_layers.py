"""Check the actual CPU raster at the passenger, handle and wheel contacts."""
import math
import unittest
from contextlib import closing

from PySide6.QtCore import QPointF, QRect

from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import DENSITY, Rig
from deskpet.animation.roster import STANDING_ROLES
from deskpet.animation.wheelchair import compose_wheelchair, wheelchair_layout


def seated(rig):
    rig.sit()
    for _ in range(20):
        rig.step(.025, 0, 0., 0., redraw=False)
    rig.draw()


def pixel_at(rig, logical):
    return ((rig.base + logical * DENSITY) * (rig.frame.width() / rig.size)).toPoint()


class WheelchairLayersTest(unittest.TestCase):
    def test_all_passengers_fit_the_chair(self):
        """每个坐姿都能完整画出轮椅、推把和轮底，不裁掉后层。"""
        for role in STANDING_ROLES:
            for outfit, _ in outfit_choices(role):
                with self.subTest(role=role, outfit=outfit), closing(Rig(role, outfit=outfit)) as rig:
                    seated(rig)
                    # Check the passenger alone. A visible chair could mask
                    # a gap under the boots or an excessively long hem.
                    layout = wheelchair_layout(rig)
                    foot = QPointF(layout.footrest)
                    if role in ("予愿安洁莉娜", "十四行诗"):
                        foot.setX(2*rig.hip().x() - foot.x())
                    point = pixel_at(rig, foot)
                    half = round(60*layout.unit)
                    band = rig.frame.copy(QRect(point.x()-half, point.y()-10, 2*half, 16))
                    self.assertGreater(max(bytes(band.constBits())[3::4]), 80)
                    below = pixel_at(rig, layout.ground).y()+6
                    bottom = rig.frame.copy(QRect(0, below, rig.frame.width(), rig.frame.height()-below))
                    self.assertLess(max(bytes(bottom.constBits())[3::4]), 80)
                    layout = compose_wheelchair(rig)
                    self.assertTrue(rig.paint_rect().adjusted(-1, -1, 1, 1).contains(layout.rect))
                    self.assertGreater(layout.seat.y(), rig.hip().y())
                    self.assertLess(layout.seat.y(), layout.footrest.y())
                    self.assertLess(layout.footrest.y(), layout.ground.y())
                    for grip in layout.handles:
                        self.assertGreater(rig.frame.pixelColor(pixel_at(rig, grip)).alpha(), 100)
                    # This is the centre of the front caster, not the axle midpoint.
                    caster = layout.ground + QPointF(68., -6.) * layout.unit
                    self.assertGreater(rig.frame.pixelColor(pixel_at(rig, caster)).alpha(), 100)

    def test_rolling_depends_on_distance_and_does_not_move_the_seat(self):
        """轮辐按行程转动，原地停下不抖动，跨设备像素比保持座椅对齐。"""
        with closing(Rig("阿米娅", .8)) as rig:
            seated(rig)
            start = wheelchair_layout(rig)
            for dpr in (1., 1.5, 2.):
                rig.set_render_density(dpr)
                frames = []
                for phase in (0., .25, 1.):
                    rig.draw()
                    travel = phase * math.pi * 110. * start.unit / 3.
                    layout = compose_wheelchair(rig, travel)
                    self.assertEqual(layout, start)
                    frames.append(rig.frame.copy(rig.paint_region))
                self.assertNotEqual(frames[0], frames[1])
                self.assertEqual(frames[0], frames[2])
            rig.step(.17, 0, 0., 0., seat_swing=.65)
            end = compose_wheelchair(rig)
            self.assertEqual(end.unit, start.unit)
            for first, last in zip(start.handles, end.handles):
                self.assertLess((first-start.ground-last+end.ground).manhattanLength(), .001)

    def test_standing_again_clears_the_previous_chair(self):
        with closing(Rig("十四行诗")) as rig:
            seated(rig)
            layout = compose_wheelchair(rig)
            old_grip = pixel_at(rig, layout.handles[0])
            self.assertGreater(rig.frame.pixelColor(old_grip).alpha(), 100)
            rig.walk(False)
            rig.step(.5, 0, 0., 0.)
            self.assertEqual(rig.frame.pixelColor(old_grip).alpha(), 0)
