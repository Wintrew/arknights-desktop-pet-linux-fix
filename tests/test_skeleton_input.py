import ctypes
import unittest

from deskpet.animation.rig import ROOT, load_library
from deskpet.animation.roster import ROSTER


class SkeletonInputTest(unittest.TestCase):
    def test_truncated_model_reports_failure_and_complete_model_still_opens(self):
        """验证截断骨骼数据会报告失败，完整骨骼仍能正常加载。"""
        api = load_library()
        role = ROSTER["阿米娅"]
        asset = ROOT / "assets" / role.asset
        atlas = asset.with_suffix(".atlas").read_bytes()
        skeleton = asset.with_suffix(".skel").read_bytes()
        g = role.gait
        gait = (ctypes.c_float * 13)(g.cycles, g.left_midstance, g.stride, g.floor,
                                     *g.left, *g.right, g.playback_rate)

        # Missing header, incomplete string, partial body and missing final byte.
        for length in (0, 2, len(skeleton) // 2, len(skeleton) - 1, len(skeleton)):
            with self.subTest(length=length):
                data = skeleton[:length]
                handle = api.model_open(atlas, len(atlas), data, len(data), None, gait,
                                        g.keep_authored_pose, role.foreground_dance_arm)
                try:
                    self.assertEqual(bool(handle), length == len(skeleton))
                finally:
                    api.model_close(handle)
