import math
import os
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from deskpet.animation.music import Rhythm
from pet import Amiya
from deskpet.animation.rig import CHEST, DANCE_AUTO_FACE, Rig
from deskpet.animation.roster import STANDING_ROLES


class StageDanceTest(unittest.TestCase):
    def rig(self, role):
        """创建指定角色的舞台舞步测试骨骼，并登记清理。"""
        rig = Rig(role)
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.5, 0, 0., 0.)
        return rig

    def stage(self, rig, move, beat, dt=.02):
        """按给定舞步、拍数和时间间隔更新测试骨骼状态。"""
        weights = tuple(float(i == move) for i in range(5))
        lift = rig.step(dt, 0, 0., 0., face=DANCE_AUTO_FACE,
                        dance=(beat, 1., 1., .65, 0., 0.), stage=weights)
        self.assertAlmostEqual(lift, 0.)

    def test_box_cross_and_chasse_alternate_the_planted_shoe(self):
        """验证方步、交叉步和滑步会交替切换贴地的承重脚。"""
        for role in STANDING_ROLES:
            rig = self.rig(role)
            for move, counts in ((2, range(9)), (3, (0,1,2,3,3.5,4,5,6,7,7.5,8))):
                with self.subTest(role=role, move=move), patch.object(rig, "draw"):
                    planted = []
                    separation = []
                    for start,end in zip(counts,counts[1:]):
                        xs, ys = [], []
                        for frame in range(21):
                            self.stage(rig, move, start+(end-start)*frame/20)
                            xs.append(rig.support()[:2])
                            ys.append(rig.support(math.pi/2)[:2])
                        rises = [max(col)-min(col) for col in zip(*ys)]
                        support = rises.index(min(rises))
                        lateral = [point[support] for point in xs]
                        self.assertLess(max(lateral)-min(lateral), .004*rig.standing_height)
                        self.assertLess(rises[support], .0045*rig.standing_height)
                        self.assertGreater(rises[1-support], .01*rig.standing_height)
                        planted.append(support)
                        separation.append(xs[-1][0]-xs[-1][1])
                    if move == 2:
                        # At the first landing in each box the crossed shoe
                        # is on the opposite side of the other shoe.
                        for first in (0,4):
                            self.assertLess(separation[first]*separation[first+3], 0.)
                            self.assertNotEqual(planted[first], planted[first+1])
                        self.assertNotEqual(planted[0], planted[4])
                    else:
                        for a,b in zip(planted,planted[1:]):
                            self.assertNotEqual(a,b)

    def test_isolation_overhead_arc_and_freeze_are_distinct(self):
        """验证身体律动、过头弧线和定格表现为不同姿态。"""
        for role in STANDING_ROLES:
            with self.subTest(role=role):
                rig = self.rig(role)
                def hands_and_hip(move, beat):
                    """采样指定动作相位并返回双手与髋部的位置。"""
                    self.stage(rig, move, beat, dt=0.)
                    return (sorted((rig.palm(0),rig.palm(1)), key=lambda p:p.x()), rig.hip())
                a,hip = hands_and_hip(0,.98)
                b,other_hip = hands_and_hip(0,1.76)
                if len(STANDING_ROLES[role].hand_sides) == 2:
                    self.assertGreater(abs((a[0].y()-a[1].y())-(b[0].y()-b[1].y())), 12.)
                else:
                    self.assertGreater(abs((a[0].y()-hip.y())-(b[0].y()-other_hip.y())), 6.)
                self.assertLess(abs(hip.x()-other_hip.x()), .019*rig.standing_height)
                low,_ = hands_and_hip(1,0.)
                high,_ = hands_and_hip(1,4.6)
                self.assertGreater(max(p.y()-q.y() for p,q in zip(low,high)), 50.)
                rows = []
                for frame in range(36):
                    self.stage(rig, 4, 3.1+frame*.04)
                    rows.append((rig.palm(0),rig.palm(1),rig.grip_point(CHEST,0),rig.hip()))
                for points in zip(*rows):
                    self.assertLess(max(p.x() for p in points)-min(p.x() for p in points), .35)
                    self.assertLess(max(p.y() for p in points)-min(p.y() for p in points), .35)
                near = min(rows[-1][:2],key=lambda p:p.x())
                # A lone arm reaches across the torso from the opposite shoulder.
                reach = 24. if len(STANDING_ROLES[role].hand_sides) == 2 else 16.
                self.assertLess(near.x(), rows[-1][2].x()-reach)

    def test_stage_transitions_and_return_to_older_salute(self):
        """验证舞台动作可以平滑混合到原有应援舞步。"""
        # Include a raised wrist switching to a low crossed-arm pose in both
        # directions. Heading interpolation must not flip at an antipode.
        for role in STANDING_ROLES:
            rig = self.rig(role)
            with patch.object(rig, "draw"):
                for start,end in ((0,1),(1,3),(3,2),(2,4),(4,0),(5,2),(2,5)):
                    with self.subTest(role=role, start=start, end=end):
                        previous = None
                        for frame in range(-5,41):
                            old = math.exp(-6*max(frame,0)*.02)
                            weights = [old*(i==start)+(1.-old)*(i==end) for i in range(6)]
                            rig.step(.02, 0, 0., 0., dance=((frame*.04)%8,1.,1.,.65,0.,0.),
                                     stage=weights[:5], tracks=(0.,0.,weights[5]))
                            palms = [rig.palm(i) for i in range(2)]
                            if frame > 0:
                                for a,b in zip(previous,palms):
                                    self.assertLess(math.hypot(a.x()-b.x(),a.y()-b.y()), .083*rig.standing_height)
                            previous = palms

    def test_walking_into_a_stage_pose_keeps_the_elbow_on_its_arc(self):
        """验证走路切入舞台姿势时肘部沿连续弧线移动。"""
        app = QApplication.instance() or QApplication([])
        for role, move in (("淬羽赫默", "切分肩律"), ("阿米娅", "恰恰点换"),
                           ("缪尔赛思", "月牙侧弧"), ("新约能天使", "回眸定格")):
            pet = Amiya(role,size=100)
            self.addCleanup(pet.rig.close)
            self.addCleanup(pet.close)
            pet.timer.stop()
            pet.dance_choice = move
            pet.music = SimpleNamespace(stop_event=Event())
            with self.subTest(role=role, move=move), patch.object(pet, "redraw"), patch.object(pet.rig, "draw"):
                for walk_phase in (0., .25, .5, .75):
                    pet.mode = "walk"
                    pet.rig.walk(True)
                    pet.rig.step(.35,0,0.,0.)
                    pet.rig.set_walk_phase(walk_phase)
                    pet.rig.step(0.,0,0.,0.)
                    previous = [pet.rig.palm(i) for i in range(2)]
                    for frame in range(1,21):
                        now = frame*.02
                        pet.music.state = Rhythm(now,0.,.5,True,.78,"轻快","展开")
                        self.assertTrue(pet.dance_tick(.02,now,600.))
                        palms = [pet.rig.palm(i) for i in range(2)]
                        for a,b in zip(previous,palms):
                            self.assertLess(math.hypot(a.x()-b.x(),a.y()-b.y()), .073*pet.rig.standing_height)
                        previous = palms
