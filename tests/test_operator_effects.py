import os
import time
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from deskpet.animation.operator_effects import ANGEL, TALULAH
from pet import Amiya


class OperatorInteractionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pet(self, role):
        pet = Amiya(role, size=100)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        return pet

    def test_click_authored_halo_then_unlight(self):
        pet = self.pet(ANGEL)
        renders = [bytes(pet.rig.frame.constBits())]
        for mode in (1, -1, 1):
            self.assertFalse(pet.effects.target.isEmpty())
            QTest.mouseClick(pet, Qt.LeftButton, pos=pet.effects.target.center().toPoint())
            self.assertEqual(pet.effects.halo, mode)
            renders.append(bytes(pet.rig.frame.constBits()))
        self.assertNotEqual(renders[0], renders[1])
        self.assertNotEqual(renders[1], renders[2])
        self.assertEqual(renders[1], renders[3])

    def test_talulah_skill_tracks_head_across_poses_and_facing(self):
        pet = self.pet(TALULAH)
        pet.effects.ready_at = 0.
        for mode in ("walk", "hover", "held", "fall", "dance"):
            pet.mode = mode
            for facing in (-1, 1):
                pet.facing = facing
                pet.rig.step(.12, 0, 0., 0., hands=float(mode == "hover"))
                pet.redraw()
                head = pet.basis().mapRect(pet.rig.head_bounds()).translated(pet.origin)
                self.assertFalse(pet.effects.target.isEmpty())
                self.assertAlmostEqual(pet.effects.target.center().x(), head.center().x())
                self.assertAlmostEqual(pet.effects.target.bottom(), head.top()-3)

    def test_talulah_ready_and_recharge(self):
        pet = self.pet(TALULAH)
        self.assertTrue(pet.effects.target.isEmpty())
        pet.effects.ready_at = time.monotonic()-1
        pet.redraw()
        QTest.mouseClick(pet, Qt.LeftButton, pos=pet.effects.target.center().toPoint())
        self.assertTrue(pet.effects.target.isEmpty())
        self.assertTrue(pet.effects.rain.windowFlags() & Qt.WindowTransparentForInput)
        self.assertEqual(pet.effects.rain.geometry(), pet.display.availableGeometry())
        pet.switch_role(ANGEL)
