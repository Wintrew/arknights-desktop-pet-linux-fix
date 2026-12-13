"""Desktop travel, planted feet and interruptions during the two footwork dances."""
import os
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from deskpet.animation.music import Rhythm
from pet import Amiya


class DanceTravelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建用于真实骨骼舞步测试的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def dancer(self, size, facing, area, start):
        """创建指定尺寸、朝向和屏幕范围的舞者，并提供逐帧推进回调。"""
        pet = Amiya("阿米娅", size=size, outfit="")
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.display = SimpleNamespace(availableGeometry=lambda: area, virtualSiblings=Mock())
        pet.facing = facing
        pet.root.setX(start)
        pet.dance_choice = "并步横移"
        pet.music = SimpleNamespace(stop_event=Event(), error="")
        origin = pet.last_time
        frames = 0

        def tick(audible=True):
            """模拟下一帧的节拍和声音状态，再更新测试角色。"""
            nonlocal frames
            frames += 1
            now = origin + frames/60
            pet.music.state = Rhythm(now if audible else 0., origin, .5, True, .8, "激昂", "推进")
            pet.dance_tick(1/60, now, area.bottom()-6)
            return pet.root.x()

        return pet, tick

    def test_real_support_foot_remains_on_desktop_through_side_steps(self):
        """验证横向舞步中实际承重脚持续接地。"""
        for size, facing in ((100, 1), (60, -1)):
            with self.subTest(size=size, facing=facing):
                x = -800.
                pet, tick = self.dancer(size, facing, QRect(-1700, 80, 1600, 900), x)
                with patch.object(pet, "redraw"), patch.object(pet.rig, "draw"):
                    # Sample a full eight-beat phrase after the first crossfade.
                    for _ in range(240):
                        tick()
                    start = pet.root.x()
                    samples = [[] for _ in range(8)]
                    roots = []
                    for _ in range(240):
                        roots.append(tick())
                        beat = pet.dance_beats % 8.
                        if .15 < beat%1 < .85:
                            soles = [pet.root.x()+facing*v for v in pet.rig.support()[:2]]
                            samples[int(beat)].append(soles)
                    self.assertAlmostEqual(max(roots)-min(roots), pet.rig.dance_travel(4.), delta=.35)
                    self.assertAlmostEqual(pet.root.x(), start, delta=.3)
                    for samples_at_beat in samples:
                        drifts = [max(positions)-min(positions) for positions in zip(*samples_at_beat)]
                        self.assertLess(min(drifts), .75)
                        self.assertGreater(max(drifts), 4.*size/100)
                    self.assertGreater((roots[119]-start)*facing, 17.*size/100)

    def test_edges_face_inwards_and_leave_adjacent_screens_alone(self):
        """验证靠近屏幕边缘时角色往屏内迈步，舞蹈不会误触跨屏。"""
        area = QRect(-1200, -200, 1200, 900)
        for edge, facing in ((area.right()-12, 1), (area.left()+12, -1)):
            with self.subTest(facing=facing):
                pet, tick = self.dancer(80, facing, area, edge)
                with patch.object(pet, "redraw"), patch.object(pet.rig, "draw"):
                    roots = [tick() for _ in range(250)]
                self.assertEqual(pet.footwork_phase, 4.)
                self.assertGreater((edge-roots[119])*facing, 15.)
                self.assertTrue(all(area.left() <= x <= area.right() for x in roots))
                self.assertEqual(pet.mode, "dance")
                self.assertEqual(pet.facing, facing)
                self.assertIsNone(pet.cross_target)
                pet.display.virtualSiblings.assert_not_called()

    def test_midstep_stop_and_interaction_do_not_reset_desktop_position(self):
        """验证舞步中途停止或交互时角色留在当前桌面位置。"""
        area = QRect(0, 0, 1200, 800)
        pet, tick = self.dancer(100, 1, area, 500.)
        with patch.object(pet, "redraw"), patch.object(pet.rig, "draw"):
            roots = [tick() for _ in range(80)]
            last = roots[-1]
            self.assertGreater(last, 515.)
            stopped = [tick(False) for _ in range(40)]
            self.assertEqual(pet.mode, "walk")
            self.assertLess(max(abs(a-b) for a,b in zip([last]+stopped, stopped)), 1.)
            self.assertGreater(stopped[-1], last-1.)
            # Starting a new dance after a pickup or a display change uses the
            # new desktop position, and a high-knee phrase travels nowhere.
            pet.mode, pet.dance_choice = "held", "交替提膝"
            pet.root.setX(800.)
            self.assertEqual(tick(), 800.)
            pet.mode = "walk"
            self.assertTrue(all(tick() == 800. for _ in range(260)))

    def test_shrinking_midstep_and_changing_move_keep_current_root(self):
        """验证缩小体型或更换舞步不会让角色根节点跳回原位。"""
        pet, tick = self.dancer(100, 1, QRect(0, 0, 1200, 800), 500.)
        with patch.object(pet, "redraw"), patch.object(pet.rig, "draw"), patch.object(pet, "settings"):
            for _ in range(90):
                tick()
            previous = pet.root.x()
            pet.set_character_size(60)
            self.assertEqual(pet.root.x(), previous)
            pet.dance_choice = "交替提膝"
            positions = [previous] + [tick() for _ in range(180)]
            self.assertLess(max(abs(a-b) for a,b in zip(positions, positions[1:])), .7)
            self.assertEqual(pet.dance_move, "交替提膝")
            self.assertAlmostEqual(positions[-1], positions[-20], delta=.001)

    def test_tight_screen_limits_excursion_from_the_first_step(self):
        """验证在狭窄屏幕上从第一步就限制舞蹈位移。"""
        area = QRect(-120, 0, 100, 700)
        start = area.center().x()+4.
        pet, tick = self.dancer(100, 1, area, start)
        with patch.object(pet, "redraw"), patch.object(pet.rig, "draw"):
            positions = [tick() for _ in range(360)]
        self.assertGreater(start-min(positions), 1.)
        self.assertTrue(all(area.left()+area.width()/2-.01 <= x <= start+.01 for x in positions))


if __name__ == "__main__":
    unittest.main()
