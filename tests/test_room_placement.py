"""Room grid clearance, surface layers, and furniture inventory operations."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from deskpet.rooms import scene, store


def piece(name, location, w, d, h, rotate=False):
    return dict(name=name, location=location, width=w, depth=d, height=h,
                rotate=rotate, type=name)


def item(fid, x=0, y=0, direction=0, pack="home"):
    return dict(pack=pack, id=fid, x=x, y=y, dir=direction)


def room(*items):
    return dict(theme="home", items=list(items))


class PlacementTest(unittest.TestCase):
    def setUp(self):
        meta = {
            "bed": piece("床", "FLOOR", 4, 2, 2, True),
            "cabinet": piece("柜子", "FLOOR", 2, 2, 8),
            "lamp": piece("吊灯", "CEILING", 2, 2, 3),
            "swing": piece("吊椅", "CEILING", 2, 2, 10),
            "shelf": piece("壁柜", "WALL", 2, 2, 2),
            "poster": piece("墙贴", "POSTER", 3, 1, 3),
            "rug": piece("地毯", "CARPET", 3, 2, 1, True),
            "decal": piece("顶贴", "CEILINGDECAL", 3, 3, 1),
            "floor": piece("地板", "NONE", 6, 4, 1),
            "paper": piece("墙纸", "NONE", 6, 1, 10),
        }
        self.enterContext(patch.object(scene, "furniture", return_value=meta))
        self.enterContext(patch.object(scene, "_dimensions", return_value=(6, 4)))

    def test_solids_share_space_across_anchors_and_packs(self):
        bed = item("bed")
        shelf = item("shelf", y=2)
        # Contact at the top of the bed, with a light overhead.
        layout = room(bed, shelf, item("lamp"), item("cabinet", x=4, pack="other"))
        scene.validate_placement(layout)
        with self.assertRaisesRegex(store.RoomError, "壁柜.*床"):
            scene.nudge(layout, 1, 0, 1)
        with self.assertRaisesRegex(store.RoomError, "床.*柜子"):
            scene.nudge(layout, 0, 1, 0)
        with self.assertRaisesRegex(store.RoomError, "吊灯.*柜子"):
            scene.nudge(layout, 2, 3, 0)
        with self.assertRaisesRegex(store.RoomError, "吊椅.*床"):
            scene.validate_placement(room(bed, item("swing")))
        scene.validate_placement(room(item("shelf"), item("bed", y=2)))
        with self.assertRaises(store.RoomError):
            scene.validate_placement(room(item("shelf"), item("bed", y=1)))

    def test_decals_never_block_solids_but_exclude_their_own_layer(self):
        layout = room(item("swing"), item("rug"), item("poster"), item("decal"),
                      item("rug", x=3), item("poster", y=3), item("decal", x=3))
        scene.validate_placement(layout)
        for index, delta in ((4, (-1, 0)), (5, (0, 1)), (6, (-1, 0))):
            with self.subTest(index=index), self.assertRaises(store.RoomError):
                scene.nudge(layout, index, *delta)
        scene.validate_placement(room(item("poster"), item("shelf"), item("decal"), item("lamp", y=2)))
        scene.validate_placement(room(item("rug"), item("bed")))

    def test_rotating_checks_the_clamped_final_footprint_and_excludes_self(self):
        layout = room(item("bed", x=2, y=2), item("cabinet", x=3))
        before = deepcopy(layout)
        with self.assertRaisesRegex(store.RoomError, "柜子"):
            scene.rotate(layout, 0)
        self.assertEqual(layout, before)
        turned = scene.rotate(room(layout["items"][0]), 0)
        self.assertEqual(turned["items"][0], item("bed", x=3, direction=1))
        scene.validate_placement(room(turned["items"][0], item("cabinet", x=1)))
        with self.assertRaises(store.RoomError):
            scene.validate_placement(room(turned["items"][0], item("cabinet", x=2)))

    def test_add_finds_space_rotates_only_if_needed_and_never_overwrites(self):
        first = scene.add(room(), "home", "bed")
        self.assertEqual(first, room(item("bed", 1, 1)))
        layout = room(item("bed"), item("bed", y=2))
        filled = scene.add(layout, "other", "bed")
        self.assertEqual(filled["items"][-1], item("bed", x=4, direction=1, pack="other"))
        scene.validate_placement(filled)
        before = deepcopy(filled)
        with self.assertRaisesRegex(store.RoomError, "空位"):
            scene.add(filled, "other", "bed")
        self.assertEqual(before, filled)
        with_rug = scene.add(filled, "home", "rug")
        scene.validate_placement(with_rug)
        paper = scene.add(scene.add(with_rug, "home", "paper"), "home", "floor")
        changed = scene.add(paper, "other", "paper")
        self.assertEqual(changed["items"], with_rug["items"] + [item("floor"), item("paper", pack="other")])

    def test_legacy_overlap_can_be_repaired_one_pair_at_a_time(self):
        old = room(item("cabinet"), item("cabinet"), item("cabinet"))
        with self.assertRaises(store.RoomError):
            scene.validate_placement(old)
        draft = scene.nudge(old, 1, 2, 0)
        scene.validate_placement(scene.nudge(draft, 2, 4, 0))
