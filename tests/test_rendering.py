"""Regressions for transparent sprite margins and desktop composition."""
import ctypes as ct
import os
import re
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from pet import Amiya
from rig import Rig, ROOT
from roster import ROSTER


class RenderingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_trimmed_mesh_cannot_read_atlas_gutters(self):
        rig = Rig("克丽斯腾")
        self.addCleanup(rig.close)
        atlas = (ROOT / "assets" / (ROSTER[rig.name].asset + ".atlas")).read_text()
        regions = re.findall(r"  rotate: (true|false|90|180|270)\s+xy: (\d+), (\d+)\s+size: (\d+), (\d+)", atlas)
        self.assertTrue(regions)
        # If all attachments are transparent, colored packing gutters must
        # never appear, even as one tap of a bilinear sample on a mesh edge.
        texture = QImage(rig.width, rig.height, QImage.Format_RGBA8888)
        texture.fill(Qt.magenta)
        painter = QPainter(texture)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        for rotate, x, y, w, h in regions:
            if rotate in ("true", "90", "270"):
                w, h = h, w
            painter.fillRect(int(x), int(y), int(w), int(h), Qt.transparent)
        painter.end()
        rig.texture = bytes(texture.constBits())
        for _ in range(4):
            rig.step(.15, 0, 0., 0.)
            self.assertFalse(any(rig.frame.constBits()[3::4]))

    def test_atlas_repair_preserves_premultiplied_colors(self):
        rig = Rig()
        self.addCleanup(rig.close)
        rgba = (ct.c_ubyte * 12)(8, 4, 1, 8, 54, 19, 80, 32, 2, 0, 0, 0)
        rig.api.model_prepare_atlas(rgba, 3)
        self.assertEqual(list(rgba), [8, 4, 1, 8, 32, 19, 32, 32, 0, 0, 0, 0])

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "per-pixel native desktop window")
    def test_window_preserves_soft_alpha_separately_from_input(self):
        pet = Amiya(size=100)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.show()
        self.assertTrue(pet.mask().isEmpty())
        self.assertFalse(pet.input_region.isEmpty())
        for direction in (1, -1):
            pet.facing = direction
            pet.redraw()
            actual = pet.grab().toImage().convertToFormat(pet.frame.format())
            self.assertEqual(bytes(actual.constBits()), bytes(pet.frame.constBits()))
