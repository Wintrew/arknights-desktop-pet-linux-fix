import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from deskpet.desktop.pose_sprite import pose_sprite
from deskpet.desktop.water_clone import WaterClone
from pet import Amiya


class WaterCloneTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(folder) / "clone.ini"), QSettings.IniFormat)
        with patch("pet.QSettings", return_value=settings):
            self.owner = Amiya("缪尔赛思", 60)
            self.target = Amiya("阿米娅", 60)
        for pet, fraction in ((self.owner, .28), (self.target, .75)):
            self.addCleanup(pet.rig.close)
            self.addCleanup(pet.close)
            pet.timer.stop()
            area = pet.display.availableGeometry()
            pet.root.setX(area.left()+area.width()*fraction)
            pet.redraw()
            pet.show()
        self.clone = WaterClone(self.owner, [self.target])
        self.addCleanup(self.clone.close)

    def test_tracks_motion_and_gestures_without_changing_the_original(self):
        fx, pet = self.clone, self.target
        original = pet.rig.frame.copy()
        self.assertTrue(fx.advance(1.))
        self.assertTrue(fx.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(fx.isVisible())
        self.assertEqual(original, pet.rig.frame)
        self.assertNotEqual(fx.image, original.copy(pet.rig.paint_region))
        start = fx.x
        pet.facing = -1
        pet.root.setX(pet.root.x()-21.)
        pet.rig.step(.1, 0, 0., 0., hands=1.)
        image, rect = pose_sprite(pet.rig)
        self.assertTrue(fx.advance(.04))
        self.assertAlmostEqual(fx.x, start-21.)
        self.assertEqual(fx.basis, pet.basis())
        self.assertEqual(fx.local, rect)
        self.assertEqual(bytes(fx.image.constBits())[3::4], bytes(image.constBits())[3::4])
        self.assertFalse(fx.advance(fx.duration))
        self.assertTrue(fx.isHidden())

    def test_rebuilt_mesh_and_reused_hit_image_both_yield_the_current_colored_pose(self):
        rig = self.target.rig
        rig.mesh_enabled = True
        rig.set_render_density(1.)
        rig.draw()
        first, _ = pose_sprite(rig)
        self.assertTrue(any(bytes(first.constBits())[::4]))
        hit = rig.frame.copy()
        rig.step(.15, 0, 0., 0., hands=1., redraw=False)
        rig.draw_mesh()
        mesh = rig.mesh_frame
        second, bounds = pose_sprite(rig)
        self.assertNotEqual(first, second)
        self.assertTrue(rig.mesh_only)
        self.assertIs(rig.mesh_frame, mesh)
        self.assertEqual(rig.frame, hit)
        rig.draw()
        self.assertEqual(pose_sprite(rig), (second, bounds))

    def test_invalid_target_and_queued_frame_after_close(self):
        with patch.object(self.owner.timer, "compose") as pending:
            self.assertTrue(self.clone.advance(.1))
        self.target.hide()
        self.assertFalse(self.clone.advance(.1))
        pending.call_args.args[0]()
        self.assertTrue(self.clone.isHidden())
        self.clone.close()
        self.assertFalse(WaterClone(self.owner, []).advance(.1))
