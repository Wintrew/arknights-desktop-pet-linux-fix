import os
import unittest
from threading import Event
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from deskpet.animation.backview import BackView
from deskpet.animation.music import Rhythm
from pet import Amiya
from deskpet.animation.rig import DANCE_AUTO_FACE, Rig
from deskpet.animation.roster import STANDING_ROLES


class DanceTurnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建用于转身合成与动画帧的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def test_rear_idle_frames_are_animated_and_keep_the_soles_on_the_floor(self):
        """验证各角色背身待机帧随相位移动，脚底仍在地面高度。"""
        for name in STANDING_ROLES:
            with self.subTest(name=name):
                rear = BackView(name)
                poses = set()
                for index in range(8):
                    frame = rear.frame(index / 8, 220)
                    self.assertFalse(frame.isNull())
                    pixels = bytes(frame.constBits())
                    bottom = pixels[-2 * frame.bytesPerLine():]
                    self.assertGreater(max(bottom[3::4]), 32)
                    poses.add(pixels)
                self.assertGreater(len(poses), 1)

    def test_whole_roster_pivots_and_finishes_on_the_original_pose(self):
        """验证所有角色可以完成转身并恢复原正面姿势。"""
        for name in STANDING_ROLES:
            with self.subTest(name=name):
                rear = BackView(name).frame(.5, 240)
                self.assertEqual(rear.height(), 240)
                self.assertTrue(any(rear.constBits()[3::4]))
                rig = Rig(name)
                try:
                    rig.walk(False)
                    rig.step(.5, 0, 0., 0.)
                    pose = (0., 1., 1., .6, 0., 0.)
                    def frame(turn):
                        """按指定转身进度渲染一帧并返回像素数据。"""
                        rig.step(0., 0, 0., 0., face=DANCE_AUTO_FACE, dance=pose, turn=turn)
                        return bytes(rig.frame.constBits())
                    before = frame(0.)
                    for phase in (.25, .50, .75):
                        visible = frame(phase)
                        self.assertTrue(any(visible[3::4]))
                        self.assertFalse(visible == before)
                    self.assertTrue(before == frame(1.))
                finally:
                    rig.close()

    def test_quiet_head_sway_keeps_the_idle_hands_and_both_soles_still(self):
        """验证安静音乐中的轻摇头不会带动待机双手和脚底。"""
        rig = Rig()
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.5, 0, 0., 0.)
        def pose(beat):
            """采样安静舞动的给定拍数，返回身体高度、双手、支撑位置与像素。"""
            height = rig.step(0., 0, 0., 0., dance=(beat, 1., 1., .7, 0., 0.), quiet=1.)
            return height, rig.palm(0), rig.palm(1), rig.support()[:2], bytes(rig.frame.constBits())
        first, other = pose(1.), pose(3.)
        self.assertEqual(first[:3], other[:3])
        self.assertEqual(first[0], 0.)
        for a,b in zip(first[3], other[3]):
            self.assertAlmostEqual(a, b, delta=.01)
        self.assertFalse(first[4] == other[4])

    def test_turns_are_spaced_and_reserved_for_energetic_auto_phrases(self):
        """验证转身只在能量足够的自动编舞乐句中出现且保有间隔。"""
        pet = Amiya("阿米娅", size=100, outfit="")
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        now = pet.last_time
        floor = pet.display.availableGeometry().bottom()-6
        pet.music = SimpleNamespace(stop_event=Event(), error="")
        turns = []
        for i in range(501):
            moment = now+i*.05
            gentle = i < 100
            pet.music.state = Rhythm(moment, now, .4, True, .84, "激昂", "高潮", lyrical=gentle)
            pet.dance_tick(.05, moment, floor)
            if pet.rig.turn_phase is not None:
                self.assertFalse(gentle)
                if pet.turn_start not in turns:
                    turns.append(pet.turn_start)
        self.assertGreaterEqual(len(turns), 2)
        self.assertTrue(all(b-a >= 24 for a,b in zip(turns,turns[1:])))

        pet.mode, pet.dance_choice = "walk", "开掌敬礼"
        for i in range(190):
            moment += .05
            pet.music.state = Rhythm(moment, now, .4, True, .9, "激昂", "副歌候选")
            pet.dance_tick(.05, moment, floor)
            self.assertIsNone(pet.rig.turn_phase)
