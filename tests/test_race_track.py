"""Geometry of the lap, with no dependency on the test machine's displays."""
import math
import unittest

from deskpet.desktop.race_track import RaceTrack


class RaceTrackTest(unittest.TestCase):
    def assert_course(self, rects, screens, turns, jumps):
        track = RaceTrack(rects)
        self.assertGreater(track.length, 0.)
        for markers, count in ((track.turns, turns), (track.jumps, jumps)):
            self.assertEqual(len(markers), count)
            self.assertEqual(tuple(sorted(set(markers))), markers)
            self.assertTrue(all(0 <= d < track.length for d in markers))
        self.assertEqual(track.sample(0).angle, 0.)
        visited = set()
        for i in range(1250):
            d = i*track.length/1250
            at = track.sample(d)
            left, top, width, height = rects[at.screen]
            self.assertTrue(left <= at.x < left + width and top <= at.y < top + height, at)
            visited.add(at.screen)
            if any(min(abs(d-s), track.length-abs(d-s)) < 1. for s in track.jumps):
                continue
            # Motion is by arc length. The tangent must also point in the direction
            # the stool is actually moving, including around an inside corner.
            a, b = track.sample(d-.01), track.sample(d+.01)
            heading = math.radians(at.angle)
            self.assertAlmostEqual(b.x - a.x, .02*math.cos(heading), places=4)
            self.assertAlmostEqual(b.y - a.y, .02*math.sin(heading), places=4)
        self.assertEqual(visited, screens)
        for d in track.jumps:
            self.assertNotEqual(track.sample(d-.1).screen, track.sample(d+.1).screen)
        return track

    def test_single_display_and_lap_wrap(self):
        track = self.assert_course([(0, 0, 1920, 1040)], {0}, 4, 0)
        self.assertAlmostEqual(track.sample(0).x, 960.)
        self.assertAlmostEqual(track.length, 2*(1920 + 1040 - 4*14 - 4*95) + 2*math.pi*95)
        for bend, degrees in zip(track.turns, (-45., -135., 135., 45.)):
            self.assertAlmostEqual(track.sample(bend).angle, degrees)
        for lap in (-3, -1, 1, 5):
            for d in (-120., 0., 350., *track.turns):
                a, b = track.sample(d), track.sample(d + lap*track.length)
                self.assertAlmostEqual(a.x, b.x)
                self.assertAlmostEqual(a.y, b.y)
                self.assertAlmostEqual(a.angle, b.angle)

    def test_aligned_screens_have_no_extra_turns(self):
        single = RaceTrack([(-1280, 0, 3200, 1080)])
        pair = self.assert_course([(0, 0, 1920, 1080), (-1280, 0, 1280, 1080)], {0, 1}, 4, 0)
        self.assertAlmostEqual(pair.length, single.length)
        self.assertAlmostEqual(pair.sample(0).x, 960.)
        stacked = self.assert_course([(0, 0, 1280, 720), (0, 720, 1280, 800)], {0, 1}, 4, 0)
        self.assertEqual(stacked.sample(0).screen, 1)
        self.assertAlmostEqual(stacked.length, RaceTrack([(0, 0, 1280, 1520)]).length)

    def test_mirrors_and_internal_seams_do_not_extend_the_course(self):
        rect = (0, 0, 960, 640)
        mirror = self.assert_course([rect, rect], {0}, 4, 0)
        self.assertAlmostEqual(mirror.length, RaceTrack([rect]).length)
        tiles = [(x*960, y*640, 960, 640) for x in range(3) for y in range(3) if (x, y) != (1, 1)]
        outer = self.assert_course(tiles, set(range(8)), 4, 0)
        self.assertAlmostEqual(outer.length, RaceTrack([(0, 0, 2880, 1920)]).length)

    def test_offset_l_shaped_and_negative_coordinates(self):
        self.assert_course([(0, 0, 1280, 720), (1280, 0, 1280, 720),
                            (1280, -720, 1280, 720)], {0, 1, 2}, 6, 0)
        self.assert_course([(-1200, -400, 1200, 800), (0, 0, 1280, 960)], {0, 1}, 8, 0)

    def test_small_taskbar_difference_keeps_shared_rail_straight(self):
        track = self.assert_course([(0, 0, 1280, 720), (1280, 2, 1280, 678)], {0, 1}, 4, 0)
        self.assertEqual(track.sample(0).y, track.sample(1280).y)
        self.assertLess(track.sample(0).y, 680)

    def test_dpi_gaps_add_neither_distance_nor_blind_bends(self):
        t = self.assert_course([(0, 25, 1536, 900), (1920, -60, 1920, 1080)], {0, 1}, 8, 2)
        contiguous = RaceTrack([(0, 25, 1536, 900), (1536, -60, 1920, 1080)])
        self.assertAlmostEqual(t.length, contiguous.length)
        self.assertEqual(t.turns, contiguous.turns)
        stacked = self.assert_course([(0, 0, 1280, 720), (0, -1080, 1280, 720)], {0, 1}, 4, 2)
        self.assertAlmostEqual(stacked.length, RaceTrack([(0, 0, 1280, 1440)]).length)

    def test_diagonal_or_one_pixel_bridge_uses_two_visible_circuits(self):
        a = (0, 0, 1280, 720)
        for b in ((1280, 719, 800, 600), (1600, 1120, 800, 600)):
            with self.subTest(b=b):
                track = self.assert_course([a, b], {0, 1}, 8, 2)
                self.assertAlmostEqual(track.length, RaceTrack([a]).length + RaceTrack([b]).length)

    def test_missing_or_zero_size_screen_rejected(self):
        for rects in ([], [(0, 0, 0, 400)], [(0, 0, 1280, -1)]):
            with self.assertRaises(ValueError):
                RaceTrack(rects)
