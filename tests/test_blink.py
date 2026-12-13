"""Blinking uses the eye tracks while preserving the body and mouth."""
import unittest

from PySide6.QtCore import QRect

from deskpet.animation.blink import CLOSED_PHASE, blink_phase, eyelid_closure
from deskpet.animation.rig import DENSITY, Rig


class BlinkTest(unittest.TestCase):
    def test_short_blink_closes_then_reopens_and_keeps_the_smile(self):
        for name in ("阿米娅", "缪尔赛思", "Mon3tr", "异客", "纯烬艾雅法拉", "大肥鱼"):
            with self.subTest(role=name):
                rig = Rig(name, .8)
                self.addCleanup(rig.close)
                rig.walk(False)
                rig.step(.4, 0, 0., 0., face=1)
                open_face = rig.frame.copy()
                tread = tuple(rig.sole_point(side) for side in (0, 1))
                origin = (rig.base+DENSITY*rig.mouth()).toPoint()
                mouth = QRect(origin.x()-7, origin.y()-2, 15, 6)

                rig.step(0., 0, 0., 0., face=1, blink=CLOSED_PHASE)
                closed_face = rig.frame.copy()
                self.assertNotEqual(open_face, closed_face)
                self.assertEqual(open_face.copy(mouth), closed_face.copy(mouth))
                self.assertEqual(tread, tuple(rig.sole_point(side) for side in (0, 1)))
                rig.draw()
                self.assertEqual(closed_face, rig.frame)

                rig.step(0., 0, 0., 0., face=1, blink=.8)
                self.assertNotEqual(closed_face, rig.frame)
                rig.step(0., 0, 0., 0., face=1)
                self.assertEqual(open_face, rig.frame)

    def test_manual_closure_stays_closed_and_amiya_also_blinks_automatically(self):
        rig = Rig("阿米娅")
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.4, 0, 0., 0., face=3)
        self.assertEqual(rig.lid_phase, CLOSED_PHASE)
        rig.step(.4, 0, 0., 0., face=3, blink=.85)
        self.assertEqual(rig.lid_phase, CLOSED_PHASE)
        rig.blink_clock = 3.58
        rig.step(.015, 0, 0., 0., face=4)
        self.assertGreater(eyelid_closure(rig.lid_phase), .99)
        rig.step(.12, 0, 0., 0., face=4)
        self.assertIsNone(rig.lid_phase)
        rig.sit()
        rig.blink_clock = 3.58
        rig.step(.015, 0, 0., 0., face=4)
        self.assertIsNone(rig.lid_phase)
        self.assertIsNone(blink_phase(.21))
