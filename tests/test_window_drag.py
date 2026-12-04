import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from pet import Amiya
from deskpet.desktop.window_edges import WindowEdge


class DragToWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(directory) / "settings.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.query = self.enterContext(patch("pet.visible_windows"))
        self.overlay = self.enterContext(patch("pet.WindowHighlight")).return_value
        self.pet = Amiya(size=80)
        self.pet.timer.stop()
        self.addCleanup(self.pet.rig.close)
        self.addCleanup(self.pet.close)
        self.pet.mode = "held"
        self.screen = self.pet.display
        area = self.screen.availableGeometry()
        self.x = area.center().x()
        self.y = area.center().y()
        self.host = WindowEdge(12, QRect(area.left()+40, self.y, area.width()-80, 130))
        self.query.return_value = [self.host]

    def hip_at(self, x, y):
        self.pet.root = QPointF(x, y) - self.pet.basis().map(self.pet.rig.hip())

    def release(self, position):
        self.pet.last_cursor = position
        event = QMouseEvent(QMouseEvent.MouseButtonRelease, QPointF(), position,
                            Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        self.pet.mouseReleaseEvent(event)

    def test_strict_height_limit_and_brightness_on_both_sides(self):
        limit = self.screen.geometry().height() * .10
        for sign in (1, -1):
            self.hip_at(self.x, self.y + sign*(limit-.5))
            self.pet.update_window_highlight()
            seat, screen, dim = self.overlay.set_target.call_args.args
            self.assertEqual((seat.window_id, screen), (12, self.screen))
            self.assertEqual((seat.edge_left, seat.edge_right), (self.host.rect.left(), self.host.rect.right()))
            self.hip_at(self.x, self.y + sign*2)
            self.pet.update_window_highlight()
            bright = self.overlay.set_target.call_args.args[2]
            self.assertLess(dim, bright)
            self.hip_at(self.x, self.y + sign*limit)
            self.assertIsNone(self.pet.drag_window_offer())
            self.pet.update_window_highlight()
            self.overlay.clear.assert_called()

    def test_occluder_clips_glow_and_disappearing_host_cancels_drop(self):
        rect = self.host.rect
        front = WindowEdge(9, QRect(rect.left(), self.y-110, rect.width()//2, 140), False)
        self.query.return_value = [front, self.host]
        self.hip_at(rect.right()-100, self.y+5)
        self.pet.update_window_highlight()
        seat, _, _ = self.overlay.set_target.call_args.args
        self.assertGreater(seat.edge_left, front.rect.right())
        self.assertEqual(seat.edge_right, rect.right())
        self.query.return_value = [front]
        self.release(QPointF(rect.right()-100, self.y))
        self.assertEqual(self.pet.mode, "fall")
        self.overlay.clear.assert_called()

    def test_cursor_on_edge_does_not_capture_distant_hips(self):
        self.hip_at(self.x, self.y + self.screen.geometry().height()*.11)
        self.release(QPointF(self.x, self.y))
        self.assertEqual(self.pet.mode, "fall")

    def test_negative_origin_screen_uses_its_full_logical_height(self):
        other = Mock()
        other.geometry.return_value = QRect(-1600, -200, 1600, 1000)
        other.availableGeometry.return_value = QRect(-1600, -165, 1600, 925)
        self.query.return_value = [WindowEdge(7, QRect(-1250, 200, 700, 380))]
        with patch.object(QApplication, "screenAt", return_value=other):
            self.hip_at(-900, 299.)
            self.assertEqual(self.pet.drag_window_offer()[1], other)
            self.query.assert_called_with(wait=False, screen=other)
            self.hip_at(-900, 300.)
            self.assertIsNone(self.pet.drag_window_offer())

    def test_disabled_drag_falls_without_querying_for_windows(self):
        self.hip_at(self.x, self.y)
        self.pet.set_window_seating_enabled(False)
        self.pet.update_window_highlight()
        self.release(QPointF(self.x, self.y))
        self.query.assert_not_called()
        self.overlay.set_target.assert_not_called()
        self.assertEqual(self.pet.mode, "fall")

    def test_release_uses_the_previewed_seat(self):
        self.hip_at(self.x, self.y-30)
        self.pet.update_window_highlight()
        preview = self.overlay.set_target.call_args.args[0]
        self.release(QPointF(self.x, self.y+24))
        self.assertEqual(self.pet.mode, "perch")
        self.assertEqual(self.pet.window_seat, preview)
        self.overlay.clear.assert_called()
