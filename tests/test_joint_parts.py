"""Pose and raster checks for the independently composited contact joints."""
import unittest

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter

from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import ALL_PARTS, FOOT, FOREARM, HEAD, PALM, SHIN, UPPER_ARM, Rig


class JointPartsTest(unittest.TestCase):
    def rig(self, role, skin=""):
        key = next(k for k, label in outfit_choices(role) if label == skin) if skin else ""
        rig = Rig(role, .75, outfit=key)
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.32, 0, 0., 0.)
        return rig

    def render(self, rig, parts):
        image = QImage(400, 400, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        p = QPainter(image)
        p.translate(200., 300.)
        transform = p.transform()
        try:
            actual = rig.paint_parts(p, parts)
            self.assertEqual(transform, p.transform())
            self.assertEqual(actual, rig.parts_bounds(parts))
        finally:
            p.end()
        return image

    def test_elbows_bend_down_for_forward_and_trailing_grips(self):
        for role, skin in (("阿米娅", "报童"), ("凯尔希", ""), ("塔露拉（友方）", "")):
            rig = self.rig(role, skin)
            for side in rig.profile.hand_sides:
                for direction in (-1, 1):
                    with self.subTest(role=role, side=side, direction=direction):
                        rig.step(.03, 0, 0., 0.)
                        shoulder = rig.shoulder(side)
                        target = shoulder + QPointF(direction*.58, .08)*rig.arm_span(side)
                        rig.aim_hand(side, target, elbow_down=True)
                        self.assertGreater(rig.elbow(side).y(), target.y())
                        self.assertLess((rig.palm(side)-target).manhattanLength(), .1)
                        self.assertEqual(rig.shoulder(side), shoulder)

    def test_distinct_joint_groups_and_head_matte(self):
        for role, skin in (("阿米娅", "报童"), ("凯尔希", ""), ("凯尔希", "残余"), ("大肥鱼", "")):
            with self.subTest(role=role, skin=skin):
                rig = self.rig(role, skin)
                head = self.render(rig, HEAD)
                mouth = (rig.mouth()+QPointF(200, 300)).toPoint()
                self.assertGreater(head.pixelColor(mouth).alpha(), 235)
                full = self.render(rig, ALL_PARTS)
                p = QPainter(full)
                try:
                    p.translate(200., 300.)
                    p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
                    rig.paint_parts(p, HEAD)
                    self.assertEqual(p.compositionMode(), QPainter.CompositionMode_DestinationOut)
                finally:
                    p.end()
                self.assertLess(full.pixelColor(mouth).alpha(), 20)
                self.assertTrue(any(full.constBits()[3::4]))
                for side in rig.profile.hand_sides:
                    pieces = []
                    for group in (UPPER_ARM, FOREARM, PALM, SHIN, FOOT):
                        piece = self.render(rig, group[side])
                        self.assertTrue(any(piece.constBits()[3::4]))
                        self.assertNotIn(piece, pieces)
                        pieces.append(piece)

    def test_complement_removes_the_outstretched_hand(self):
        rig = self.rig("阿米娅")
        side = 0
        target = rig.shoulder(side)+QPointF(.98, .05)*rig.arm_span(side)
        rig.aim_hand(side, target, elbow_down=True)
        hand = FOREARM[side] | PALM[side]
        palm = (rig.palm(side)+QPointF(200, 300)).toPoint()
        self.assertGreater(self.render(rig, hand).pixelColor(palm).alpha(), 235)
        self.assertEqual(self.render(rig, ~hand).pixelColor(palm).alpha(), 0)
        empty = self.render(rig, 0)
        self.assertFalse(any(empty.constBits()[3::4]))

    def test_single_bone_costume_keeps_its_entire_arm_in_the_grip_pass(self):
        rig = self.rig("维什戴尔", "绝对主角")
        head = self.render(rig, HEAD)
        for side in rig.profile.hand_sides:
            shoulder = rig.shoulder(side)
            target = shoulder + QPointF(1 if side == 0 else -1, 0)*rig.arm_span(side)
            rig.aim_hand(side, target, elbow_down=True)
            self.assertEqual(head, self.render(rig, HEAD))
            self.assertTrue(rig.parts_bounds(UPPER_ARM[side] | FOREARM[side]).isEmpty())
            self.assertTrue(rig.parts_bounds(PALM[side]).contains(rig.palm(side)))


if __name__ == "__main__":
    unittest.main()
