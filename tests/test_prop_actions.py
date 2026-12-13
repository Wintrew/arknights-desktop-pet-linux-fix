"""Check prop contacts and gesture prerequisites on the actual rigs."""
import unittest
from unittest.mock import patch

from PySide6.QtGui import QTransform

from deskpet.animation.actions.use_item import UseItem, clipboard_image
from deskpet.animation.interaction_props import INTERACTION_PROPS
from deskpet.animation.policy_source import load_policy_source
from deskpet.animation.rig import Rig
from tests.test_gesture_action import Actor, Screen


class PropActionTest(unittest.TestCase):
    def actor(self, role, size=1., carrying=False):
        rig = Rig(role, size)
        self.addCleanup(rig.close)
        actor = Actor(rig, Screen(), carrying=carrying)
        actor.face_override = None
        return actor

    def start(self, actor):
        prop = INTERACTION_PROPS["clipboard"]
        action = UseItem(actor, duration=1.6, intensity=1., target=None, prop=prop,
                         image=clipboard_image(prop.source_role))
        actor.mode = "gesture"
        return action

    def test_reading_keeps_the_clipboard_below_the_eyes_across_sizes_and_facings(self):
        for role, size, facing in (("阿米娅", 1., -1), ("塔露拉（友方）", .6, 1),
                                   ("异客", .8, -1), ("大肥鱼", .6, 1)):
            with self.subTest(role=role):
                actor = self.actor(role, size)
                actor.facing = facing
                action = self.start(actor)
                for frame in range(25):
                    self.assertTrue(action.advance(.04))
                    if 19 <= frame <= 23:
                        top = actor.rig.palm(action.hand).y()+QTransform().rotate(action.angle).mapRect(action.rect).top()
                        self.assertGreaterEqual(top, actor.rig.mouth().y()-2.)

    def test_occupied_hand_and_manual_expression(self):
        self.assertFalse(UseItem.can_start(self.actor("塔露拉（友方）", carrying=True)))
        actor = self.actor("阿米娅", carrying=True)
        actor.face_override = 0
        action = self.start(actor)
        self.assertNotEqual(action.hand, actor.rig.carry_side)
        with patch.object(actor.rig, "set_action_face") as face:
            action.advance(.8)
            face.assert_not_called()
        action.release(interrupted=True)
        self.assertTrue(actor.rig.carrying)
        self.assertEqual(actor.mode, "walk")

    def test_muelsyse_uses_her_own_clipboard(self):
        actor = self.actor("缪尔赛思")
        self.assertTrue(UseItem.can_start(actor))
        action = self.start(actor)
        self.assertIsNone(action.hand)
        self.assertTrue(action.advance(.65))
        self.assertTrue(action.paint_item(None).isEmpty())
        action.release()
        actor.rig.clipboard_dropped = True
        self.assertFalse(UseItem.can_start(actor))

    def test_policy_only_accepts_known_props_and_supported_parameters(self):
        for args in ('item="../file"', 'item=True', 'item="clipboard", duration_s=0.1',
                     'item="clipboard", target="partner"', 'item="sanity_potion"', ''):
            with self.subTest(args=args), self.assertRaises(ValueError):
                load_policy_source(f"use_item({args})")
        for key in INTERACTION_PROPS:
            self.assertEqual(load_policy_source(f'use_item(item="{key}")')["item"], key)
