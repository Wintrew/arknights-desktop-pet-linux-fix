import math
import unittest

from deskpet.animation.rig import Rig
from deskpet.animation.roster import STANDING_ROLES


class DanceLegTest(unittest.TestCase):
    def test_support_and_clearance_across_eight_beats(self):
        """检查八拍舞步中承重脚的接地位置和摆动脚的抬起幅度。"""
        for name in STANDING_ROLES:
            rig = Rig(name)
            try:
                rig.walk(False)
                rig.step(.45, 0, 0., 0., redraw=False)
                for weights, clearance in (((1., 0.), 7.), ((0., 1.), 16.)):
                    with self.subTest(role=name, weights=weights):
                        support = []
                        for beat in range(8):
                            xs, ys = [], []
                            for divider in range(11):
                                phase = beat + divider/10
                                lift = rig.step(.02, 0, 0., 0., dance=(phase, 1., 1., .8, 0., 0.),
                                                footwork=weights, redraw=False)
                                root_x = weights[0]*rig.dance_travel(phase)
                                xs.append([root_x+x for x in rig.support()[:2]])
                                # Rotating the readout by 90° projects each sole onto Y.
                                ys.append(rig.support(math.pi/2)[:2])
                                self.assertAlmostEqual(lift, 0., delta=.01)
                            lateral = [max(col)-min(col) for col in zip(*xs)]
                            rises = [max(col)-min(col) for col in zip(*ys)]
                            planted = rises.index(min(rises))
                            self.assertLess(lateral[planted], .002*rig.standing_height)
                            self.assertLess(rises[planted], .01*rig.standing_height)
                            self.assertGreater(rises[1-planted], clearance)
                            self.assertGreater(lateral[1-planted], 5.)
                            support.append(planted)
                        for first in (0, 2, 4, 6):
                            self.assertNotEqual(support[first], support[first+1])
            finally:
                rig.close()

    def test_travel_scales_and_returns_to_start(self):
        """验证舞步位移随体型变化，并在完整循环后回到起点。"""
        for name in STANDING_ROLES:
            rig = Rig(name)
            try:
                travel = rig.dance_travel(4.)
                self.assertGreater(travel, 22.5)
                for size in (.6, .8, 1.):
                    rig.set_scale(size)
                    self.assertAlmostEqual(rig.dance_travel(0.), 0., places=4)
                    self.assertAlmostEqual(rig.dance_travel(4.), travel*size, places=3)
                    self.assertAlmostEqual(rig.dance_travel(8.), 0., places=4)
            finally:
                rig.close()

    def test_arms_crossfade_into_and_out_of_a_nod(self):
        """验证手臂动作可平滑过渡到点头姿势并恢复。"""
        for name in STANDING_ROLES:
            rig = Rig(name)
            try:
                rig.walk(False)
                rig.step(.45, 0, 0., 0., redraw=False)
                for start in (0., 1.):
                    for entering in (False, True):
                        with self.subTest(role=name, start=start, entering=entering):
                            previous = None
                            for frame in range(-6, 40):
                                elapsed = frame*.02
                                phase = (start + elapsed/.75) % 8  # 80 BPM
                                weight = math.exp(-6*max(0., elapsed))
                                knees = 1.-weight if entering else weight
                                rig.step(.02, 0, 0., 0., dance=(phase, 1., 1., 0., 0., 0.),
                                         quiet=1.-knees, footwork=(0., knees), redraw=False)
                                palms = [rig.palm(i) for i in range(2)]
                                if frame > 0:
                                    for a,b in zip(previous, palms):
                                        self.assertLess(math.hypot(a.x()-b.x(), a.y()-b.y()), .08*rig.standing_height)
                                previous = palms
            finally:
                rig.close()
