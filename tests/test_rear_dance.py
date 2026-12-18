import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from deskpet.animation.backview import BackView
from deskpet.animation.music import REAR_MOVES, Rhythm, choose_move
from pet import Amiya
from deskpet.animation.roster import STANDING_ROLES


class RearDanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建加载背身舞步帧所需的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def test_every_role_has_two_distinct_moving_rear_figures(self):
        """验证所有角色都有两套画面不同且随相位变化的背身舞步。"""
        for role in STANDING_ROLES:
            pictures = []
            for name in REAR_MOVES:
                with self.subTest(role=role, name=name):
                    view = BackView(role, name)
                    frame = view.frame(0., 180)
                    self.assertFalse(frame.isNull())
                    first = bytes(frame.constBits())
                    # constBits() borrows the image buffer. Keep the scaled
                    # QImage alive until Python has copied its pixels.
                    next_frame = view.frame(.26, 180)
                    second = bytes(next_frame.constBits())
                    self.assertNotEqual(first, second)
                    self.assertTrue(any(second[3::4]))
                    pictures.append(second)
            self.assertNotEqual(*pictures)

    def test_holds_back_view_across_beats_and_syncs_with_visitor(self):
        """验证完整乐拍内保留背面朝向，并与访客同步。"""
        pets = [Amiya(role, size=100, owner=owner)
                for role, owner in (("塔露拉（友方）", ""), ("复奏", "访客"))]
        for pet in pets:
            pet.timer.stop()
            self.addCleanup(pet.rig.close)
            self.addCleanup(pet.close)
        for tick in range(321):
            beat = tick / 20
            move = REAR_MOVES[int(beat//8) % 2]
            for pet in pets:
                now = 100. + beat*.5
                state = Rhythm(now, 100., .5, True, .8, "轻快", "展开")
                pet.dance_tick(.025, now, 540, state=state, beat=beat, choice=move)
                if 1.5 <= beat % 8 <= 6.5:
                    name, phase, depth = pet.rig.rear_pose
                    self.assertEqual(name, move)
                    self.assertAlmostEqual(depth, .5)
                    self.assertAlmostEqual(phase, beat/(2 if name == REAR_MOVES[0] else 4))
            self.assertEqual(pets[0].rig.rear_pose, pets[1].rig.rear_pose)
        self.assertIsNone(pets[1].music)

    def test_talulahs_rear_knee_stays_on_the_same_side(self):
        """验证塔露拉背身舞步中抬起的膝盖不会突然切换到另一侧。"""
        for move in REAR_MOVES:
            with self.subTest(move=move):
                view = BackView("塔露拉（友方）", move)
                edges = []
                for tile in range(view.columns * view.rows):
                    image = view.frame((tile + .5) / (view.columns * view.rows))
                    # At this height the right edge of her left shin faces
                    # the clear space between the legs in both loops.
                    y = round(.87 * image.height())
                    edge = max(x for x in range(image.width() // 2)
                               if image.pixelColor(x, y).alpha() > 200)
                    edges.append(edge)
                # Include the transition from the last tile to the first.
                self.assertLess(max(abs(x - edges[i-1]) for i, x in enumerate(edges)),
                                .025 * image.height())

    def test_auto_selects_the_two_figures_in_different_sections(self):
        """验证自动编舞可在不同音乐段落选择两种背身舞步。"""
        def moves(**kwargs):
            """采样指定音乐段落下产生的一组自动舞步。"""
            state = Rhythm(locked=True, energy=.8, **kwargs)
            return {choose_move(state, phrase, seed=42) for phrase in range(100)}
        self.assertIn("背身踏拍", moves(mood="激昂", section="高潮"))
        self.assertIn("背身回望", moves(mood="沉稳", section="展开"))
        self.assertEqual(moves(mood="舒缓", section="引入", calm=True), {"轻轻摇头"})
