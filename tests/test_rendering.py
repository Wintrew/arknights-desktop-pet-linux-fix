"""Regressions for transparent sprite margins and desktop composition."""
import ctypes as ct
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QRectF, QSettings, QSize, Qt
from PySide6.QtGui import QBitmap, QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication

from pet import Amiya, visible_region
from deskpet.animation.rig import CHEST, DENSITY, Rig, ROOT, native_alpha_region
from deskpet.animation.roster import ROSTER


class RenderingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建渲染、命中和透明窗口测试所用的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        """命中测试使用独立配置，避免桌面开启的鼠标穿透影响结果。"""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = QSettings(str(root / "render.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))

    def test_desktop_sizes_keep_the_original_character_proportions(self):
        """验证统一的桌面倍率保留素材身高差，三档同步缩放坐姿和步幅。"""
        standing = {}
        for name in ("水灯心", "星极", "阿米娅", "赫拉格", "大肥鱼"):
            rig = Rig(name)
            self.addCleanup(rig.close)
            standing[name] = rig.standing_height
            speed = rig.walk_speed
            for factor, model_scale in ((1., .5), (.8, .4), (.6, .3)):
                with self.subTest(name=name, factor=factor):
                    rig.set_scale(factor)
                    self.assertAlmostEqual(rig.scale / DENSITY, model_scale)
                    self.assertAlmostEqual(rig.standing_height, rig.standing_reach*model_scale)
                    self.assertAlmostEqual(rig.seated_height, rig.seated_reach*model_scale)
                    self.assertAlmostEqual(rig.walk_speed, speed*factor)
        self.assertGreater(standing["赫拉格"] - standing["水灯心"], 30.)

    def test_tall_operator_keeps_its_full_outline_at_the_screen_edge(self):
        """验证大档窗体和跨屏窗体都给高个干员留出足够空间。"""
        pet = Amiya("异客", size=100)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        area = pet.display.availableGeometry()
        pet.root.setX(area.center().x())
        pet.redraw()
        outline = pet.body_region.boundingRect()
        self.assertGreater(outline.height(), 210)
        self.assertLess(outline.height(), 240)
        self.assertGreater(outline.top(), 0)

        pet.start_exit(1)
        pet.timer.stop()
        crossing = visible_region(pet.frame, pet.size()).boundingRect()
        self.assertGreaterEqual(crossing.height(), outline.height()-1)
        self.assertGreater(crossing.top(), 0)

    def test_trimmed_mesh_cannot_read_atlas_gutters(self):
        """验证裁剪后的网格不会采样到图集块之间的边距。"""
        rig = Rig("缪尔赛思")
        self.addCleanup(rig.close)
        atlas = (ROOT / "assets" / (ROSTER[rig.name].asset + ".atlas")).read_text()
        regions = re.findall(r"  rotate: (true|false|90|180|270)\s+xy: (\d+), (\d+)\s+size: (\d+), (\d+)", atlas)
        self.assertTrue(regions)
        # If all attachments are transparent, colored packing gutters must
        # never appear, even as one tap of a bilinear sample on a mesh edge.
        texture = QImage(rig.width, rig.height, QImage.Format_RGBA8888)
        texture.fill(Qt.magenta)
        painter = QPainter(texture)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        for rotate, x, y, w, h in regions:
            if rotate in ("true", "90", "270"):
                w, h = h, w
            painter.fillRect(int(x), int(y), int(w), int(h), Qt.transparent)
        painter.end()
        rig.texture = bytes(texture.constBits())
        for _ in range(4):
            rig.step(.15, 0, 0., 0.)
            self.assertFalse(any(rig.frame.constBits()[3::4]))

    def test_atlas_repair_preserves_premultiplied_colors(self):
        """验证修补图集时保留有效的预乘透明度颜色。"""
        rig = Rig()
        self.addCleanup(rig.close)
        rgba = (ct.c_ubyte * 12)(8, 4, 1, 8, 54, 19, 80, 32, 2, 0, 0, 0)
        rig.api.model_prepare_atlas(rgba, 3)
        self.assertEqual(list(rgba), [8, 4, 1, 8, 32, 19, 32, 32, 0, 0, 0, 0])

    def test_grip_tolerance_does_not_paint_or_capture_empty_desktop(self):
        """验证放宽抓取容差不会描画或拦截角色外的空白桌面。"""
        for size in (60, 80, 100):
            with self.subTest(size=size):
                pet = Amiya("阿米娅", size=size)
                self.addCleanup(pet.rig.close)
                self.addCleanup(pet.close)
                pet.timer.stop()
                pet.native_shape = True
                pet.redraw()
                # Render the unadorned model independently of the input path.
                clean = QImage(pet.frame.size(), pet.frame.format())
                clean.setDevicePixelRatio(pet.frame.devicePixelRatio())
                clean.fill(Qt.transparent)
                painter = QPainter(clean)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                pet.paint_front(painter)
                painter.end()
                painted = visible_region(clean, pet.size())
                painter = QPainter(clean)
                pet.paint_overlays(painter)
                painter.end()
                self.assertEqual(pet.mask(), visible_region(clean, pet.size()))
                self.assertTrue((pet.input_region - painted).isEmpty())
                for kind, side, center, _ in pet.grip_targets():
                    self.assertTrue(pet.input_region.contains(center.toPoint()))
                    self.assertEqual(pet.pick_grip(center), (kind, side))

    def test_visible_head_picks_chest_at_each_size_and_facing(self):
        """验证每档体型和两种朝向下点击可见头部都能触发胸口抓取。"""
        for name in ROSTER:
            for size in (60, 80, 100):
                with self.subTest(role=name, size=size):
                    pet = Amiya(name, size=size)
                    try:
                        pet.timer.stop()
                        head = pet.rig.head_bounds()
                        self.assertGreater(head.height(), size*.4)
                        for facing in (-1, 1):
                            pet.facing = facing
                            pet.redraw()
                            point = pet.origin + pet.basis().map(head.center())
                            self.assertTrue(pet.body_region.contains(point.toPoint()))
                            self.assertEqual(pet.pick_grip(point), (CHEST, 0))
                    finally:
                        pet.close()
                        pet.rig.close()

    def test_pickup_expressions_change_the_face_only(self):
        """验证提起角色时替换表情不会改动脸部以外的像素。"""
        for name in ("Mon3tr", "纯烬艾雅法拉"):
            with self.subTest(role=name):
                rig = Rig(name)
                self.addCleanup(rig.close)
                rig.walk(False)
                rig.step(.32, 0, 1., .28, air=.4, grip=CHEST)
                # The margin covers the mouth and brows even during their
                # procedural expression changes.
                head_bottom = round(rig.base.y() + rig.head_bounds().bottom()*DENSITY) + 8
                head = QRect(0, 0, rig.frame.width(), head_bottom)
                body = QRect(0, head_bottom, rig.frame.width(), rig.frame.height()-head_bottom)
                neutral_face, neutral_body = rig.frame.copy(head), rig.frame.copy(body)
                for expression in (1, 2, 3):
                    with self.subTest(expression=expression):
                        rig.step(0., 0, 1., .28, air=.4, face=expression, grip=CHEST)
                        self.assertNotEqual(rig.frame.copy(head), neutral_face)
                        self.assertEqual(rig.frame.copy(body), neutral_body)

    def test_texas_right_glove_stays_visible_over_the_coat(self):
        """验证缄默德克萨斯的右手套在需要时仍能露出外套。"""
        rig = Rig("缄默德克萨斯")
        self.addCleanup(rig.close)
        for phase in (0., .125, .25, .5, .75, .875):
            with self.subTest(phase=phase):
                rig.set_walk_phase(phase)
                rig.step(0., 0, 0., 0.)
                palm = (rig.base + rig.palm(1) * DENSITY).toPoint()
                # With the authored layer order, the coat and belt obscure
                # the white glove where it passes in front of the waist.
                visible_glove = 0
                for y in range(palm.y() - 10, palm.y() + 11):
                    for x in range(palm.x() - 10, palm.x() + 11):
                        color = rig.frame.pixelColor(x, y)
                        visible_glove += (min(color.red(), color.green(), color.blue()) > 165
                                          and abs(color.red() - color.blue()) < 60)
                self.assertGreater(visible_glove, 120)

    def test_texas_far_sleeve_stays_behind_the_chest_when_walking_either_way(self):
        """验证缄默德克萨斯向两边走时远侧袖子都在躯干后方。"""
        pet = Amiya("缄默德克萨斯", size=100)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        # The blue brooch marks the chest panel that must cover the far sleeve.
        unit = pet.rig.scale / DENSITY
        brooch = QRectF(-4*unit, -230*unit, 24*unit, 36*unit)
        for phase in (0., .125, .25, .375, .5, .625, .75, .875):
            pet.rig.set_walk_phase(phase)
            pet.rig.step(0., 0, 0., 0.)
            for facing in (-1, 1):
                with self.subTest(phase=phase, facing=facing):
                    pet.facing = facing
                    pet.redraw()
                    rect = pet.basis().mapRect(brooch).translated(pet.origin)
                    ratio = pet.frame.devicePixelRatio()
                    rect = QRectF(rect.topLeft()*ratio, rect.size()*ratio).toAlignedRect()
                    blue_pixels = 0
                    for y in range(rect.top(), rect.bottom()+1):
                        for x in range(rect.left(), rect.right()+1):
                            color = pet.frame.pixelColor(x, y)
                            blue_pixels += (color.blue() > 120 and color.blue() > color.red()+35
                                            and color.blue() > color.green()+20)
                    self.assertGreater(blue_pixels, 15*ratio**2)

    def test_retina_mask_includes_faint_subpixels_without_adding_neighbours(self):
        """验证 Retina 窗口遮罩保留半透明亚像素且不扩大到相邻空白格。"""
        image = QImage(6, 4, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        image.setDevicePixelRatio(2.)
        image.setPixel(3, 3, 1 << 24)
        region = visible_region(image, QSize(3, 2))
        self.assertEqual([(x, y) for x in range(3) for y in range(2)
                          if region.contains(QPoint(x, y))], [(1, 1)])

    def test_packed_visible_mask_matches_qt_across_byte_and_row_boundaries(self):
        """验证局部遮罩的行距、末字节以及 Retina 的四种亚像素位置。"""
        size = QSize(49, 27)
        for scale in (1, 2):
            for width in (1, 7, 8, 9, 31, 32, 33):
                with self.subTest(scale=scale, width=width):
                    bounds = QRect(5, 3, width, 21)
                    image = QImage(size*scale, QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(scale)
                    image.fill(Qt.transparent)
                    for y in range(bounds.top(), bounds.bottom()+1):
                        for x in range(bounds.left(), bounds.right()+1):
                            if (x+3*y) % 5 < 2 or x == bounds.right():
                                alpha = (1, 33, 127, 128, 255)[(3*x+y) % 5]
                                image.setPixel(x*scale+y%scale, y*scale+(y//2)%scale, alpha << 24)
                    # Alpha8 takes the original full-frame Qt coverage path.
                    reference = visible_region(image.convertToFormat(QImage.Format_Alpha8), size)
                    self.assertEqual(visible_region(image, size), reference)
                    self.assertEqual(visible_region(image, size, bounds), reference)
                    logical = image.scaled(size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
                    mask = logical.createAlphaMask(Qt.ThresholdDither)
                    mask.setDevicePixelRatio(1.)
                    self.assertEqual(native_alpha_region(image, size, bounds, hit_test=True),
                                     QRegion(QBitmap.fromImage(mask)))

    def test_fractional_mask_matches_qt_for_32_bit_source_frames(self):
        """覆盖不对齐的扫描行、极淡像素和不同的横纵缩放。"""
        for dimensions, size in ((QSize(47, 35), QSize(29, 23)), (QSize(1211, 983), QSize(508, 405))):
            image = QImage(dimensions, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            for y in range(0, image.height(), 7):
                for x in range(y % 11, image.width(), 13):
                    alpha = (1, 2, 7, 8, 127, 255)[(x + y) % 6]
                    image.setPixel(x, y, alpha << 24)
            image.setDevicePixelRatio(2.5)
            reference = visible_region(image.convertToFormat(QImage.Format_Alpha8), size)
            for source_format in (QImage.Format_ARGB32_Premultiplied, QImage.Format_RGBA8888_Premultiplied):
                with self.subTest(size=dimensions, source_format=source_format):
                    self.assertEqual(visible_region(image.convertToFormat(source_format), size), reference)

    def test_window_mask_matches_full_frame_with_rotation_and_badge(self):
        """验证不同缩放下实际绘制范围包含旋转角色和访客标签的全部边缘。"""
        pet = Amiya("阿米娅", size=80)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.native_shape = True
        for ratio in (1., 1.25, 1.5, 2.):
            pet.devicePixelRatioF = lambda: ratio
            for facing, angle, owner in ((-1, .43, "访客"), (1, -.25, "")):
                with self.subTest(ratio=ratio, facing=facing, owner=owner):
                    pet.facing, pet.angle, pet.owner = facing, angle, owner
                    pet.redraw()
                    alpha = pet.frame.convertToFormat(QImage.Format_Alpha8)
                    self.assertEqual(pet.mask(), visible_region(alpha, pet.size()))

    def test_layered_window_damage_and_hit_testing_match_full_frame(self):
        """验证局部刷新后的像素与命中结果和完整重绘一致。"""
        pet = Amiya("阿米娅", size=80)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.native_shape = False
        for ratio in (1., 1.25, 1.5, 2.):
            with self.subTest(ratio=ratio):
                pet.devicePixelRatioF = lambda: ratio
                pet.owner = "访客"
                pet.redraw()
                backing = pet.frame.copy()
                pet.owner = ""
                for facing, angle in ((-1, -.2), (1, 0.), (-1, .7)):
                    pet.facing, pet.angle = facing, angle
                    pet.root.setX(pet.root.x()+12.25)
                    with patch.object(pet, "update") as update:
                        pet.redraw()
                    # Apply only the reported damage to last frame's surface.
                    dirty, = update.call_args.args
                    painter = QPainter(backing)
                    painter.setCompositionMode(QPainter.CompositionMode_Source)
                    painter.setClipRect(dirty)
                    painter.drawImage(0, 0, pet.frame)
                    painter.end()
                    clean = QImage(pet.frame.size(), pet.frame.format())
                    clean.setDevicePixelRatio(ratio)
                    clean.fill(Qt.transparent)
                    painter = QPainter(clean)
                    painter.setRenderHint(QPainter.SmoothPixmapTransform)
                    pet.paint_front(painter)
                    painter.end()
                    mask = clean.scaled(pet.size()).createAlphaMask(Qt.ThresholdDither)
                    mask.setDevicePixelRatio(1.)
                    reference = QRegion(QBitmap.fromImage(mask))
                    painter = QPainter(clean)
                    pet.paint_overlays(painter)
                    painter.end()
                    self.assertEqual(backing, clean)
                    self.assertEqual(pet.frame, clean)
                    # Test both sides of jagged silhouette edges while the
                    # interaction path is still reading single alpha samples.
                    for rect in reference:
                        for point in (rect.topLeft(), rect.topLeft()-QPoint(1, 0),
                                      rect.bottomRight(), rect.bottomRight()+QPoint(1, 0)):
                            self.assertEqual(pet.input_contains(point), reference.contains(point))
                    self.assertEqual(pet.input_region, reference)

    def test_cocoa_repaints_mask_padding_when_hover_controls_appear(self):
        """悬停扩大绘制遮罩时，刷新旧耳尖和名字可能残留的透明边距。"""
        pet = Amiya("新约能天使", size=100, owner="访客")
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.native_shape = True
        pet.mouse_passthrough = False
        with patch.object(pet, "cocoa_pointer"):
            pet.redraw()
            walking_mask = pet.mask().boundingRect()
            pet.mode = "hover"
            pet.hover_area = pet.body_region
            pet.hover_time = 1.2
            with patch.object(pet, "update") as update:
                pet.redraw()
                hover_mask = pet.mask().boundingRect()
                self.assertLess(hover_mask.top(), walking_mask.top())
                dirty, = update.call_args.args
                self.assertTrue(dirty.contains(walking_mask.united(hover_mask)))
                update.reset_mock()
                pet.redraw()
                self.assertEqual(pet.mask().boundingRect(), hover_mask)
                update.assert_called_once_with(pet._painted_bounds)

    def test_fully_hidden_portal_frame_never_resets_to_rectangular_input(self):
        """验证角色被传送门完全裁掉时透明窗体不会恢复矩形命中。"""
        pet = Amiya("阿米娅", size=80, owner="访客")
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.native_shape = True
        pet.start_portal_entry(1, 0., pet.display)
        pet.timer.stop()
        self.assertFalse(pet.mask().isEmpty())
        self.assertTrue(pet.mask().intersected(pet.rect()).isEmpty())
        self.assertTrue(pet.input_region.isEmpty())

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "per-pixel native desktop window")
    def test_window_preserves_soft_alpha_separately_from_input(self):
        """验证窗体保留柔和的半透明边缘，同时独立判断鼠标命中。"""
        pet = Amiya(size=100)
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.timer.stop()
        pet.show()
        self.assertEqual(pet.mask().isEmpty(), not pet.native_shape)
        self.assertFalse(pet.input_region.isEmpty())
        for direction in (1, -1):
            pet.facing = direction
            pet.redraw()
            actual = pet.grab().toImage().convertToFormat(pet.frame.format())
            self.assertEqual(bytes(actual.constBits()), bytes(pet.frame.constBits()))
