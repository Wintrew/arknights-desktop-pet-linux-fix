import math
import unittest
from contextlib import closing
from unittest.mock import patch

from deskpet.animation.rig import DENSITY, Rig
from deskpet.animation.roster import ROSTER


class WalkingTest(unittest.TestCase):
    def test_lappland_walk_speed_matches_the_stride_after_restarting(self):
        """荒芜拉普兰德起步和重新行走时，每个步态周期都走完标定的距离。"""
        with closing(Rig("荒芜拉普兰德")) as rig:
            gait = ROSTER[rig.name].gait
            for _ in range(2):
                rig.walk(True)
                for _ in range(60):
                    rig.step(1/60, 0, 0., 0., redraw=False)
                self.assertAlmostEqual(rig.walk_phase()*gait.cycles, 1., places=4)
                self.assertAlmostEqual(rig.walk_speed, gait.stride*rig.scale/DENSITY, places=4)
                rig.walk(False)
                rig.step(.4, 0, 0., 0., redraw=False)

    def test_planted_soles_match_travel_on_both_sides_of_every_stride(self):
        """检查每轮步态的两侧支撑脚不会滑步或离地，另一只脚能迈起。"""
        roles = ("圣约送葬人", "玛恩纳", "棘刺", "烛煌", "妮芙", "伊芙利特", "荒芜拉普兰德",
                 "凯尔希", "酒神", "锏", "白金", "望", "可露希尔", "凛御银灰", "圣聆初雪")
        for role in roles:
            with self.subTest(role=role), closing(Rig(role)) as rig:
                gait = ROSTER[role].gait
                scale = rig.scale / DENSITY
                for cycle in range(gait.cycles):
                    for side, sole in enumerate((gait.left, gait.right)):
                        mid = cycle + gait.left_midstance + .5 * side
                        for offset in (-.17, -.085, 0., .085, .17):
                            rig.set_walk_phase(((mid + offset) / gait.cycles) % 1.)
                            rig.step(0., 0, 0., 0., redraw=False)
                            xs, ys = rig.support(), rig.support(math.pi / 2)
                            target = (sole.midstance_x - offset * gait.stride) * scale
                            self.assertAlmostEqual(xs[side], target, delta=.25)
                            self.assertAlmostEqual(ys[side], gait.floor * scale, delta=.25)
                            if offset == 0.:
                                self.assertGreater(ys[1-side] - ys[side], 2.)

    def test_lemuen_uses_the_wheels_for_support_while_stopping_and_starting(self):
        """轮椅停下和启动时，以轮圈底部保持接地。"""
        rig = Rig("蕾缪安")
        self.addCleanup(rig.close)
        rig.step(.4, 0, 0., 0., redraw=False)
        floor = rig.support()[2]
        for walking in (False, True):
            rig.walk(walking)
            for _ in range(60):
                rig.step(1/60, 0, 0., 0., redraw=False)
                self.assertAlmostEqual(rig.support()[2], floor, delta=.5)
            if not walking:
                # Tilting onto either wheel must project the rim, not a hidden ankle.
                for angle in (-.4, .4):
                    self.assertLess(rig.support(angle)[2], floor - 10.)

    def test_wisdel_feet_stay_continuous_and_planted_across_walk_cycles(self):
        """验证维什戴尔走路循环交接时脚底连续并保持接地。"""
        role = "维什戴尔"
        rig = Rig(role)
        self.addCleanup(rig.close)
        gait = ROSTER[role].gait
        # The authored Move clip lasts eight seconds and contains six strides.
        samples = 8 * 60
        stride = gait.stride * rig.scale / DENSITY
        previous = None
        planted = [[], []]
        with patch.object(rig, "draw"):
            for frame in range(samples + 1):
                phase = (frame % samples) / samples
                rig.set_walk_phase(phase)
                rig.step(0., 0, 0., 0.)
                positions = tuple(zip(rig.support()[:2], rig.support(math.pi / 2)[:2]))
                if previous is not None:
                    for foot, last in zip(positions, previous):
                        self.assertLess(math.dist(foot, last), .024*stride)
                previous = positions
                for side, (x, _) in enumerate(positions):
                    offset = math.remainder(phase * gait.cycles - gait.left_midstance - .5 * side, 1.)
                    if abs(offset) <= .17:
                        # Cancel the body's travel to compare the support foot
                        # in desktop coordinates over each planted interval.
                        planted[side].append(x + offset * stride)
        for samples_on_floor in planted:
            self.assertLess(max(samples_on_floor) - min(samples_on_floor), .0024*stride)
