import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from file_portal import FilePortal
from pet import Amiya


class FilePortalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pet(self, size, owner=""):
        pet = Amiya("阿米娅", size, owner=owner)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        return pet

    def test_two_sides_of_the_same_stride_and_verified_visit_lifetime(self):
        home = self.pet(60)
        guest = self.pet(60, "文件主人")
        completed = []
        home.walkedOut.connect(lambda: completed.append(True))
        home.start_portal_exit(1)
        guest.start_portal_entry(1, home.rig.walk_phase(), home.display)
        for pet in (home, guest):
            pet.timer.stop()
        self.assertFalse(home.body_region.isEmpty())
        self.assertTrue(guest.body_region.isEmpty())
        start = home.rig.walk_phase()
        shared_frames = []
        for _ in range(200):
            home.advance_portal(.04)
            guest.advance_portal(.04)
            if not home.portal:
                break
            self.assertIsNotNone(guest.portal)
            self.assertAlmostEqual(home.root.x()-home.portal.x, guest.root.x()-guest.portal.x)
            if not home.body_region.isEmpty() and not guest.body_region.isEmpty():
                left = home.body_region.boundingRect().translated(home.pos())
                right = guest.body_region.boundingRect().translated(guest.pos())
                self.assertLessEqual(left.right(), home.portal.x)
                self.assertGreaterEqual(right.left(), guest.portal.x-1)
                shared_frames.append((left.width(), right.width()))
        self.assertGreater(len(set(shared_frames)), 4)
        self.assertNotAlmostEqual(guest.rig.walk_phase(), start)
        self.assertEqual(completed, [True])
        self.assertTrue(home.isHidden())
        self.assertFalse(home.timer.isActive())
        self.assertEqual(guest.mode, "walk")
        self.assertIsNone(guest.portal)
        self.assertFalse(guest.isHidden())

    def test_near_wall_points_inward_recall_cancels_and_light_tapers(self):
        pet = self.pet(100)
        pet.show()
        area = pet.display.availableGeometry()
        pet.root.setX(area.right()-5)
        pet.facing = 1
        pet.start_portal_exit()
        pet.timer.stop()
        self.assertEqual(pet.facing, -1)
        self.assertTrue(area.left() < pet.portal.x < area.right()-50)
        for _ in range(10):
            pet.advance_portal(.04)
        image = QImage(pet.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        pet.portal.paint(painter, pet)
        painter.end()
        box = pet.portal.bounds(pet)
        x, y = box.center().x(), box.center().y()
        self.assertGreater(image.pixelColor(x,y).alpha(), image.pixelColor(x+9,y).alpha())
        self.assertGreater(image.pixelColor(x+9,y).alpha(), image.pixelColor(x+25,y).alpha())
        self.assertGreater(image.pixelColor(x,y).alpha(), image.pixelColor(x,box.top()+1).alpha())
        pet.enter_screen(0)
        pet.timer.stop()
        self.assertIsNone(pet.portal)
        self.assertIsNone(pet.return_portal_x)
        self.assertEqual(pet.mode, "walk")
        self.assertFalse(pet.isHidden())

    def test_plane_clamps_to_negative_desktop_coordinates(self):
        area = QRect(-1600,-100,1600,900)
        door = FilePortal(area,-1650,-1,210,True)
        self.assertTrue(area.left() < door.x < area.left()+25)
        self.assertEqual(door.bottom, area.bottom()-2)
