"""Walking a virtual desktop in Qt's logical coordinates."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import QPointF, QRect

from deskpet.desktop.displays import adjacent_display
from deskpet.desktop.screen_edges import DOWN, LEFT, UP
from pet import Amiya, display_neighbor


class Display:
    def __init__(self, siblings, geometry, area=None):
        """保存虚拟屏幕的完整区域、可用区域及相邻屏幕。"""
        self.siblings = siblings
        self.rect = QRect(*geometry)
        self.area = QRect(*area) if area else self.rect
        siblings.append(self)

    def virtualSiblings(self):
        """返回测试屏幕所在虚拟桌面的屏幕集合。"""
        return self.siblings

    def geometry(self):
        """返回测试屏幕的完整逻辑坐标区域。"""
        return self.rect

    def availableGeometry(self):
        """返回测试屏幕可用于摆放桌宠的逻辑区域。"""
        return self.area


class DisplayTest(unittest.TestCase):
    def test_route_in_both_directions_skips_mirrors(self):
        """验证双向遍历显示屏时会跳过重复的镜像屏。"""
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
        """验证角色能在存在逻辑坐标间隙的屏幕间交接，并在外侧边界转向。"""
        siblings = []
        left = Display(siblings, (0, 0, 1536, 960), (0, 25, 1536, 900))
        right = Display(siblings, (1920, -60, 1920, 1080))
        pet = SimpleNamespace(display=left, facing=1, root=QPointF(1533, 918), wallHit=Mock(),
                              edge_span=lambda: 165, desktop=None, wall_attempt=0, surface=DOWN,
                              orbit_enabled=False, mode="walk")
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
        pet.mode = "walk"
        pet.wallHit.emit.assert_not_called()
        pet.root.setX(61)
        Amiya.walk_across_displays(pet, left.area, 4)
        pet.wallHit.emit.assert_called_once_with(-1)
        self.assertEqual((pet.facing, pet.root.x()), (1, 57))

    def test_orbit_only_crosses_to_a_display_along_its_path(self):
        siblings = []
        base = Display(siblings, (0, 0, 1200, 800))
        stacked = Display(siblings, (-30, -900, 870, 900))
        self.assertIs(adjacent_display(base, UP, QPointF(6, 80)), stacked)
        self.assertIsNone(adjacent_display(base, UP, QPointF(1193, 80)))
        self.assertIsNone(adjacent_display(base, LEFT, QPointF(60, 500)))
