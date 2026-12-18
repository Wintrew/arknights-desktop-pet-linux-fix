"""Solid footprints include lower furniture bodies, even without a jump target."""
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import Mock, patch

from deskpet import ROOT
from deskpet.rooms import obstacles, scene, store, surfaces


def model(*panels, location="FLOOR", kind="DECORATION"):
    data = bytearray()
    parts = []
    for x0, x1, z0, z1, y0, y1, mode in panels:
        parts.append([len(data), 4, 6, "", mode])
        for point in ((x0, y0, z0), (x1, y0, z0), (x1, y1, z1), (x0, y1, z1)):
            data.extend(scene._VERTEX.pack(*point, 0., 0.))
        data.extend(struct.pack("<6I", 0, 1, 2, 0, 2, 3))
    meta = dict(width=6, depth=3, location=location, type=kind, parts=parts)
    return {"furniture": {"item": meta}}, bytes(data)


def layout(*names):
    return {"items": [dict(id="item", pack=name, x=10, y=2, dir=0) for name in names]}


class ObstaclesTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(obstacles._local.cache_clear)

    def test_actual_geometry_rotates_about_layout_origin(self):
        pack = model((1, 4, .5, 1.5, 1, 1, "opaque"),
                     (0, 6, 0, 3, 4, 4, "opaque"),
                     (0, 6, 0, 3, 7, 7, "light"), (0, 6, 0, 3, 0, 0, "shadow"))
        room = layout("a", "a", "a", "a")
        for i, item in enumerate(room["items"]):
            item["dir"] = i
        with patch.object(scene, "_pack", return_value=pack) as read:
            result = obstacles.build(room, ())
        read.assert_called_once()
        expected = [(11, 14, 2.5, 3.5), (11.5, 12.5, 3, 6), (12, 15, 3.5, 4.5), (10.5, 11.5, 4, 7)]
        self.assertEqual(result, tuple(obstacles.Block(i, *rect, 4) for i, rect in enumerate(expected)))

    def test_seat_body_covers_walkable_cushion_and_allows_landing(self):
        seat = model((.5, 5.5, .5, 2.5, 1, 1, "opaque"), (1, 5, .5, .5, 1, 3, "mask"))
        top = surfaces.Surface(0, "沙发", "sofa", 11., 15., 2.75, 4.6, 1.2)
        with patch.object(scene, "_pack", return_value=seat):
            blocks = obstacles.build(layout("seat"), (top,))
        self.assertEqual(blocks, (obstacles.Block(0, 10.5, 15.5, 2.5, 4.6, 1.2),))

    def test_thin_screen_and_low_suspended_seat_but_not_decals_or_wall_art(self):
        panel = (1, 5, 1., 1., 0, 4, "mask")
        packs = dict(wall=model(panel, location="WALL"), rug=model(panel, location="CARPET"),
                     decal=model((0, 6, 0, 3, 0, .1, "opaque")), screen=model(panel),
                     roof=model(panel, location="CEILING"), seat=model(panel, location="CEILING", kind="SEATING"))
        top = surfaces.Surface(5, "吊椅", "chair", 11., 15., 2.5, 4.5, 1.2, False)
        with patch.object(scene, "_pack", side_effect=packs.__getitem__):
            screen, seat = obstacles.build(layout(*packs), (top,))
        self.assertEqual(screen.index, 3)
        self.assertLess(screen.z0, 3.)
        self.assertGreater(screen.z1, 3.)
        self.assertEqual(seat, obstacles.Block(5, 11., 15., 2.5, 4.5, 1.2))

    def test_glass_partition_is_solid_but_glow_on_a_pole_does_not_enlarge_it(self):
        sheet = (0, 6, .5, .5, 0, 3, "blend")
        packs = dict(glass=model(sheet), pole=model(sheet, (2, 2.5, 1, 1.5, 0, 3, "opaque")))
        with patch.object(scene, "_pack", side_effect=packs.__getitem__):
            glass, pole = obstacles.build(layout("glass", "pole"), ())
        self.assertEqual((glass.x0, glass.x1), (10., 16.))
        self.assertEqual((pole.x0, pole.x1), (12., 12.5))

    def test_unavailable_or_empty_layout_keeps_floor_clear(self):
        with patch.object(scene, "_pack", side_effect=store.RoomError("未安装")):
            for room in (None, Mock(), {}, {"items": [None, {}]}, layout("missing")):
                self.assertEqual(obstacles.build(room, ()), ())

    def test_original_simple_room_uses_nine_solid_models(self):
        folder = Path(os.environ.get("ARKNIGHTS_ROOM_PACKS", ROOT/"room-packs/v1"))
        if (folder/"v1").is_dir():
            folder /= "v1"
        theme = "furni_set_s1_01"
        path = folder/(theme+".zip")
        if not path.is_file():
            self.skipTest("Optional room ZIP unavailable")
        with patch.object(store, "pack_path", return_value=path):
            room = scene.default_layout(theme)
            tops = surfaces.build(room)
            blocks = obstacles.build(room, tops)
        self.assertEqual([b.index for b in blocks], list(range(9)))
        for top in tops:
            block = blocks[top.index]
            self.assertEqual(block.height, top.height)
            self.assertTrue(block.x0 <= top.x0 < top.x1 <= block.x1)
            self.assertTrue(block.z0 <= top.z0 < top.z1 <= block.z1)
        self.assertGreater(blocks[6].height, 3.)
        self.assertGreater(blocks[8].z0-blocks[7].z1, 1.5)
