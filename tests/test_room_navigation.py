"""Room collision is evaluated in grid coordinates, before projection."""
import unittest

from deskpet.rooms.navigation import FloorPlan, RADIUS
from deskpet.rooms.obstacles import Block


class NavigationTest(unittest.TestCase):
    def setUp(self):
        self.plan = FloorPlan((Block(0, 2., 5., 3., 5., 1.),
                               Block(1, 8., 8.2, 2., 8., 5.)), 12, 10)

    def test_stops_on_both_sides_and_slides_on_diagonal(self):
        self.assertEqual(self.plan.move(4., 7., 0., -5.), (4., 5.+RADIUS))
        self.assertEqual(self.plan.move(4., 1., 0., 6.), (4., 3.-RADIUS))
        x, z = self.plan.move(3., 6., 1., -2.)
        self.assertAlmostEqual(x, 4.)
        self.assertAlmostEqual(z, 5.+RADIUS)
        self.assertEqual(self.plan.move(7., 4., 4., 0.), (8.-RADIUS, 4.))
        self.assertEqual(self.plan.move(10., 4., -4., 0.), (8.2+RADIUS, 4.))

    def test_clearance_and_travelling_companion(self):
        self.assertEqual(self.plan.move(4., 7., 0., -3., feet=1.), (4., 4.))
        self.assertEqual(self.plan.move(7., 4., 4., 0., feet=2.65), (8.-RADIUS, 4.))
        self.assertEqual(self.plan.move(6., 7., 0., -4., companion=-2.), (6., 5.+RADIUS))
        self.assertEqual(self.plan.move(6., 7., 0., -4.), (6., 3.))

    def test_escape_overlapping_props_and_return_to_front(self):
        p = FloorPlan((Block(0, 2., 5., 3., 5., 1.), Block(1, 4., 6., 4., 6., 1.)), 10, 10)
        x, z = p.outside(4.3, 4.3, 0., 1.)
        self.assertTrue(p.clear(x, z))
        self.assertEqual(p.outside(x, z, 0., 1.), (x, z))
        self.assertEqual(p.outside(4.3, 4.3, 1., 1.), (4.3, 4.3))
        x, z = 4., 1.
        path = p.front_route(x, z, .6)
        self.assertGreater(len(path), 1)
        for u, v in reversed(path):
            a, b = p.move(x, z, u-x, v-z)
            self.assertAlmostEqual(a, u)
            self.assertAlmostEqual(b, v)
            self.assertTrue(p.clear(a, b))
            x, z = a, b
        self.assertAlmostEqual(z, 10.)

    def test_sealed_corridor_has_no_ground_route(self):
        p = FloorPlan((Block(0, 0., 12., 5., 6., 4.),), 12, 10)
        self.assertIsNone(p.front_route(5., 1., 1.))
        self.assertEqual(p.front_route(5., 10., 1.), [])
