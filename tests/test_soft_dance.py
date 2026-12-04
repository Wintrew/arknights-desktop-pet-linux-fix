import math
import unittest

from deskpet.animation.rig import CHEST, DANCE_AUTO_FACE, Rig
from deskpet.animation.roster import ROSTER


class SoftDanceTest(unittest.TestCase):
    def rig(self, role):
        rig = Rig(role)
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.5, 0, 0., 0.)
        return rig

    def pose(self, rig, beat, courtesy=0., flower=0., quiet=0.):
        return rig.step(.02, 0, 0., 0., face=DANCE_AUTO_FACE,
                        dance=(beat, 1., 1., .5, 0., 0.),
                        soft=(courtesy, flower), quiet=quiet)

    def test_courtesy_brushes_and_closes_each_foot_on_the_floor(self):
        for role in ROSTER:
            with self.subTest(role=role):
                rig = self.rig(role)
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
                    self.assertLess(min(ranges), .6)
                    self.assertGreater(max(ranges), 14.)
                    self.assertLess(max(max(axis)-min(axis) for axis in zip(*ys)), 2.4)
                    self.assertGreater(chest[48]-chest[32], 3.)  # soften both knees into the bow
                    for first,last in zip(xs[0],xs[-1]):
                        self.assertAlmostEqual(first,last,delta=.6)
                    working.append(ranges.index(max(ranges)))
                self.assertNotEqual(*working)

    def test_flower_holds_one_palm_by_the_lower_cheek_and_plants_both_feet(self):
        for role in ROSTER:
            with self.subTest(role=role):
                rig = self.rig(role)
                xs, ys = [], []
                for frame in range(81):
                    beat = frame/10
                    self.pose(rig, beat, flower=1.)
                    xs.append(rig.support()[:2])
                    ys.append(rig.support(math.pi/2)[:2])
                    if 2.5 <= beat <= 6.:
                        near, far = sorted((rig.palm(0),rig.palm(1)), key=lambda p:p.x())
                        chest = rig.grip_point(CHEST, 0)
                        if len(ROSTER[role].hand_sides) == 2:
                            self.assertGreater(far.x()-near.x(), 15.)
                            self.assertGreater(far.y()-near.y(), 9.)
                        else:
                            self.assertLess(near.x(), chest.x()-8.)
                            self.assertLess(near.y(), chest.y())
                        self.assertLess(chest.y()-near.y(), 15.)  # below the eye line
                self.assertLess(max(max(col)-min(col) for col in zip(*xs)), .65)
                self.assertLess(max(max(col)-min(col) for col in zip(*ys)), 1.2)

    def test_palms_take_a_continuous_arc_between_soft_poses_and_nodding(self):
        for role in ROSTER:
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
                                self.assertLess(math.hypot(a.x()-b.x(),a.y()-b.y()), 16.)
                        previous = palms
