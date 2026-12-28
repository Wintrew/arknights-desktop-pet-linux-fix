"""Exercise Tenzin's detached Spine layers and the desktop round trip."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from deskpet.animation.rig import TENZIN
from deskpet.desktop.tenzin import Tenzin
from pet import Amiya


class TenzinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(folder)/"test.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.owner = self.pet("凛御银灰", .25)

    def pet(self, role, x):
        pet = Amiya(role, 80, owner=role)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        area = pet.display.availableGeometry()
        pet.root.setX(area.left()+area.width()*x)
        pet.show()
        pet.redraw()
        return pet

    def test_flight_removes_only_the_bird_and_restores_the_owner(self):
        rig = self.owner.rig
        original = rig.frame.copy()
        bounds = rig.paint_rect()
        flight = Tenzin(self.owner, [])
        self.addCleanup(flight.close)
        self.assertLess(rig.paint_rect().height(), bounds.height())
        self.assertNotEqual(original, rig.frame)
        self.assertFalse(rig.parts_bounds(TENZIN).isEmpty())
        self.assertTrue(flight.advance(flight.duration))
        self.assertLess(flight.position.y(), self.owner.root.y()-rig.standing_height)
        self.assertTrue(flight.window.windowFlags() & Qt.WindowTransparentForInput)
        sprite = flight.window.grab().toImage()
        self.assertTrue(any(bytes(sprite.constBits())[3::4]))
        self.assertFalse(flight.advance(flight.duration))
        flight.close()
        self.assertEqual(rig.frame, original)

    def test_flying_layers_excluded_from_the_gpu_mesh_and_hit_mask(self):
        rig = self.owner.rig
        rig.mesh_enabled = True
        rig.draw()
        original = rig.frame.copy()
        count = rig.mesh_frame.counts[0]
        flight = Tenzin(self.owner, [])
        self.addCleanup(flight.close)
        self.assertLess(rig.mesh_frame.counts[0], count)
        self.assertNotEqual(original, rig.frame)
        flight.close()
        self.assertEqual(rig.frame, original)
        self.assertEqual(rig.mesh_frame.counts[0], count)

    def test_perch_follows_a_moving_head_and_releases_the_badge(self):
        target = self.pet("阿米娅", .75)
        top = target.badge_rect.top()
        with patch("deskpet.desktop.tenzin.random.random", return_value=0.):
            flight = Tenzin(self.owner, [target])
        self.addCleanup(flight.close)
        self.assertTrue(flight.advance(flight.duration))
        self.assertTrue(flight.advance(flight.duration))
        self.assertTrue(flight.advance(.02))
        self.assertTrue(flight.perched.sitting)
        target.redraw()
        self.assertLess(target.badge_rect.top(), top)
        x = flight.position.x()
        target.root.setX(target.root.x()-30.)
        target.redraw()
        self.assertTrue(flight.advance(.03))
        self.assertAlmostEqual(flight.position.x(), x-30.)
        target.mode = "held"
        self.assertTrue(flight.advance(.03))
        self.assertIsNone(flight.perched)
        self.assertIsNone(target.tenzin_tip)
        target.mode = "walk"
        target.redraw()
        self.assertEqual(target.badge_rect.top(), top)
        self.assertFalse(flight.advance(flight.duration))

    def test_close_mid_perch_releases_the_extra_rig_and_restores_both_operators(self):
        target = self.pet("凯尔希", .68)
        original = self.owner.rig.frame.copy()
        with patch("deskpet.desktop.tenzin.random.random", return_value=0.):
            flight = Tenzin(self.owner, [target])
        self.addCleanup(flight.close)
        for _ in range(2):
            flight.advance(flight.duration)
        flight.advance(.03)
        perched = flight.perched
        self.assertIsNotNone(target.tenzin_tip)
        self.owner.hide()
        self.assertFalse(flight.advance(.03))
        self.assertIsNone(target.tenzin_tip)
        self.assertIsNone(perched.handle)
        self.assertEqual(self.owner.rig.frame, original)


if __name__ == "__main__":
    unittest.main()
