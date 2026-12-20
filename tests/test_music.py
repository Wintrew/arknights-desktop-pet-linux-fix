import math
import os
import time
import unittest
from types import SimpleNamespace
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from deskpet.animation.music import BeatTracker, MusicPhrases, Rhythm, SOFT_MOVES, STAGE_MOVES, choose_move, schedule_move
from pet import Amiya


class MusicTest(unittest.TestCase):
    def test_knee_lifts_remain_an_occasional_automatic_or_fixed_move(self):
        """验证交替提膝在自动编舞中偶尔出现，也可手动选定。"""
        # v1.14 selected one knee lift per 4–6 eight-beat figures in these passages.
        cases = (("轻快", "渐强", 4), ("激昂", "展开", 5),
                 ("明朗", "展开", 5), ("激昂", "高潮", 6))
        for mood, section, old_cycle in cases:
            with self.subTest(mood=mood, section=section):
                state = Rhythm(locked=True, energy=.8, mood=mood, section=section)
                moves = [choose_move(state, 2*bar) for bar in range(420)]
                relative_rate = moves.count("交替提膝")/len(moves)*old_cycle
                self.assertGreater(relative_rate, .65)
                self.assertLess(relative_rate, .95)
                self.assertTrue(set(SOFT_MOVES).intersection(moves))
                fixed, _ = schedule_move(state, 4, "交替提膝", "花瓣托颊", 16, 0)
                self.assertEqual(fixed, "交替提膝")

    def test_automatic_footwork_follows_the_section_and_leaves_quiet_passages_still(self):
        """验证自动舞步随音乐段落变化，安静时抑制腿部动作。"""
        def moves(**section):
            """用指定段落属性生成一组自动选中的舞步。"""
            state = Rhythm(locked=True, energy=.8, **section)
            return {choose_move(state, phrase) for phrase in range(84)}

        for section in ("展开", "渐强", "高潮"):
            self.assertTrue({"并步横移", "交替提膝"} <= moves(mood="轻快", section=section))
        self.assertIn("并步横移", moves(mood="明朗", section="展开", lyrical=True))
        for section in ("引入", "回落"):
            self.assertEqual(moves(mood="轻快", section=section), {"轻轻摇头"})
        self.assertEqual(moves(mood="舒缓", section="展开", calm=True), {"轻轻摇头"})

    def test_each_performance_reorders_figures_and_duets_can_share_the_score(self):
        """验证随机种子改变舞步顺序，相同共舞种子得到一致序列。"""
        bright = Rhythm(locked=True, mood="轻快", section="展开", energy=.75)

        def score(seed):
            """使用固定种子生成供比较的连续乐句舞步。"""
            move = None
            start, last_turn = 0, -math.inf
            result = []
            for phrase in range(60):
                next_move, last_turn = schedule_move(bright, phrase, "自动编舞", move, start,
                                                     last_turn, seed=seed)
                if next_move != move:
                    start = 4*phrase
                move = next_move
                result.append(move)
            return result

        a, b = score(19), score(47)
        self.assertEqual(a, score(19))
        self.assertNotEqual(a, b)
        self.assertTrue(set(STAGE_MOVES) <= set(a))
        self.assertTrue(set(STAGE_MOVES) <= set(b))
        for moves in (a, b):
            figures = moves[::2]
            self.assertEqual(moves[1::2], figures)
            self.assertTrue(all(x != y for x, y in zip(figures, figures[1:])))
            knee_indices = [i for i, move in enumerate(figures) if move == "交替提膝"]
            self.assertEqual(knee_indices, list(range(2, len(figures), 7)))

    def test_slow_dance_beat_subdivides_at_eighty_bpm(self):
        """验证低于 80 BPM 时节拍翻倍，达到阈值后保持原速。"""
        for raw, expected in ((60, 120), (70, 140), (79.99, 159.98), (80, 80), (81, 81)):
            with self.subTest(raw=raw):
                tracker = BeatTracker()
                tracker.period = 60/raw
                tracker.origin = tracker.last_hit = 1.
                tracker.locked = True
                state = tracker.snapshot(1.1)
                self.assertAlmostEqual(60/state.period, expected)
                self.assertAlmostEqual(state.beats(1. + tracker.period), 2 if raw < 80 else 1)
                self.assertAlmostEqual(60/tracker.period, raw)

    def test_tempo_and_phase_across_dynamic_range(self):
        """验证不同音量范围下都能识别节拍速度和相位。"""
        for bpm, dance_bpm in ((60, 120), (80, 80), (100, 100), (120, 120), (150, 150)):
            tracker = BeatTracker()
            period = 60/bpm
            for i in range(1201):
                t = i/100
                phase = (t+.001) % period
                level = .003 + (.08 if t<6 else .25)*math.exp(-phase/.045)
                tracker.feed(t, level, level*.7)
            state = tracker.snapshot(t)
            self.assertTrue(state.locked)
            self.assertAlmostEqual(60/state.period, dance_bpm, delta=2)
            self.assertLess(abs(math.remainder(state.beats(t), 1)), .08)
            for i in range(140):
                tracker.feed(12+(i+1)*.01, 0., 0.)
            self.assertFalse(tracker.snapshot(13.4).locked)

    def test_quiet_eighths_do_not_double_kick_tempo(self):
        """验证较轻的八分音符不会让主要鼓点的节拍误判为两倍。"""
        tracker = BeatTracker()
        for i in range(1201):
            t = i/100
            beat = (t+.001)*1.5
            kick = .12*math.exp(-(beat % 1)*18)
            hat = .009*math.exp(-(2*beat % 1)*22)
            tracker.feed(t, .025+kick+hat, .016+kick*.85)
        result = tracker.snapshot(t)
        self.assertTrue(result.locked)
        self.assertAlmostEqual(60/result.period, 90, delta=2)

    def test_quiet_and_sustained_sound(self):
        """验证安静和持续音下的节拍器状态。"""
        tracker = BeatTracker()
        for i in range(300):
            tracker.feed(i/100, .08, .01)
        self.assertFalse(tracker.snapshot(3).locked)
        self.assertGreater(tracker.snapshot(3).audible, 2.9)

    def test_recurring_contrast_and_timbre_variation(self):
        """验证重复的强弱对比与音色变化能反映在乐句段落上。"""
        analysis = MusicPhrases()
        def phrase(level, bass, treble, count):
            """连续送入指定的音量、低频和高频特征，用于模拟一个乐段。"""
            for _ in range(count):
                for i in range(200):
                    analysis.feed(level, bass, treble, .25*math.exp(-(i%50)/10), .5, True)
            return analysis.section

        self.assertEqual(phrase(.18, .25, .10, 2), "引入")
        self.assertEqual(analysis.mood, "舒缓")
        phrase(.32, .46, .23, 3)
        self.assertEqual(phrase(.74, .65, .30, 1), "渐强")
        self.assertEqual(phrase(.74, .65, .30, 3), "高潮")
        self.assertEqual(analysis.mood, "激昂")
        self.assertEqual(phrase(.26, .45, .11, 1), "回落")
        phrase(.26, .45, .11, 2)
        self.assertEqual(phrase(.74, .65, .30, 2), "副歌候选")
        phrase(.26, .45, .11, 3)
        self.assertEqual(phrase(.74, .20, .55, 2), "变奏候选")
        self.assertEqual(analysis.mood, "轻快")
        chorus = Rhythm(locked=True, mood="激昂", section="副歌候选")
        self.assertIn("应援跳", {choose_move(chorus, i) for i in range(36)})

    def test_same_volume_can_be_subdued_or_bright(self):
        """验证相同音量的音色可识别为不同的情绪。"""
        moods = []
        for bass, treble in ((.75, .07), (.30, .39)):
            tracker = BeatTracker()
            for i in range(1600):
                t = i/100
                rms = .025+.10*math.exp(-((t+.001)%.65)/.05)
                tracker.feed(t, rms, rms*bass, rms*treble)
            moods.append(tracker.snapshot(t).mood)
            for i in range(150):
                tracker.feed(t+(i+1)*.01, 0., 0., 0.)
            self.assertEqual(tracker.snapshot(t+1.5).section, "引入")
        self.assertEqual(moods, ["沉稳", "轻快"])

    def test_cheer_holds_the_reach_and_nape_through_consecutive_jumps(self):
        """验证连续应援跳中伸出的手保持伸展，另一只手留在后颈。"""
        from deskpet.animation.rig import CHEST, Rig
        from deskpet.animation.roster import STANDING_ROLES
        for name in STANDING_ROLES:
            with self.subTest(name=name):
                rig = Rig(name)
                try:
                    rig.walk(False)
                    rig.step(.45, 0, 0., 0., redraw=False)
                    heights = []
                    for i in range(33):
                        beat = i/8
                        heights.append(rig.step(.05, 0, 0., 0., dance=(beat, 1., 1., .8, 1., 0.), redraw=False))
                        collar = rig.grip_point(CHEST, 0)
                        back, front = sorted((rig.palm(0)-collar, rig.palm(1)-collar), key=lambda p: p.x())
                        self.assertGreater(front.x(), .15*rig.standing_height)
                        self.assertLess(front.y(), -.045*rig.standing_height)
                        if len(STANDING_ROLES[name].hand_sides) == 2:
                            self.assertLess(back.x(), .005*rig.standing_height)
                            self.assertLess(back.y(), .005*rig.standing_height)
                            self.assertLess(back.manhattanLength(), .15*rig.standing_height)
                    self.assertEqual(heights[0::16], [0., 0., 0.])
                    self.assertGreater(min(heights[8::16]), .045*rig.standing_height)
                finally:
                    rig.close()

    def test_reference_phrases_keep_stance_and_finish_the_jump(self):
        """验证参考舞步在乐句内保持支撑并完整结束跳跃。"""
        from deskpet.animation.rig import Rig
        rig = Rig()
        self.addCleanup(rig.close)
        rig.walk(False)
        def frame(beat, weights):
            """按拍数和动作权重采样骨骼舞姿。"""
            return rig.step(.02, 0, 0., 0., dance=(beat, 1., 1., .6, 0., 0.), tracks=weights)

        frame(1., (0, 1, 0))
        left, right = rig.support()[:2]
        frame(1.65, (0, 1, 0))
        self.assertGreater(rig.support()[0], left+1.)
        self.assertAlmostEqual(rig.support()[1], right, delta=.5)
        frame(5., (1, 0, 0))
        open_span = abs(rig.palm(1).x()-rig.palm(0).x())
        frame(7., (1, 0, 0))
        self.assertLess(abs(rig.palm(1).x()-rig.palm(0).x()), open_span-15.)
        self.assertEqual(frame(5.38, (0, 0, 1)), 0.)
        self.assertGreater(frame(6., (0, 0, 1)), 10.)
        self.assertEqual(frame(6.58, (0, 0, 1)), 0.)

    def test_roster_smiles_during_airtime_and_restores_the_landing_face(self):
        """验证角色腾空时切入笑脸，落地后恢复正常表情。"""
        from deskpet.animation.rig import DANCE_AUTO_FACE, Rig
        from deskpet.animation.roster import STANDING_ROLES
        for name in STANDING_ROLES:
            with self.subTest(name=name):
                rig = Rig(name)
                try:
                    rig.walk(False)
                    rig.step(.4, 0, 0., 0.)
                    def render(beat, face):
                        """用指定拍数和面部模式渲染测试角色。"""
                        height = rig.step(0., 0, 0., 0., face=face,
                                          dance=(beat, 1., 1., .8, 1., 0.))
                        return height, bytes(rig.frame.constBits())

                    height, auto = render(1., DANCE_AUTO_FACE)
                    self.assertGreater(height, 5.)
                    self.assertFalse(auto == render(1., 0)[1])
                    self.assertFalse(auto == render(1., 2)[1])
                    height, landed = render(1.75, DANCE_AUTO_FACE)
                    self.assertEqual(height, 0.)
                    self.assertTrue(landed == render(1.75, 0)[1])
                finally:
                    rig.close()

    def test_switching_dancer_keeps_music_and_beat(self):
        """验证更换舞蹈角色时复用音乐采集和已有节拍。"""
        app = QApplication.instance() or QApplication([])
        pet = Amiya("阿米娅", size=100, outfit="")
        pet.timer.stop()
        self.addCleanup(lambda: pet.rig.close())
        self.addCleanup(pet.close)
        now = pet.last_time
        floor = pet.display.availableGeometry().bottom()-6
        music = SimpleNamespace(state=Rhythm(now, now, .5, True, .77), stop_event=Event(), error="")
        pet.music = music
        self.assertTrue(pet.dance_tick(.04, now, floor))
        beat = pet.dance_beats
        pet.switch_role("缪尔赛思")
        self.assertIs(pet.music, music)
        self.assertFalse(music.stop_event.is_set())
        self.assertEqual(pet.mode, "dance")
        self.assertTrue(pet.dance_tick(.04, now+.04, floor))
        self.assertGreater(pet.dance_beats, beat)

    def test_auto_completes_reference_phrase(self):
        """验证自动编舞能让参考舞步在切换前完成当前乐句。"""
        app = QApplication.instance() or QApplication([])
        pet = Amiya("阿米娅", size=100, outfit="")
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        start = pet.last_time
        floor = pet.display.availableGeometry().bottom()-6
        pet.music = SimpleNamespace(stop_event=Event(), error="")
        peak = Rhythm(start, start, .5, True, .77, "激昂", "高潮")
        seed = next(i for i in range(150) if choose_move(peak, 0, i) == "斜指侧点")
        with patch("pet.random.getrandbits", return_value=seed):
            pet.music.state = peak
            self.assertTrue(pet.dance_tick(.02, start, floor))
        for i in range(1, 275):
            now = start+i*.02
            # Section changes inside the eight-beat point-and-tap figure.
            section = "高潮" if i<50 else "回落"
            pet.music.state = Rhythm(now, start, .5, True, .77, "激昂", section)
            self.assertTrue(pet.dance_tick(.02, now, floor))
            if i in (10, 150):
                self.assertEqual(pet.dance_move, "斜指侧点")
        self.assertEqual(pet.dance_move, "轻轻摇头")

    def test_supporting_boot_stays_planted(self):
        """验证腿部舞步中承重脚的鞋底保持接地。"""
        from deskpet.animation.rig import Rig
        from deskpet.animation.roster import STANDING_ROLES
        for name in STANDING_ROLES:
            with self.subTest(name=name):
                rig = Rig(name)
                try:
                    rig.walk(False)
                    rig.step(.45, 0, 0., 0.)
                    supporting = []
                    for beat in (0, 1):
                        positions = []
                        for i in range(1, 20):
                            rig.step(.025, 0, 0., 0., dance=(beat+i/20, 1., 1., 1., 0., 0.), redraw=False)
                            positions.append(rig.support()[:2])
                        travel = [max(foot)-min(foot) for foot in zip(*positions)]
                        self.assertLess(min(travel), .0025*rig.standing_height)
                        self.assertGreater(max(travel), .014*rig.standing_height)
                        supporting.append(travel.index(min(travel)))
                    self.assertNotEqual(*supporting)
                finally:
                    rig.close()

    def test_pet_dances_switches_phrase_and_recovers(self):
        """验证桌宠开始跳舞、切换乐句后可以恢复常规姿态。"""
        app = QApplication.instance() or QApplication([])
        pet = Amiya("阿米娅", size=100, outfit="")
        self.addCleanup(pet.close)
        self.addCleanup(pet.rig.close)
        pet.timer.stop()
        start = pet.last_time
        pet.music = SimpleNamespace(state=Rhythm(start, start, .5, True, .2), stop_event=Event(), error="")
        floor = pet.display.availableGeometry().bottom()-6
        initial_x = pet.root.x()
        with patch.object(pet, "update_hover"):
            for i in range(180):
                now = start+i*.02
                pet.music.state = Rhythm(now, start, .5, True, .2 if i<60 else .85)
                self.assertTrue(pet.dance_tick(.02, now, floor))
                if i==75:
                    self.assertEqual(pet.dance_target, 0.)
            self.assertEqual(pet.mode,"dance")
            self.assertAlmostEqual(pet.root.x(), initial_x)
            self.assertGreater(pet.dance_accent,.95)
            for i in range(90):
                pet.dance_tick(.02, now+(i+1)*.02, floor)
            self.assertEqual(pet.mode,"walk")

    def test_resting_pet_gets_up_and_dances_when_music_starts(self):
        """验证长凳休息时音乐响起会先起身，随后进入舞步。"""
        app = QApplication.instance() or QApplication([])
        pet = Amiya("阿米娅", size=100, outfit="")
        self.addCleanup(pet.close)
        self.addCleanup(pet.rig.close)
        pet.timer.stop()
        pet.last_time = time.monotonic()
        pet.start_rest(automatic=True)
        self.assertEqual(pet.mode, "rest")
        pet.music = SimpleNamespace(stop_event=Event(), error="")
        for _ in range(150):
            pet.music.state = Rhythm(time.monotonic(), pet.last_time, .5, True, .77)
            pet.tick()
            if pet.mode == "dance" and pet.dance_blend > .5:
                break
        self.assertEqual(pet.mode, "dance")
        self.assertGreater(pet.dance_blend, .5)

    def test_dancer_keeps_dancing_with_the_cursor_over_the_body(self):
        """验证指针停在角色身上时舞步继续，不会退回行走姿态。"""
        app = QApplication.instance() or QApplication([])
        pet = Amiya("阿米娅", size=100, outfit="")
        self.addCleanup(pet.close)
        self.addCleanup(pet.rig.close)
        pet.timer.stop()
        pet.last_time = time.monotonic()
        pet.music = SimpleNamespace(stop_event=Event(), error="")
        pet.music.state = Rhythm(time.monotonic(), pet.last_time, .5, True, .77)
        with patch.object(pet, "input_contains", return_value=True):
            pet.tick()
            self.assertEqual(pet.mode, "dance")
            pet.dance_blend = 1.
            for _ in range(20):
                pet.music.state = Rhythm(time.monotonic(), pet.last_time, .5, True, .77)
                pet.tick()
        self.assertEqual(pet.mode, "dance")
        self.assertEqual(pet.dance_blend, 1.)
