"""Temporary fullscreen hiding keeps parcels, transfers and pickup state intact."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, QSettings
from PySide6.QtWidgets import QApplication

from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class FullscreenFilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        prefs = QSettings(str(folder / "test.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=prefs))
        self.home = Amiya("阿米娅", size=60)
        self.desk = RoamingDesktop(self.home, identity_directory=folder)
        self.addCleanup(self.desk.close)
        self.home.timer.stop()
        self.home.show()
        self.files = self.desk.files
        self.path = folder / "note.txt"
        self.path.write_bytes(b"keep")

    def fullscreen(self, enabled):
        screens = (self.home.display,) if enabled else ()
        with patch("deskpet.network.roaming_ui.fullscreen_screens", return_value=screens):
            self.desk.set_show_in_fullscreen(False)

    def test_packet_and_its_shelf_reappear_until_the_pet_actually_leaves(self):
        self.assertTrue(self.files.drop(self.home, [self.path]))
        item, = self.files.parcels
        self.files.drop_from_hand(self.home)
        packet = self.files.fallen_packets[self.home]
        for _ in range(30):
            packet.advance(.04)
        self.assertTrue(packet.on_floor)
        self.files.position()
        anchor = packet.grip_position()
        self.assertTrue(packet.isVisible() and item.shelf.isVisible())
        self.fullscreen(True)
        self.assertIs(self.files.fallen_packets[self.home], packet)
        self.assertFalse(packet.isVisible())
        self.assertFalse(item.shelf.isVisible())
        self.assertFalse(self.home.rig.carrying)
        self.fullscreen(False)
        self.assertTrue(packet.isVisible() and item.shelf.isVisible())
        self.assertEqual(packet.grip_position(), anchor)
        self.home.hide()
        self.files.position()
        self.assertNotIn(self.home, self.files.fallen_packets)
        self.assertIs(self.files.parcel_in_hand(self.home), item)

    def test_file_shelf_hides_without_cancelling_an_active_drag(self):
        self.assertTrue(self.files.drop(self.home, [self.path]))
        item, = self.files.parcels
        with patch.object(item.shelf, "dragging", True):
            self.fullscreen(True)
            self.assertTrue(item.shelf.isVisible())
        self.files.position()
        self.assertFalse(item.shelf.isVisible())
        self.fullscreen(False)
        self.assertTrue(item.shelf.isVisible())
        self.assertEqual(item.paths, (self.path,))
        self.assertEqual(self.path.read_bytes(), b"keep")

    def test_receiving_shelf_follows_delivery_screen_and_progress_keeps_advancing(self):
        other = Mock()
        other.availableGeometry.return_value = QRect(1000, 0, 900, 600)
        item = self.files.new_parcel(self.home)
        item.landing_screen, item.state, item.job = other, "receiving", "job"
        self.files.jobs[item.job] = item
        self.files.refresh(item)
        with patch.object(QApplication, "screens", return_value=[self.home.display, other]):
            self.fullscreen(True)
            self.assertTrue(item.shelf.isVisible())
            self.desk.hidden_screens = (other,)
            self.files.position()
            self.assertFalse(item.shelf.isVisible())
            self.files.progress(item.job, 3, 4)
            self.fullscreen(False)
            self.assertTrue(item.shelf.isVisible())
            self.assertEqual(item.shelf.progress, .75)
            self.assertEqual(item.state, "receiving")
