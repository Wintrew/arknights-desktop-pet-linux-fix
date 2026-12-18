"""Furniture contact in model space, independent of the display and raster DLL."""
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from deskpet import ROOT
from deskpet.rooms import scene, store, surfaces


def model(category, panels, name="物件", location="FLOOR"):
    """Encode rectangular mesh faces in the same vertex/index format as a room pack."""
    blob = bytearray()
    parts = []
    for x0, x1, z0, z1, height, mode in panels:
        parts.append([len(blob), 4, 6, "wood.webp", mode, [1.]*4, 0])
        for x, z in ((x0, z0), (x0, z1), (x1, z1), (x1, z0)):
            blob.extend(struct.pack("<5f", x, height, z, 0., 0.))
        blob.extend(struct.pack("<6I", 0, 1, 2, 0, 2, 3))
    meta = dict(name=name, type=category, location=location, parts=parts, width=6, depth=3, height=8)
    return {"furniture": {"model": meta}}, bytes(blob)


def item(pack, direction=0):
    return dict(id="model", pack=pack, x=10, y=2, dir=direction)


class SurfacesTest(unittest.TestCase):
    def setUp(self):
        self.packs = {}
        self.enterContext(patch.object(scene, "_pack", side_effect=self.packs.__getitem__))
        self.addCleanup(surfaces._local.cache_clear)

    def test_cushions_above_base_and_below_armrests(self):
        self.packs["seat"] = model("SEATING", [
            (0, 6, 0, 3, 1, "opaque"),
            (0, 6, 0, .5, 2, "opaque"),
            (0, .5, .5, 3, 2, "opaque"),
            (5.5, 6, .5, 3, 2, "opaque"),
            (.5, 2.95, .5, 3, 1.25, "opaque"),
            (3.05, 5.5, .5, 3, 1.25, "opaque"),
            (0, 6, 0, 3, 3, "shadow"),
            (0, 6, 0, 3, 4, "light"),
        ], "矮沙发")
        found = surfaces.build({"items": [item("seat")]})
        self.assertEqual(found, (surfaces.Surface(0, "矮沙发", "sofa", 10.5, 15.5, 2.5, 5., 1.25),))

    def test_canopy_pillow_and_frame_leave_the_mattress_available(self):
        self.packs["bed"] = model("BEDDING", [
            (0, 6, 0, 3, .8, "opaque"),
            (.5, 6, 0, 3, 1.25, "opaque"),
            (.5, 1.5, .5, 2.5, 1.5, "opaque"),
            (0, .5, 0, 3, 2., "opaque"),
            (0, 6, 0, 3, 6., "opaque"),
        ])
        self.assertEqual(surfaces.build({"items": [item("bed")]}),
                         (surfaces.Surface(0, "物件", "bed", 10.5, 16., 2., 5., 1.25),))

    def test_suspended_and_curved_sofas_allow_sleep_but_not_landing(self):
        self.packs["swing"] = model("SEATING", [
            (1, 5, .5, 2.5, -8.5, "opaque"),
            (0, 6, 0, 3, -.5, "opaque"),
        ], "吊式沙发", "CEILING")
        self.packs["soft"] = model("SEATING", [
            (1, 1.5, .5, 2.5, 1., "opaque"),
            (1.5, 2, .5, 2.5, 1.25, "opaque"),
            (2, 2.5, .5, 2.5, 1., "opaque"),
        ], "软沙发")
        result = surfaces.build({"items": [item("swing"), item("soft")]})
        self.assertEqual(result, (
            surfaces.Surface(0, "吊式沙发", "sofa", 11., 15., 2.5, 4.5, 1.5, False),
            surfaces.Surface(1, "软沙发", "sofa", 11., 12.5, 2.5, 4.5, 1., False)))

    def test_chairs_use_the_seat_instead_of_a_cabin_roof(self):
        self.packs["chair"] = model("SEATING", [
            (1, 4, .5, 2, 1.5, "opaque"),
            (0, 6, 0, 3, 6, "opaque"),
        ], "缆车座椅")
        self.packs["stool"] = model("SEATING", [(1, 2, 1, 2, 1., "opaque")], "圆凳")
        result = surfaces.build({"items": [item("chair", 1), item("stool")]})
        self.assertEqual(result, (
            surfaces.Surface(0, "缆车座椅", "chair", 11., 12.5, 3., 6., 1.5),
            surfaces.Surface(1, "圆凳", "chair", 11., 12., 3., 4., 1.)))

    def test_small_uneven_and_hanging_chairs_are_for_sitting_only(self):
        self.packs["small"] = model("SEATING", [(1, 1.6, 1, 1.6, 1.5, "opaque")], "转椅")
        self.packs["soft"] = model("SEATING", [
            (1, 1.4, 1, 2, 1.5, "opaque"),
            (1.4, 1.8, 1, 2, 1.75, "opaque"),
        ], "软垫椅")
        self.packs["swing"] = model("SEATING", [
            (0, 6, 0, 3, -.25, "opaque"),
            (1, 5, 1, 2, -8., "opaque"),
        ], "野营吊椅", "CEILING")
        result = surfaces.build({"items": [item(k) for k in self.packs]})
        self.assertEqual(len(result), 3)
        self.assertTrue(all(s.kind == "chair" and not s.can_land for s in result))
        self.assertEqual(result[2].height, 2.)

    def test_fold_down_bench_moves_up_the_wall_and_cannot_be_used_at_ceiling_height(self):
        self.packs["bench"] = model("SEATING", [(1, 5, 0, 1, .75, "opaque")], "折凳", "WALL")
        layout = {"items": [item("bench")]}
        self.assertEqual(surfaces.build(layout),
                         (surfaces.Surface(0, "折凳", "chair", 11., 15., 0., 1., 2.75),))
        layout["items"][0]["y"] = 8
        self.assertEqual(surfaces.build(layout), ())

    def test_displaced_stool_uses_actual_pivot_and_drops_outside_room(self):
        self.packs["stool"] = model("SEATING", [(-2.5, -1.5, .5, 1.5, 1.5, "opaque")], "木雕圆凳")
        layout = {"theme": "furni_set_s1_01", "items": [item("stool")]}
        self.assertEqual(surfaces.build(layout),
                         (surfaces.Surface(0, "木雕圆凳", "chair", 7.5, 8.5, 2.5, 3.5, 1.5),))
        layout["items"][0].update(dir=1, y=4)
        self.assertEqual(surfaces.build(layout),
                         (surfaces.Surface(0, "木雕圆凳", "chair", 11.5, 12.5, 1.5, 2.5, 1.5),))
        layout["items"][0].update(y=0)
        self.assertEqual(surfaces.build(layout), ())

    def test_mixed_packs_and_quarter_turns_after_edits(self):
        self.packs["table"] = model("TABLE", [(1, 4, .5, 1.5, 2, "opaque")])
        self.packs["cabinet"] = model("CABINET", [(0, 6, 0, 3, 3, "mask")])
        layout = {"items": [item("table", n) for n in range(4)] + [item("cabinet")]}
        expected = [(11, 14, 2.5, 3.5), (11.5, 12.5, 3, 6), (12, 15, 3.5, 4.5), (10.5, 11.5, 4, 7)]
        result = surfaces.build(layout)
        self.assertEqual([(s.x0, s.x1, s.z0, s.z1) for s in result[:4]], expected)
        self.assertEqual(result[-1], surfaces.Surface(4, "物件", "other", 10, 16, 2, 5, 3))
        layout["items"].pop(0)
        layout["items"][-1].update(x=0, y=4)
        self.assertEqual(surfaces.build(layout)[-1], surfaces.Surface(3, "物件", "other", 0, 6, 4, 7, 3))

    def test_exclude_decor_walls_rails_and_the_gap_between_panels(self):
        for category, location in (("DECORATION", "FLOOR"), ("SEATING", "CEILING"),
                                   ("CARPET", "CARPET"), ("WALLLAMP", "WALL"), ("CABINET", "WALL")):
            self.packs[category] = model(category, [(0, 6, 0, 3, 1, "opaque")], location=location)
        self.packs["rail"] = model("TABLE", [(0, 6, 1, 1.4, 1, "opaque")])
        self.packs["split"] = model("TABLE", [(0, 1, 0, 3, 1, "opaque"), (3, 6, 0, 3, 1, "opaque")])
        result = surfaces.build({"items": [item(k) for k in self.packs]})
        self.assertEqual(result, (surfaces.Surface(6, "物件", "other", 13., 16., 2., 5., 1.),))

    def test_missing_pack_or_plain_control_without_real_layout(self):
        for layout in (None, Mock(), {}, {"items": []}, {"items": [None, {}, item("unknown")]}):
            self.assertEqual(surfaces.build(layout), ())
        with patch.object(scene, "_pack", side_effect=store.RoomError("未安装")):
            self.assertEqual(surfaces.build({"items": [item("absent")]}), ())


class PublishedSurfaceTest(unittest.TestCase):
    def setUp(self):
        self.source = Path(os.environ.get("ARKNIGHTS_ROOM_PACKS", ROOT/"room-packs/v1"))
        if (self.source/"v1").is_dir():
            self.source /= "v1"
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=folder))
        self.addCleanup(surfaces._local.cache_clear)

    def test_every_published_seat_has_a_contact_patch(self):
        if not all((self.source/(tid+".zip")).is_file() for tid in store.catalog()):
            self.skipTest("Set ARKNIGHTS_ROOM_PACKS to the complete optional room library")
        for tid, theme in store.catalog().items():
            store.install(tid, source=self.source/(tid+".zip"))
            layout = scene.default_layout(tid)
            furniture = scene.furniture(tid)
            items = {i["id"]: i for i in layout["items"]}
            layout["items"] = [items.get(fid, dict(pack=tid, id=fid, x=0, y=0, dir=0))
                               for fid, m in furniture.items() if m["type"] == "SEATING"]
            found = surfaces.build(layout)
            self.assertEqual(len(found), len(layout["items"]), tid)
            for seat in found:
                self.assertIn(seat.kind, ("chair", "sofa"), seat)
                self.assertTrue(0 <= seat.x0 < seat.x1 <= theme["width"], seat)
                self.assertTrue(0 <= seat.z0 < seat.z1 <= theme["depth"], seat)
                self.assertTrue(0 < seat.height < 5, seat)
                fid = layout["items"][seat.index]["id"]
                if furniture[fid]["location"] == "CEILING":
                    self.assertFalse(seat.can_land, seat)

    def test_original_simple_home_and_rotated_sofa(self):
        tid = "furni_set_s1_01"
        archive = self.source/(tid+".zip")
        if not archive.is_file():
            self.skipTest("Set ARKNIGHTS_ROOM_PACKS to the optional room ZIP directory")
        store.install(tid, source=archive)
        layout = scene.default_layout(tid)
        result = {s.index: s for s in surfaces.build(layout)}
        self.assertEqual(set(result), {0, 1, 2, 3, 4, 5, 7, 8})
        bed, chair, sofa = result[0], result[3], result[7]
        self.assertEqual((bed.name, bed.kind), ("瓷色大床", "bed"))
        self.assertEqual((chair.name, chair.kind, chair.can_land), ("黑色滚轮靠背椅", "chair", True))
        self.assertAlmostEqual(chair.height, 1.05577, places=4)
        self.assertEqual((chair.x0, chair.x1, chair.z0, chair.z1), (1.7, 2.5, 4.7, 5.5))
        self.assertEqual((sofa.name, sofa.kind), ("纯色矮沙发", "sofa"))
        self.assertAlmostEqual(bed.height, 1.23960, places=4)
        self.assertAlmostEqual(sofa.height, 1.32663, places=4)
        self.assertEqual((bed.x0, bed.x1, bed.z0, bed.z1), (22.5, 29.6, .8, 4.1))
        self.assertEqual((sofa.x0, sofa.x1, sofa.z0, sofa.z1), (13., 19.1, 1., 2.6))
        moved_left = scene.nudge(layout, 7, -4, 0)
        edited = scene.nudge(scene.rotate(moved_left, 7), 7, -2, 2)
        moved = next(s for s in surfaces.build(edited) if s.index == 7)
        x, z = edited["items"][7]["x"], edited["items"][7]["y"]
        self.assertEqual((moved.x0, moved.x1), (x+.4, x+2))
        self.assertEqual((moved.z0, moved.z1), (z+1, z+7.1))
        self.assertEqual(moved.height, sofa.height)
