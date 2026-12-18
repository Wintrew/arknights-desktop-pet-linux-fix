"""CPU frames and support geometry for the workshop stool."""
from contextlib import closing
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QPointF

from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import DENSITY, Rig
from deskpet.animation.roster import ROSTER
from deskpet.animation.stool import compose_stool, stool_image, stool_layout


def pixel_at(rig, point):
    return ((rig.base + point * DENSITY) * (rig.frame.width() / rig.size)).toPoint()


class StoolRenderTest(unittest.TestCase):
    def test_workshop_seat_is_transparent_and_cached(self):
        image = stool_image()
        self.assertIs(stool_image(), image)
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertGreater(image.pixelColor(192, 59).lightness(), 200)
        self.assertGreater(image.pixelColor(192, 476).alpha(), 240)
        self.assertEqual(image.pixelColor(192, 492).alpha(), 0)

    def test_all_sit_clips_fit_and_keep_wheel_in_hit_frame(self):
        for role in ROSTER:
            for outfit, _ in outfit_choices(role):
                with self.subTest(role=role, outfit=outfit), closing(Rig(role, .6, outfit=outfit)) as rig:
                    rig.sit(on_furniture=True)
                    rig.step(.45, 0, 0., 0.)
                    layout = compose_stool(rig)
                    self.assertEqual(layout.ground.x(), rig.hip().x())
                    self.assertLess(layout.seat.y(), layout.ground.y())
                    self.assertGreater(layout.ground.y() - rig.hip().y(), rig.seated_height)
                    self.assertTrue(rig.paint_rect().contains(layout.rect))
                    wheel = pixel_at(rig, layout.ground - QPointF(0., 8.) * layout.unit)
                    self.assertGreater(rig.frame.pixelColor(wheel).alpha(), 200)

    def test_support_across_densities_and_clean_exit(self):
        for role in ("逻各斯", "予愿安洁莉娜"):
            with self.subTest(role=role), closing(Rig(role, .8)) as rig:
                rig.sit(on_furniture=True)
                rig.step(.45, 0, 0., 0., redraw=False)
                initial = stool_layout(rig)
                for dpr in (1., 1.5, 2.):
                    rig.set_render_density(dpr)
                    rig.draw()
                    layout = compose_stool(rig)
                    self.assertEqual(layout, initial)
                    wheel = pixel_at(rig, layout.ground - QPointF(0., 8.) * layout.unit)
                    self.assertGreater(rig.frame.pixelColor(wheel).alpha(), 200)
                rig.step(.12, 0, 0., 0., seat_swing=.6)
                end = compose_stool(rig)
                self.assertEqual(end.unit, initial.unit)
                rig.walk(True)
                rig.step(.5, 0, 0., 0.)
                self.assertEqual(rig.frame.pixelColor(wheel).alpha(), 0)

    def test_rig_switches_support_without_changing_wheelchair_preference(self):
        with closing(Rig("逻各斯")) as rig:
            rig.set_wheelchair(True)
            ride = SimpleNamespace(swing=.6, layout=None)
            rig.set_stool(ride)
            self.assertTrue(rig.sitting)
            self.assertIsNone(rig.wheelchair_layout)
            for factor in (1., .6):
                rig.set_scale(factor)
                rig.step(.016, 0, 0., 0.)
                left, right, support, _ = rig.support()
                self.assertAlmostEqual((left + right) / 2, rig.hip().x())
                self.assertAlmostEqual(-support, ride.layout.ground.y())
            rig.set_stool(None)
            self.assertTrue(rig.wheelchair)
            self.assertIsNotNone(rig.wheelchair_layout)
            self.assertAlmostEqual(-rig.support()[2], rig.wheelchair_layout.ground.y())
