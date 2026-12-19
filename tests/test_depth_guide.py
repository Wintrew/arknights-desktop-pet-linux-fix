"""Check the two perspective lines on a simulated secondary desktop."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from deskpet.desktop.depth_guide import DepthGuide


class DepthGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.area = QRect(-1200, -100, 1200, 900)
        self.guide = DepthGuide()
        self.addCleanup(self.guide.close)

    def test_only_a_click_through_band_on_the_active_screen(self):
        guide = self.guide
        guide.present(self.area, 593., 793., 693.)
        self.assertTrue(guide.isVisible())
        self.assertTrue(self.area.contains(guide.geometry()))
        self.assertEqual(guide.width(), self.area.width())
        self.assertLessEqual(guide.height(), 216)
        for flag in (Qt.WindowStaysOnTopHint, Qt.WindowDoesNotAcceptFocus, Qt.WindowTransparentForInput):
            self.assertTrue(guide.windowFlags() & flag)
        self.assertTrue(guide.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertTrue(guide.testAttribute(Qt.WA_TransparentForMouseEvents))
        guide.present(self.area, 799., 810., 805.)
        self.assertFalse(guide.isVisible())
        guide.present(self.area, 593., 793., 693.)
        self.assertTrue(guide.isVisible())

    def test_symmetric_lines_converge_and_marks_follow_the_foot(self):
        guide = self.guide
        guide.present(self.area, 593., 793., 693.)
        left, right = guide.lines
        self.assertLess(left.x1(), right.x1())
        self.assertGreater(left.x1(), left.x2())
        self.assertAlmostEqual(left.x1()+right.x1(), guide.width())
        self.assertAlmostEqual(left.x2()+right.x2(), guide.width())

        def sample(x, y):
            return image.pixelColor(round(x*ratio), round(y*ratio))

        image = guide.grab().toImage()
        ratio = image.devicePixelRatio()
        for mark in guide.marks:
            self.assertAlmostEqual(mark.y()+guide.y(), 693.)
            self.assertGreater(sample(mark.x(), mark.y()).alpha(), 245)
        self.assertEqual(sample(guide.width()/2, guide.height()/2).alpha(), 0)
        old_marks = guide.marks
        with patch.object(guide, "update", wraps=guide.update) as update:
            guide.present(self.area, 593., 793., 693.)
            update.assert_not_called()
            guide.present(self.area, 593., 793., 620.)
            update.assert_called_once()
        image = guide.grab().toImage()
        for old, new in zip(old_marks, guide.marks):
            self.assertAlmostEqual(new.y()+guide.y(), 620.)
            self.assertGreater(sample(new.x(), new.y()).alpha(), 245)
            self.assertLess(sample(old.x(), old.y()).alpha(), 245)

    def test_jump_shadow_softens_and_shrinks_without_moving_depth_marks(self):
        guide = self.guide
        guide.present(self.area, 593., 793., 693.)
        marks = guide.marks
        idle = guide.grab().toImage()
        ratio = idle.devicePixelRatio()

        def sample(image, x, y=693):
            return image.pixelColor(round((x-guide.x())*ratio), round((y-guide.y())*ratio))

        guide.set_shadow(-500., 100., 0.)
        low = guide.grab().toImage()
        center = sample(low, -500)
        self.assertLess(center.lightness(), 50)
        self.assertLess(center.alpha(), 150)
        self.assertGreater(center.alpha(), sample(low, -475).alpha())
        self.assertGreater(sample(low, -460).alpha(), 0)
        self.assertEqual(sample(low, -500, 700).alpha(), 0)
        guide.set_shadow(-500., 100., 1.)
        high = guide.grab().toImage()
        self.assertGreater(sample(high, -500).alpha(), 0)
        self.assertLess(sample(high, -500).alpha(), center.alpha())
        self.assertEqual(sample(high, -460).alpha(), 0)
        self.assertEqual(guide.marks, marks)
        guide.set_shadow(None)
        self.assertEqual(guide.grab().toImage(), idle)

    def test_room_uses_its_own_perspective_and_shadow_elevation(self):
        guide = self.guide
        guide.room = SimpleNamespace(camera=SimpleNamespace(far_scale=.74),
                                     rect=QRectF(-1260, 340, 1300, 480),
                                     position=lambda base: None, paint=lambda painter, pos: None)
        guide.present(self.area, 593., 793., 693.)
        left, right = guide.lines
        self.assertAlmostEqual((right.x1()-left.x1())/(right.x2()-left.x2()), .74)
        guide.set_shadow(-600., 90., .5, elevation=42.)
        self.assertAlmostEqual(guide._shadow_rect().center().y()+guide.y(), 651.)
        self.assertAlmostEqual(guide.marks[0].y()+guide.y(), 693.)
        guide.set_shadow(-600., 90., .5)
        self.assertAlmostEqual(guide._shadow_rect().center().y()+guide.y(), 693.)

    def test_room_overlay_is_clipped_to_its_visible_pixels(self):
        """房间四周的透明边距不能进入窗口遮罩，否则 Linux 上会显示成黑边。"""
        image = QImage(400, 240, QImage.Format_RGBA8888)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.fillRect(40, 24, 320, 192, QColor("#202020"))
        painter.end()
        guide = self.guide
        guide.room = SimpleNamespace(camera=SimpleNamespace(far_scale=.68),
                                     rect=QRectF(-1200, 200, 400, 240),
                                     position=lambda base: None,
                                     paint=lambda painter, pos: None,
                                     frame=SimpleNamespace(image=image))
        guide.present(self.area, 593., 793., 693.)
        mask = guide.mask()
        self.assertFalse(mask.isEmpty())
        self.assertFalse(mask.contains(QPoint(0, 0)))
        self.assertFalse(mask.contains(QPoint(10, 10)))
        self.assertTrue(mask.contains(QPoint(200, 120)))
        self.assertLess(mask.boundingRect().width(), guide.width())
        self.assertLess(mask.boundingRect().height(), guide.height())

    def test_only_old_and_new_shadow_areas_are_updated_and_hiding_clears_it(self):
        guide = self.guide
        guide.present(self.area, 593., 793., 693.)
        guide.set_shadow(-600., 80.)
        with patch.object(guide, "update", wraps=guide.update) as update:
            guide.set_shadow(-600., 80.)
            update.assert_not_called()
            guide.set_shadow(-400., 80.)
            dirty = update.call_args.args[0]
            self.assertTrue(dirty.contains(QPoint(600, 693-guide.y())))
            self.assertTrue(dirty.contains(QPoint(800, 693-guide.y())))
            self.assertFalse(dirty.contains(QPoint(700, 693-guide.y())))
            guide.present(self.area, 593., 793., 793.)
            dirty = update.call_args.args[0]
            self.assertTrue(dirty.contains(QPoint(800, 693-guide.y())))
            self.assertTrue(dirty.contains(QPoint(800, 793-guide.y())))
        self.assertTrue(guide.rect().contains(guide._shadow_rect().toAlignedRect()))
        guide.hide()
        guide.present(self.area, 593., 793., 793.)
        self.assertTrue(guide._shadow_rect().isEmpty())
