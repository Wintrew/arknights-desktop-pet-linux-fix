"""Room camera invariants and optionally the locally staged distribution packs."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QImage, QRegion
from PySide6.QtWidgets import QApplication

from deskpet import ROOT
from deskpet.rooms import raster, scene, store
from deskpet.rooms.viewport import Camera, Room, open_selected


class CameraTest(unittest.TestCase):
    def test_narrow_screen_entry_does_not_recentre_other_residents(self):
        for x in (199., 599.):
            cam = Camera(QRect(0, 0, 800, 800), 46)
            self.assertAlmostEqual(cam.follow(x, 0, 0, 32), x)
            self.assertAlmostEqual(cam.follow(x, 0, 0, 32), x)
            self.assertAlmostEqual(cam.follow(x, 400-x, 0, 32), 400.)
            self.assertAlmostEqual(cam.follow(400, 45, 0, 32), 400.)

    def test_portrait_tracks_in_room_coordinates_and_eases_both_ways(self):
        area = QRect(-760, 35, 720, 1230)
        cam = Camera(area, 34)
        x = cam.follow(-400, 0, 0, 40)
        self.assertEqual(x, -400)
        start = cam.left
        cam.advance(.02, True)
        self.assertLess(cam.zoom, 1.)
        self.assertGreater(cam.zoom, .84)
        for _ in range(60):
            cam.advance(.02, True)
        self.assertAlmostEqual(cam.zoom, .84)
        x = cam.follow(x, 60, .5, 40)
        self.assertEqual(x, -400)
        self.assertLess(cam.left, start+(1200-cam.width)/2)
        u = cam.u
        cam.advance(.12, False)
        self.assertEqual(cam.zoom, .84)
        cam.advance(.06, True)
        cam.advance(.18, False)
        self.assertEqual(cam.zoom, .84)
        for _ in range(90):
            cam.advance(.02, False)
            x = cam.follow(x, 0, .5, 40)
        self.assertEqual(cam.zoom, 1.)
        self.assertAlmostEqual(cam.u, u)
        x = cam.follow(x, 5000, 0, 40)
        self.assertLessEqual(x, area.right()-39)
        self.assertAlmostEqual(cam.left+cam.width, area.right()+1)
        self.assertAlmostEqual(cam.follow(x, -5000, 0, 40), area.left()+.035*cam.width+40)
        self.assertEqual(cam.left, area.left())

    def test_normal_and_ultrawide_do_not_zoom_on_movement(self):
        cam = Camera(QRect(0, 0, 1707, 912), 34)
        cam.advance(.3, True)
        self.assertAlmostEqual(cam.scale, 1.)
        self.assertAlmostEqual(cam.span, scene.SPAN*1707)
        cam.follow(853.5, 0, 0, 22)
        cam.resize(QRect(40, 0, 3400, 912))
        cam.advance(.5, True)
        self.assertEqual(cam.zoom, 1.)
        self.assertAlmostEqual(cam.follow(0, 0, .5, 20), 1740)
        self.assertAlmostEqual(cam.left, 1740-1707/2)
        self.assertAlmostEqual(Camera(cam.area, 46).scale, 34/46)

    def test_room_horizon_is_lower_than_desktop_but_above_the_ceiling(self):
        horizon = scene.SPAN/(1-scene.FAR_SCALE)
        self.assertLess(horizon, .28*912/1707/(1-.60))
        self.assertGreater(horizon, 10*scene.NEAR/34)
        self.assertAlmostEqual(scene._scale(0, 10), scene.FAR_SCALE)
        self.assertAlmostEqual(scene._distance(scene._scale(10, 10)), 0.)

    def test_projection_and_drag_are_inverses_at_different_heights(self):
        for _, far, span in scene.VIEWS:
            cam = Camera(QRect(0, 0, 1500, 950), 34, far_scale=far, span=span)
            cam.u = .25
            scale = scene._scale(4., 10., far)
            t = scene._distance(scale, far)
            x = cam.follow(0., 0., t, 0.)
            self.assertAlmostEqual(x, cam.actor_x(t))
            self.assertAlmostEqual(x, cam.width*(.5-.25*scene.NEAR*scale))
            for location in ("FLOOR", "WALL", "CEILING"):
                meta = dict(location=location, width=2, depth=2, height=2)
                item = dict(x=2, y=1, dir=0)
                layout = dict(theme="furni_set_s1_01", items=[item])
                center = {"WALL": (1, 1, 0), "CEILING": (1, -1, 1), "FLOOR": (1, 0, 1)}[location]

                def project(pos):
                    raw = scene._VERTEX.pack(*center, 0., 0.)
                    v = scene._vertices(raw, pos, meta, 34, 10, cam.width, 520, far, cam.span)
                    return scene._VERTEX.unpack(v)[:2]

                x0, y0 = project(item)
                goal = dict(item, x=12, y=6)
                x1, y1 = project(goal)
                with patch.object(scene, "_metadata", return_value=meta):
                    moved = scene.move(layout, 0, x1-x0, y1-y0, cam.width, far_scale=far, span=span)
                self.assertEqual(moved["items"][0], goal)

    def test_bounds_include_only_visible_pixels(self):
        image = QImage(4, 3, QImage.Format_RGB32)
        ids = bytearray(24)
        for i in (2, 8, 9):
            ids[i*2] = 128
        frame = scene.Frame(image, bytearray(12), ids, 0.)
        self.assertEqual(frame.bounds(127), QRect(0, 0, 3, 3))
        self.assertEqual(frame.pick(1, 2), 127)
        self.assertEqual(frame.pick(3, 2), -1)
        self.assertTrue(frame.bounds(2).isEmpty())


class PublishedRoomsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=folder))
        self.source = Path(os.environ.get("ARKNIGHTS_ROOM_PACKS", ROOT/"room-packs/v1"))
        if (self.source/"v1").is_dir():
            self.source /= "v1"

    def install(self, tid):
        archive = self.source / (tid+".zip")
        if not archive.is_file():
            self.skipTest("Set ARKNIGHTS_ROOM_PACKS to the optional room ZIP directory")
        store.install(tid, source=archive)

    def test_every_catalog_entry_has_an_offline_preview(self):
        for tid in store.catalog():
            self.assertFalse(QImage(str(store.preview_path(tid))).isNull(), tid)

    def test_occlusion_cache_tracks_camera_bounds_depth_and_frame(self):
        target = QRect(50, 10, 24, 32)
        image = QImage(120, 60, QImage.Format_RGBA8888)
        frame = scene.Frame(image, bytearray(120*60), bytearray(), 50.)
        with patch.object(scene, "render", return_value=frame):
            room = Room(dict(theme="furni_set_s1_01", items=[]), QRect(0, 0, 800, 600), 1)
        room.rect = QRectF(image.rect())
        with patch.object(raster, "occluded", wraps=raster.occluded) as mask:
            first = room.occluded(target, .5)
            self.assertFalse(first.isEmpty())
            first.translate(100, 0)
            self.assertNotEqual(first, room.occluded(target, .5))
            self.assertEqual(mask.call_count, 1)
            target.translate(3, 0)
            room.occluded(target, .5)
            room.rect.translate(3, 0)
            room.occluded(target, .5)
            room.occluded(target, .8)
            room.frame = scene.Frame(image, bytearray([255])*(120*60), bytearray(), 50.)
            self.assertTrue(room.occluded(target, .8).isEmpty())
            self.assertEqual(mask.call_count, 5)

    def test_every_original_layout_can_be_applied_without_exceptions(self):
        if not all((self.source/(tid+".zip")).is_file() for tid in store.catalog()):
            self.skipTest("Set ARKNIGHTS_ROOM_PACKS to the complete optional room library")
        with patch.object(store, "pack_path", side_effect=lambda tid: self.source/(tid+".zip")):
            for tid in store.catalog():
                with self.subTest(theme=tid):
                    scene.validate_placement(scene.default_layout(tid))

    def test_drag_tracks_an_overlapping_sofa_until_release(self):
        tid = "furni_set_s1_01"
        self.install(tid)
        original = scene.default_layout(tid)
        frame = scene.render(original, 840)
        drag = scene.Drag(original, frame, 7)
        self.assertFalse(drag.update(-66, 0, 840, 840))
        valid = drag.layout
        valid_frame = drag.frame
        self.assertNotEqual(valid, original)
        for dx in (60, 90):
            self.assertIn("重叠", drag.update(dx, 30, 840, 840))
            self.assertIs(drag.layout, valid)
            self.assertEqual(drag.frame.blocked_index, 7)
            self.assertFalse(drag.frame.bounds(7).isEmpty())
            if dx == 60:
                first = drag.frame.bounds(7)
            else:
                self.assertGreater(drag.frame.bounds(7).left(), first.left())
        self.assertFalse(drag.update(-66, 0, 840, 840))
        self.assertIs(drag.frame, valid_frame)
        self.assertTrue(drag.update(60, 30, 840, 840))
        drag.finish()
        self.assertIs(drag.layout, valid)
        self.assertIs(drag.frame, valid_frame)
        self.assertEqual(drag.frame.blocked_index, -1)

    def test_drag_reuses_background_and_matches_full_renders_including_hit_maps(self):
        for tid, index in (("furni_set_s1_01", 7), ("furniM_set_amiya", 0)):
            self.install(tid)
            layout = scene.default_layout(tid)
            width = 640
            origin = scene.render(layout, width)
            drag = scene.Drag(layout, origin, index)
            for n, (dx, dy) in enumerate(((-50, 0), (65, 20), (95, -10), (130, 38), (0, 0))):
                with self.subTest(theme=tid, x=dx, y=dy):
                    with patch.object(scene, "_vertices", wraps=scene._vertices) as project:
                        reason = drag.update(dx, dy, width, width)
                        if n:
                            self.assertTrue(all(c.args[1]["id"] == layout["items"][index]["id"]
                                                for c in project.call_args_list))
                    expected = scene.render(drag.blocked or drag.layout, width,
                                            foreground=index if reason else -1)
                    self.assertTrue(drag.frame.image == expected.image)
                    self.assertTrue(drag.frame.depth == expected.depth)
                    self.assertTrue(drag.frame.ids == expected.ids)
                    with patch.object(scene, "render", side_effect=AssertionError("same cell redrawn")):
                        drag.update(dx, dy, width, width)

    def test_drag_only_reuses_origin_pixels_at_matching_size_and_projection(self):
        tid = "furni_set_s1_01"
        self.install(tid)
        layout = scene.default_layout(tid)
        frame = scene.render(layout, 840)
        for width, projection in ((840, {}), (640, {}), (840, {"far_scale": .76})):
            with self.subTest(width=width, projection=projection):
                drag = scene.Drag(layout, frame, 7)
                with patch.object(raster, "draw", wraps=raster.draw) as draw:
                    reason = drag.update(-66, 0, 840, width, **projection)
                first = draw.call_args_list[0].kwargs
                if width == 840 and not projection:
                    self.assertIs(first["background"][0], frame.image)
                    self.assertLess(first["clip"].width(), width)
                else:
                    self.assertIsNone(first.get("background"))
                expected = scene.render(drag.blocked or drag.layout, width,
                                        foreground=7 if reason else -1, **projection)
                self.assertEqual(drag.frame, expected)
        self.assertEqual(frame, scene.render(layout, 840))

    def test_original_layout_to_personal_layout_to_desktop(self):
        first, second = "furni_set_s1_01", "furni_set_s1_02"
        self.install(first)
        self.install(second)
        layout = scene.default_layout(first)
        self.assertEqual(len(layout["items"]), 16)
        sofa = 7
        frame = scene.render(layout, 840)
        bounds = frame.bounds(sofa)
        self.assertEqual(frame.pick(bounds.center().x(), bounds.center().y()), sofa)
        with self.assertRaisesRegex(store.RoomError, "纯色矮沙发.*重叠"):
            scene.move(layout, sofa, 60, 30, 840)
        with self.assertRaisesRegex(store.RoomError, "纯色直角茶几"):
            scene.rotate(layout, sofa)
        draft = scene.move(layout, sofa, -66, 0, 840)
        self.assertNotEqual(draft, layout)
        rotated = scene.rotate(draft, sofa)
        self.assertNotEqual(rotated["items"][sofa]["dir"], draft["items"][sofa]["dir"])
        light = scene.move(rotated, 13, -5000, 0, 840)
        self.assertEqual(light["items"][13]["x"], 0)
        self.assertEqual(light["items"][14], layout["items"][14])
        fid = next(k for k, meta in scene.furniture(second).items() if meta["type"] == "FLOOR")
        mixed = scene.add(light, second, fid)
        self.assertEqual(len(mixed["items"]), len(layout["items"]))
        with self.assertRaises(store.RoomError):
            scene.add(mixed, "furniM_set_basicRoom", fid)
        store.save_layout("客厅", mixed)
        store.select(store.layouts()["客厅"])
        room = open_selected(QRect(0, 0, 800, 1180), 1.)
        room.camera.follow(400, 0, .5, 15)
        room.position(1174)
        self.assertAlmostEqual(room.rect.center().x(), 400)
        self.assertFalse(room.occluded(room.rect.toAlignedRect(), .8).isEmpty())
        self.assertEqual(scene.default_layout(first), layout)
        store.select(None)
        self.assertIsNone(open_selected(QRect(), 1.))


class HiddenOperatorTest(unittest.TestCase):
    """家具可以挡住干员的一部分，但不能让整个人从桌面上消失。"""

    def test_furniture_may_not_swallow_the_whole_operator(self):
        from pet import visible_occlusion

        body = QRegion(10, 10, 40, 100)
        self.assertTrue(visible_occlusion(body, body).isEmpty())
        self.assertTrue(visible_occlusion(QRegion(10, 10, 40, 96), body).isEmpty())
        half = QRegion(10, 10, 40, 50)
        self.assertEqual(visible_occlusion(half, body), half)
        self.assertTrue(visible_occlusion(QRegion(), body).isEmpty())
