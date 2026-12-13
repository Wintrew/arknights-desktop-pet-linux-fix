"""Exercise bowing and expression priority on a real Spine rig."""
import unittest

from deskpet.animation.actions.bow import Bow
from deskpet.animation.rig import Rig
from tests.test_gesture_action import Actor, Screen


class BowTest(unittest.TestCase):
    def setUp(self):
        self.screen = Screen()

    def actor(self):
        rig = Rig("阿米娅", .55)
        self.addCleanup(rig.close)
        actor = Actor(rig, self.screen, carrying=True, mode="hover")
        actor.face_override = None
        return actor

    def bow(self, actor, *, target=None, intensity=1.):
        motion = Bow(actor, duration=1., intensity=intensity, target=target)
        actor.mode = "gesture"
        return motion

    def test_bows_towards_partner_with_both_feet_planted_and_recovers(self):
        actor, idle = self.actor(), self.actor()
        idle.root.setX(actor.root.x()-80.)
        motion = self.bow(actor, target=idle)
        control = self.bow(idle, intensity=0.)
        self.assertEqual(actor.facing, -1)
        motion.advance(.5)
        control.advance(.5)
        forward = actor.rig.head_bounds().center().x()-idle.rig.head_bounds().center().x()
        self.assertGreater(forward, 4.)
        for side in (0, 1):
            self.assertEqual(actor.rig.sole_point(side), idle.rig.sole_point(side))
        self.assertTrue(actor.rig.carrying)
        self.assertEqual(actor.root.x(), 320.)

        self.assertFalse(motion.advance(.5))
        control.advance(.5)
        self.assertEqual(actor.rig.frame, idle.rig.frame)
        motion.release()
        self.assertEqual((actor.mode, actor.facing), ("hover", 1))

    def test_smile_respects_manual_expression_and_restores_on_interruption(self):
        smiling, locked = self.actor(), self.actor()
        locked.face_override = 5  # Actor.reaction supplies this expression.
        first, second = self.bow(smiling), self.bow(locked)
        first.advance(.5)
        second.advance(.5)
        self.assertEqual(smiling.rig.head_bounds(), locked.rig.head_bounds())
        self.assertNotEqual(smiling.rig.frame, locked.rig.frame)

        first.release(interrupted=True)
        second.release(interrupted=True)
        self.assertEqual(smiling.rig.frame, locked.rig.frame)
        self.assertEqual(smiling.mode, "hover")
