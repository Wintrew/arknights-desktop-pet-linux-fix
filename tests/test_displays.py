"""Walking a virtual desktop in Qt's logical coordinates."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import QPointF, QRect

from pet import Amiya, display_neighbor


class Display:
    def __init__(self, siblings, geometry, area=None):
        self.siblings = siblings
        self.rect = QRect(*geometry)
        self.area = QRect(*area) if area else self.rect
        siblings.append(self)

    def virtualSiblings(self):
        return self.siblings

    def geometry(self):
        return self.rect

    def availableGeometry(self):
        return self.area


class DisplayTest(unittest.TestCase):
    def test_route_in_both_directions_skips_mirrors(self):
        siblings = []
        left = Display(siblings, (-1600, 30, 1600, 900))
        top = Display(siblings, (125, -1000, 1100, 1000))
        bottom = Display(siblings, (0, 0, 1920, 1080))
        mirror = Display(siblings, (0, 0, 1920, 1080))
        self.assertIs(display_neighbor(left, 1), top)
        self.assertEqual(display_neighbor(top, 1).geometry(), bottom.geometry())
        self.assertIs(display_neighbor(bottom, -1), top)
        self.assertIs(display_neighbor(top, -1), left)
        self.assertIsNone(display_neighbor(left, -1))
        self.assertIsNone(display_neighbor(mirror, 1))

    def test_stride_across_logical_gap_and_outer_wall(self):
        siblings = []
        left = Display(siblings, (0, 0, 1536, 960), (0, 25, 1536, 900))
        right = Display(siblings, (1920, -60, 1920, 1080))
        pet = SimpleNamespace(display=left, facing=1, root=QPointF(1533, 918), wallHit=Mock(),
                              edge_span=lambda: 165, desktop=None, wall_attempt=0)
        Amiya.walk_across_displays(pet, left.area, 5.5)
        self.assertIs(pet.cross_target, right)
        self.assertEqual(Amiya.project_root(pet, left.area, right.area), QPointF(1922.5, right.area.bottom()-6))
        pet.display = right
        pet.root = QPointF(1922.5, right.area.bottom()-6)
        pet.facing = -1
        Amiya.walk_across_displays(pet, right.area, 5.5)
        self.assertIs(pet.cross_target, left)
        self.assertEqual(Amiya.project_root(pet, right.area, left.area), QPointF(1533, 918))
        pet.display = left
        pet.wallHit.emit.assert_not_called()
        pet.root.setX(61)
        Amiya.walk_across_displays(pet, left.area, 4)
        pet.wallHit.emit.assert_called_once_with(-1)
        self.assertEqual((pet.facing, pet.root.x()), (1, 57))
