"""Regressions for transparent sprite margins and desktop composition."""
import ctypes as ct
import os
import re
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBitmap, QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication

from pet import Amiya, visible_region
from deskpet.animation.rig import CHEST, DENSITY, Rig, ROOT
from deskpet.animation.roster import ROSTER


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

    def test_expression_layers_stay_on_the_head(self):
        for role in ROSTER:
            for face in (1, 2, 3):
                with self.subTest(role=role, face=face):
                    rig = Rig(role)
                    try:
                        for _ in range(10):
                            rig.step(1/60, 0, 0., 0., face=0)
                        # Sample expressions at one instant so only face art
                        # differs; the idle animation must not move the body.
                        rig.step(0., 0, 0., 0., face=0)
                        neutral = rig.frame.copy()
                        multiplier = neutral.width()/rig.size
                        base = rig.base*multiplier
                        head = rig.head_bounds()
                        head_rect = QRectF(base.x()+head.left()*DENSITY*multiplier,
                                           base.y()+head.top()*DENSITY*multiplier,
                                           head.width()*DENSITY*multiplier,
                                           head.height()*DENSITY*multiplier
                                           ).toAlignedRect().adjusted(-3, -3, 3, 3)
                        rig.step(0., 0, 0., 0., face=face)
                        before = QRegion(QBitmap.fromImage(neutral.createAlphaMask(Qt.ThresholdDither)))
                        after = QRegion(QBitmap.fromImage(rig.frame.createAlphaMask(Qt.ThresholdDither)))
                        changed = before.xored(after).boundingRect()
                        # Eye layers, brows and mouths are attached to the
                        # head. Clothing that happens to contain "white" or
                        # right-eye suffixes in its slot name must not warp.
                        self.assertTrue(changed.isEmpty() or head_rect.contains(changed),
                                        f"{role} face {face} changed {changed}, head {head_rect}")
                    finally:
                        rig.close()

    def test_layered_window_damage_and_hit_testing_match_full_frame(self):
        pet = Amiya("阿米娅", size=80)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.native_shape = False
        for ratio in (1., 1.25, 1.5, 2.):
            with self.subTest(ratio=ratio):
                pet.devicePixelRatioF = lambda: ratio
                pet.owner = "访客"
                pet.redraw()
                backing = pet.frame.copy()
                pet.owner = ""
                pet.name_rect = QRect()
                for facing, angle in ((-1, -.2), (1, 0.), (-1, .7)):
                    pet.facing, pet.angle = facing, angle
                    pet.root.setX(pet.root.x()+12.25)
                    with patch.object(pet, "update") as update:
                        pet.redraw()
                    # Apply only the reported damage to last frame's surface.
                    dirty, = update.call_args.args
                    painter = QPainter(backing)
                    painter.setCompositionMode(QPainter.CompositionMode_Source)
                    painter.setClipRect(dirty)
                    painter.drawImage(0, 0, pet.frame)
                    painter.end()
                    clean = QImage(pet.frame.size(), pet.frame.format())
                    clean.setDevicePixelRatio(ratio)
                    clean.fill(Qt.transparent)
                    painter = QPainter(clean)
                    painter.setRenderHint(QPainter.SmoothPixmapTransform)
                    pet.paint_front(painter)
                    painter.end()
                    self.assertEqual(backing, clean)
                    self.assertEqual(pet.frame, clean)
                    mask = clean.scaled(pet.size()).createAlphaMask(Qt.ThresholdDither)
                    mask.setDevicePixelRatio(1.)
                    reference = QRegion(QBitmap.fromImage(mask))
                    # Test both sides of jagged silhouette edges while the
                    # interaction path is still reading single alpha samples.
                    for rect in reference:
                        for point in (rect.topLeft(), rect.topLeft()-QPoint(1, 0),
                                      rect.bottomRight(), rect.bottomRight()+QPoint(1, 0)):
                            self.assertEqual(pet.input_contains(point), reference.contains(point))
                    self.assertEqual(pet.input_region, reference)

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
