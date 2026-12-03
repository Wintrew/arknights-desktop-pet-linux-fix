"""Regressions for transparent sprite margins and desktop composition."""
import ctypes as ct
import os
import re
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from pet import Amiya, visible_region
from rig import CHEST, Rig, ROOT
from roster import ROSTER


class RenderingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_trimmed_mesh_cannot_read_atlas_gutters(self):
        rig = Rig("缪尔赛思")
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

    def test_grip_tolerance_does_not_paint_or_capture_empty_desktop(self):
        for size in (60, 80, 100):
            with self.subTest(size=size):
                pet = Amiya("阿米娅", size=size)
                self.addCleanup(pet.rig.close)
                self.addCleanup(pet.close)
                pet.timer.stop()
                pet.native_shape = True
                pet.redraw()
                # Render the unadorned model independently of the input path.
                clean = QImage(pet.frame.size(), pet.frame.format())
                clean.setDevicePixelRatio(pet.frame.devicePixelRatio())
                clean.fill(Qt.transparent)
                painter = QPainter(clean)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                pet.paint_front(painter)
                painter.end()
                painted = visible_region(clean, pet.size())
                self.assertEqual(pet.mask(), painted)
                self.assertTrue((pet.input_region - painted).isEmpty())
                for kind, side, center, _ in pet.grip_targets():
                    self.assertTrue(pet.input_region.contains(center.toPoint()))
                    self.assertEqual(pet.pick_grip(center), (kind, side))

    def test_visible_head_picks_chest_at_each_size_and_facing(self):
        for name in ROSTER:
            for size in (60, 80, 100):
                with self.subTest(role=name, size=size):
                    pet = Amiya(name, size=size)
                    try:
                        pet.timer.stop()
                        head = pet.rig.head_bounds()
                        self.assertGreater(head.height(), size*.4)
                        for facing in (-1, 1):
                            pet.facing = facing
                            pet.redraw()
                            point = pet.origin + pet.basis().map(head.center())
                            self.assertTrue(pet.body_region.contains(point.toPoint()))
                            self.assertEqual(pet.pick_grip(point), (CHEST, 0))
                    finally:
                        pet.close()
                        pet.rig.close()

    def test_retina_mask_includes_faint_subpixels_without_adding_neighbours(self):
        image = QImage(6, 4, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        image.setDevicePixelRatio(2.)
        image.setPixel(3, 3, 1 << 24)
        region = visible_region(image, QSize(3, 2))
        self.assertEqual([(x, y) for x in range(3) for y in range(2)
                          if region.contains(QPoint(x, y))], [(1, 1)])

    def test_fully_hidden_portal_frame_never_resets_to_rectangular_input(self):
        pet = Amiya("阿米娅", size=80, owner="访客")
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.native_shape = True
        pet.start_portal_entry(1, 0., pet.display)
        pet.timer.stop()
        self.assertFalse(pet.mask().isEmpty())
        self.assertTrue(pet.mask().intersected(pet.rect()).isEmpty())
        self.assertTrue(pet.input_region.isEmpty())

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "per-pixel native desktop window")
    def test_window_preserves_soft_alpha_separately_from_input(self):
        pet = Amiya(size=100)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.show()
        self.assertEqual(pet.mask().isEmpty(), not pet.native_shape)
        self.assertFalse(pet.input_region.isEmpty())
        for direction in (1, -1):
            pet.facing = direction
            pet.redraw()
            actual = pet.grab().toImage().convertToFormat(pet.frame.format())
            self.assertEqual(bytes(actual.constBits()), bytes(pet.frame.constBits()))
