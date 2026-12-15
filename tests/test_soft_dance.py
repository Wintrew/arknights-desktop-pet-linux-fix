import math
import unittest

from deskpet.animation.rig import CHEST, DANCE_AUTO_FACE, Rig
from deskpet.animation.roster import STANDING_ROLES


class SoftDanceTest(unittest.TestCase):
    def rig(self, role):
        """加载指定角色的测试骨骼并准备释放其资源。"""
        rig = Rig(role)
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.5, 0, 0., 0.)
        return rig

    def pose(self, rig, beat, courtesy=0., flower=0., quiet=0.):
        """按拍数混合轻柔舞步和安静状态，更新当前骨骼。"""
        return rig.step(.02, 0, 0., 0., face=DANCE_AUTO_FACE,
                        dance=(beat, 1., 1., .5, 0., 0.),
                        soft=(courtesy, flower), quiet=quiet, redraw=False)

    def test_courtesy_brushes_and_closes_each_foot_on_the_floor(self):
        """验证轻柔礼步中两脚交替点地并回拢。"""
        for role in STANDING_ROLES:
            with self.subTest(role=role):
                rig = self.rig(role)
                height = rig.standing_height
                working = []
                for half in (0., 4.):
                    xs, ys, chest = [], [], []
                    for frame in range(81):
                        lift = self.pose(rig, half+frame/20, courtesy=1.)
                        xs.append(rig.support()[:2])
                        ys.append(rig.support(math.pi/2)[:2])
                        chest.append(rig.grip_point(CHEST, 0).y())
                        self.assertAlmostEqual(lift, 0.)
                    ranges = [max(axis)-min(axis) for axis in zip(*xs)]
                    self.assertLess(min(ranges), .003*height)
                    self.assertGreater(max(ranges), .065*height)
                    self.assertLess(max(max(axis)-min(axis) for axis in zip(*ys)), .012*height)
                    self.assertGreater(chest[48]-chest[32], .014*height)  # soften both knees into the bow
                    for first,last in zip(xs[0],xs[-1]):
                        self.assertAlmostEqual(first, last, delta=.003*height)
                    working.append(ranges.index(max(ranges)))
                self.assertNotEqual(*working)

    def test_flower_holds_one_palm_by_the_lower_cheek_and_plants_both_feet(self):
        """验证花手动作一只手停在下脸颊旁，双脚维持接地。"""
        for role in STANDING_ROLES:
            with self.subTest(role=role):
                rig = self.rig(role)
                height = rig.standing_height
                xs, ys = [], []
                for frame in range(81):
                    beat = frame/10
                    self.pose(rig, beat, flower=1.)
                    xs.append(rig.support()[:2])
                    ys.append(rig.support(math.pi/2)[:2])
                    if 2.5 <= beat <= 6.:
                        near, far = sorted((rig.palm(0),rig.palm(1)), key=lambda p:p.x())
                        chest = rig.grip_point(CHEST, 0)
                        if len(STANDING_ROLES[role].hand_sides) == 2:
                            self.assertGreater(far.x()-near.x(), .07*height)
                            self.assertGreater(far.y()-near.y(), .04*height)
                        else:
                            self.assertLess(near.x(), chest.x()-.036*height)
                            self.assertLess(near.y(), chest.y())
                        self.assertLess(chest.y()-near.y(), .07*height)  # below the eye line
                self.assertLess(max(max(col)-min(col) for col in zip(*xs)), .0032*height)
                self.assertLess(max(max(col)-min(col) for col in zip(*ys)), .006*height)

    def test_palms_take_a_continuous_arc_between_soft_poses_and_nodding(self):
        """验证柔和姿势与点头之间切换时掌心沿连续轨迹移动。"""
        for role in STANDING_ROLES:
            rig = self.rig(role)
            for start,end in ((0,1), (1,0), (1,2), (2,1)):
                with self.subTest(role=role, fading=(start,end)):
                    previous = None
                    for frame in range(-5,45):
                        old = math.exp(-6*max(0,frame)*.02)
                        weights = [old*(i==start)+(1.-old)*(i==end) for i in range(3)]
                        self.pose(rig, (frame*.02/.62)%8, *weights)
                        palms = [rig.palm(i) for i in range(2)]
                        if frame > 0:
                            for a,b in zip(palms,previous):
                                self.assertLess(math.hypot(a.x()-b.x(), a.y()-b.y()), .078*rig.standing_height)
                        previous = palms
