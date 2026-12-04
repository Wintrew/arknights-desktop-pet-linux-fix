import os
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop.window_highlight import WindowHighlight


class WindowHighlightTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_soft_strip_uses_only_the_exposed_edge_and_preserves_the_silhouette(self):
        screen = self.app.primaryScreen()
        center = screen.geometry().center()
        x, y = center.x(), center.y()
        owner = QWidget(None, Qt.Tool | Qt.FramelessWindowHint)
        self.addCleanup(owner.close)
        owner.frame = QImage(8, 8, QImage.Format_ARGB32_Premultiplied)
        owner.frame.fill(Qt.white)
        owner.move(x, y-4)
        light = WindowHighlight(owner, Qt.Tool | Qt.FramelessWindowHint)
        self.addCleanup(light.clear)
        seat = SimpleNamespace(window_id=1, edge_left=x-80, edge_right=x+80, point=QPointF(x, y))
        light.set_target(seat, screen, 1.)
        self.assertEqual(light.geometry(), QRect(x-80, y-8, 161, 17))
        self.assertTrue(light.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(light.testAttribute(Qt.WA_ShowWithoutActivating))
        light.fade.setCurrentTime(light.fade.duration())

        def alpha_at(dx, dy):
            image = light.grab().toImage()
            dpr = image.devicePixelRatio()
            return image.pixelColor(int((80+dx+.5)*dpr), int((8+dy+.5)*dpr)).alpha()

        core = alpha_at(25, 0)
        self.assertGreater(core, alpha_at(25, 3))
        self.assertGreater(alpha_at(25, 3), alpha_at(25, 7))
        self.assertGreater(core, alpha_at(77, 0))
        self.assertEqual(alpha_at(2, 0), 0)
        light.set_target(seat, screen, .15)
        self.assertGreater(alpha_at(25, 0), 0)
        self.assertLess(alpha_at(25, 0), core)
        seat.window_id = 2
        light.set_target(seat, screen, 1.)
        self.assertEqual(light.fade.currentTime(), 0)
        light.clear()
        self.assertFalse(light.isVisible())
        self.assertIsNone(light.target)
