"""Check perspective sampling, editing IDs and character depth independently of the packs."""
import os
import struct
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, QRectF, QSize
from PySide6.QtGui import QColor, QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication

from deskpet.rooms.raster import draw, occluded, outline, project
from deskpet.rooms.scene import Frame, paint_selection


def quad(color, t=.5, *, item=1, mode="opaque", cutoff=0., tint=(1., 1., 1., 1.)):
    texture = QImage(1, 1, QImage.Format_ARGB32)
    texture.fill(QColor(*color))
    vertices = struct.pack("<20f", 0, 0, t, 0, 0, 4, 0, t, 1, 0,
                           4, 4, t, 1, 1, 0, 4, t, 0, 1)
    indices = struct.pack("<6I", 0, 1, 2, 0, 2, 3)
    return vertices, indices, texture, item, mode, cutoff, tint


class RoomRasterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_glow_fades_outside_the_visible_edge_and_leaves_the_middle_clear(self):
        size, crop = QSize(80, 52), QRect(8, 4, 64, 44)
        # Both IDs share their low byte. Only one of them is selected.
        ids = bytearray(struct.pack("<H", 5)*80*52)
        for y in range(12, 40):
            start = (80*y+24)*2
            ids[start:start+64] = struct.pack("<H", 517)*32
        before = bytes(ids)
        for scale in (.5, 1., 2.):
            image = outline(ids, size, crop, 517, scale)
            edge = image.pixelColor(15, 22)
            self.assertGreater(edge.red(), edge.blue())
            self.assertGreater(edge.green(), edge.blue())
            self.assertGreater(edge.alpha(), image.pixelColor(12, 22).alpha())
            self.assertGreater(image.pixelColor(12, 22).alpha(), image.pixelColor(0, 22).alpha())
            self.assertEqual(image.pixelColor(32, 22).alpha(), 0)
            self.assertEqual(edge, image.pixelColor(48, 22))
        self.assertEqual(ids, before)

    def test_outline_rejects_invalid_tiles_and_has_no_edge_for_a_missing_item(self):
        size = QSize(4, 4)
        ids = bytearray(32)
        self.assertEqual(outline(ids, size, QRect(0, 0, 4, 4), 1, .05).pixel(1, 1), 0)
        for crop in (QRect(), QRect(1, 1, 4, 4), QRect(-1, 0, 2, 2)):
            with self.assertRaises(ValueError):
                outline(ids, size, crop, 1, 1.)
        with self.assertRaises(ValueError):
            outline(ids[:-1], size, QRect(0, 0, 3, 3), 1, 1.)

    def test_blocked_glow_turns_red_without_changing_falloff_or_recolouring_the_item(self):
        base = QImage(64, 48, QImage.Format_RGBA8888_Premultiplied)
        base.fill(QColor("white"))
        ids = bytearray(64*48*2)
        for y in range(8, 40):
            ids[(y*64+16)*2:(y*64+48)*2] = struct.pack("<H", 1)*32

        def paint(blocked):
            overlay = QImage(base.size(), base.format())
            overlay.fill(0)
            frame = Frame(base, bytearray(64*48), ids, 0., blocked)
            painter = QPainter(overlay)
            paint_selection(painter, frame, 0, QRectF(overlay.rect()))
            painter.end()
            return overlay

        yellow, red = paint(-1), paint(0)
        self.assertGreater(yellow.pixelColor(15, 20).green(), 180)
        edge = red.pixelColor(15, 20)
        self.assertGreater(edge.red(), 240)
        self.assertLess(max(edge.green(), edge.blue()), 85)
        self.assertGreater(edge.alpha(), red.pixelColor(11, 20).alpha())
        self.assertEqual(red.pixelColor(32, 20).alpha(), 0)
        self.assertEqual(bytes(yellow.constBits())[3::4], bytes(red.constBits())[3::4])
        self.assertEqual(base.pixelColor(15, 20), QColor("white"))

    def test_blocked_drag_draws_in_front_but_keeps_the_models_own_depth_test(self):
        cover = quad((255, 0, 0), .2, item=1)
        front = quad((0, 255, 0), .6, item=2)
        back = quad((0, 0, 255), .9, item=2)
        batches = [front, cover, back]
        image, _, ids = draw(4, 4, batches, foreground=2)
        self.assertEqual(image.pixelColor(2, 2), QColor(0, 255, 0))
        self.assertEqual(ids, struct.pack("<H", 2)*16)
        normal, _, picks = draw(4, 4, batches)
        self.assertEqual(normal.pixelColor(2, 2), QColor("red"))
        self.assertEqual(picks, struct.pack("<H", 1)*16)

    def test_nearest_item_wins_regardless_of_draw_order_and_clipping(self):
        near = quad((255, 0, 0), .25, item=517)
        far = quad((0, 0, 255), .75, item=1)
        for order in ([near, far], [far, near]):
            image, depth, ids = draw(3, 3, order)
            self.assertEqual(depth, bytes([64]) * 9)
            self.assertEqual(ids, struct.pack("<H", 517) * 9)
            self.assertEqual(image.pixelColor(1, 1), QColor("red"))

    def test_clipped_replay_clears_old_alpha_and_preserves_background_outside_region(self):
        wall = quad((20, 40, 60), .9, item=0, mode="wall")
        glass = quad((200, 120, 20, 130), .4, item=2, mode="blend")
        opaque = quad((240, 90, 40), .7, item=1)
        base = draw(4, 4, [wall, glass])
        expected = draw(4, 4, [wall, opaque, glass])
        area = QRect(-1, 1, 4, 2)
        result = draw(4, 4, [wall, opaque, glass], background=base, clip=area)
        for i in range(16):
            x, y = i % 4, i // 4
            source = expected if area.contains(x, y) else base
            self.assertEqual(result[0].pixel(x, y), source[0].pixel(x, y))
            self.assertEqual(result[1][i], source[1][i])
            self.assertEqual(result[2][i*2:i*2+2], source[2][i*2:i*2+2])
        self.assertEqual(base, draw(4, 4, [wall, glass]))

    def test_native_projection_preserves_uv_and_grid_rotation(self):
        raw = struct.pack("<5f", 1., 1.25, .5, .25, .75)
        for direction, (x, z) in enumerate(((1., .5), (1.5, 1.), (3., 1.5), (.5, 3.))):
            projected = project(raw, direction, 4, 2, 5, 3, 2, 500, 17, 10, 24, 380, .68, 90)
            scale = 1/(1+(1-(z+2)/10)*(1/.68-1))
            t = (1-scale)/(1-.68)
            expected = struct.pack("<5f", 500+(x+5-17)*24*scale, 380-90*t-4.25*24*scale, t, .25, .75)
            self.assertEqual(projected, expected)
        with self.assertRaises(ValueError):
            project(raw[:-1], 0, 4, 2, 5, 3, 2, 500, 17, 10, 24, 380, .68, 90)

    def test_shell_and_overlays_do_not_block_the_player(self):
        wall = quad((90, 100, 110), .6, mode="wall")
        for batch in (wall, quad((128, 128, 128), .7, mode="floor"), quad((10, 20, 30), mode="frame")):
            image, depth, ids = draw(4, 4, [batch])
            self.assertEqual(depth, bytes([255]) * 16)
            self.assertEqual(ids, bytes(32))
            self.assertEqual(image.pixelColor(0, 0).alpha(), 255)
        chair = quad((200, 160, 120), .5, item=2)
        shade = quad((128, 128, 128), .4, mode="shadow")
        light = quad((10, 20, 30), .3, mode="light")
        image, depth, ids = draw(4, 4, [wall, chair, shade, light])
        self.assertEqual(image.pixelColor(0, 0).getRgb(), (110, 100, 90, 255))
        self.assertEqual(depth, bytes([128]) * 16)
        self.assertEqual(ids, struct.pack("<H", 2) * 16)

    def test_transparent_pixels_and_cutouts(self):
        empty, depth, ids = draw(1, 1, [])
        self.assertEqual(empty.pixelColor(0, 0).alpha(), 0)
        self.assertEqual((depth[0], ids[0]), (255, 0))
        behind = quad((0, 0, 255), .75, item=4)
        front = quad((255, 0, 0, 128), .25, mode="mask", cutoff=.8)
        image, depth, ids = draw(4, 4, [behind, front])
        self.assertEqual(image.pixelColor(1, 1), QColor("blue"))
        self.assertEqual((depth[0], ids[0]), (191, 4))
        blend = quad((255, 0, 0, 128), .25, mode="blend")
        image, depth, ids = draw(4, 4, [behind, blend])
        # A glass divider stays selectable without hiding a sitter behind it.
        self.assertEqual((depth[0], ids[0]), (191, 1))
        # Both triangles must include their shared edge just once.
        for i in range(4):
            self.assertEqual(image.pixelColor(i, i).getRgb(), (128, 0, 127, 255))

    def test_light_volume_preserves_surface_detail_on_both_sides(self):
        base = quad((190, 150, 110), item=3)
        ramp = QImage(16, 1, QImage.Format_RGBA8888)
        for i in range(16):
            ramp.setPixelColor(i, 0, QColor(255, 255, 255, 17*i))
        # Opposing points on the sphere should have equal brightness.
        layers = []
        for u in (.25, .75):
            vertices = b"".join(struct.pack("<5f", x, y, .2, u, .5)
                                for x, y in ((0, 0), (4, 0), (4, 4), (0, 4)))
            layers.append((vertices, base[1], ramp, 4, "light", 0., (1, 1, 1, 1)))
        front = draw(4, 4, [base, layers[0]])[0].pixelColor(1, 1)
        back = draw(4, 4, [base, layers[1]])[0].pixelColor(1, 1)
        self.assertEqual(front, back)
        image, _, ids = draw(4, 4, [base, *layers])
        self.assertTrue(190 < front.red() < image.pixelColor(1, 1).red() < 255)
        self.assertEqual(ids, struct.pack("<H", 3) * 16)

    def test_uv_interpolation_uses_perspective_and_bilinear_weights(self):
        tex = QImage(2, 1, QImage.Format_RGBA8888)
        tex.setPixelColor(0, 0, QColor("black"))
        tex.setPixelColor(1, 0, QColor("white"))
        vertices = struct.pack("<15f", 0, 0, 0, .25, .5, 3, 0, 1, .75, .5, 0, 3, 0, .25, .5)
        indices = struct.pack("<3I", 0, 1, 2)
        for far in (.45, .60, .68, .85, 1.):
            # Use an unlit surface to check the interpolated colour directly.
            batch = vertices, indices, tex, 1, "blend", 0, (1, 1, 1, 1)
            image, depth, _ = draw(3, 3, [batch], far_scale=far)
            # At x=1.5, equal screen weights become .5*far / (.5 + .5*far).
            self.assertAlmostEqual(image.pixelColor(1, 0).red(), far/(1+far)*255, delta=1)
            self.assertAlmostEqual(depth[1], 128, delta=1)

    def test_reject_malformed_batch_before_reading_outside_buffers(self):
        vertices, _, texture, *options = quad((0, 0, 0))
        for indices in (b"bad", struct.pack("<3I", 0, 1, 4)):
            with self.assertRaises(ValueError):
                draw(4, 4, [(vertices, indices, texture, *options)])
        with self.assertRaises(ValueError):
            draw(0, 20, [])

    def test_occlusion_samples_scaled_room_and_returns_pet_relative_coordinates(self):
        depth = bytearray([0, 0, 255, 255, 255, 0])
        room = QRectF(-120, 30, 6, 4)
        target = QRect(-121, 31, 7, 3)
        result = occluded(depth, 3, 2, room, target, .5)
        self.assertEqual(result, QRegion(1, 0, 4, 1) | QRegion(5, 1, 2, 2))
        self.assertTrue(occluded(depth, 3, 2, room, target, 0).isEmpty())
        self.assertTrue(occluded(depth, 3, 2, room, QRect(0, 0, 20, 20), 1).isEmpty())

    def test_occlusion_honors_one_depth_unit_bias_and_subpixel_edges(self):
        room = QRectF(4.75, .75, 4, 1)
        target = QRect(4, 0, 6, 3)
        result = occluded(bytearray([100, 101, 102, 255]), 4, 1, room, target, .4)
        self.assertEqual(result, QRegion(1, 1, 1, 1))
        with self.assertRaises(ValueError):
            occluded(bytearray([0]), 4, 1, room, target, .4)
