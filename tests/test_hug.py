import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QPointF, QRect

from deskpet.animation.actions.hug import Hug
from deskpet.animation.contacts import world_anchor
from tests.test_high_five import PosedPet


class HugTest(unittest.TestCase):
    def pets(self, roles, sizes, xs):
        screen = SimpleNamespace(availableGeometry=lambda: QRect(160, -50, 800, 570))
        pets = tuple(PosedPet(role, size, screen, x) for role, size, x in zip(roles, sizes, xs))
        for pet in pets:
            self.addCleanup(pet.rig.close)
            pet.raise_ = Mock()
            pet.rig.set_action_face = Mock(wraps=pet.rig.set_action_face)
            pet.rig.set_blink = Mock(wraps=pet.rig.set_blink)
        return pets

    @patch("deskpet.animation.actions.hug.ContactOverlay")
    def test_one_arm_mixed_sizes_and_expression_sequence(self, overlay):
        actor, partner = self.pets(("阿米娅", "塔露拉（友方）"), (100, 60), (650., 460.))
        hug = Hug(actor, partner)
        self.assertTrue(hug.can_start)
        self.assertEqual(hug.hands[1], [0])
        samples = 0
        while hug.advance(.04):
            elapsed = hug.elapsed-hug.approach_time
            if hug.contact_start <= elapsed <= hug.contact_end:
                self.assertEqual((actor.facing, partner.facing), (-1, 1))
                for pet, other, hands in zip(hug.pets, reversed(hug.pets), hug.hands):
                    chest, hip = world_anchor(other, "chest"), world_anchor(other, "hip")
                    for hand in hands:
                        palm = world_anchor(pet, "hand", hand)
                        self.assertGreaterEqual(palm.y(), chest.y()-2.)
                        self.assertLessEqual(palm.y(), hip.y()+2.)
                        self.assertLess(abs(palm.x()-chest.x()), .13*other.rig.standing_height)
                    self.assertAlmostEqual(pet.root.y()-pet.rig.support()[2], hug.floor)
                samples += 1
        self.assertGreater(samples, 15)
        for pet in hug.pets:
            changes = [call.args[0] for call in pet.rig.set_action_face.call_args_list]
            self.assertEqual(set(changes), {1})
            phases = [call.args[0] for call in pet.rig.set_blink.call_args_list]
            self.assertGreaterEqual(len(phases), 4)
            self.assertEqual(phases, sorted(phases))
            self.assertLess(phases[0], .25)
            self.assertGreater(phases[-1], .75)
        partner.raise_.assert_called_once()
        overlay.return_value.refresh.assert_called_with(actor, partner, hug.hands[0][0])
        hug.release()
        self.assertEqual((actor.mode, partner.mode), ("walk", "walk"))
        overlay.return_value.close.assert_called_once()

    @patch("deskpet.animation.actions.hug.ContactOverlay")
    def test_clipboard_smaller_actor_and_grab_preserve_pose(self, overlay):
        actor, partner = self.pets(("缪尔赛思", "Mon3tr"), (60, 100), (320., 510.))
        actor.face_override = 0
        hug = Hug(actor, partner)
        self.assertTrue(hug.can_start)
        self.assertEqual(len(hug.hands[0]), 1)
        clipboard_side = max((0, 1), key=lambda side: actor.rig.shoulder(side).x())
        self.assertNotIn(clipboard_side, hug.hands[0])
        with patch.object(actor.rig, "aim_hand", wraps=actor.rig.aim_hand) as aim:
            while hug.elapsed < hug.approach_time+hug.contact_start+.12:
                hug.advance(.04)
            self.assertEqual({c.args[0] for c in aim.call_args_list}, set(hug.hands[0]))
        actor.rig.set_action_face.assert_not_called()
        actor.rig.set_blink.assert_not_called()
        actor.raise_.assert_called_once()
        overlay.return_value.refresh.assert_called_with(partner, actor, hug.hands[1][0])
        hand = hug.hands[0][0]
        palm = QPointF(world_anchor(actor, "hand", hand))
        hug.release(actor, interrupted=True)
        self.assertEqual(world_anchor(actor, "hand", hand), palm)
        self.assertEqual(partner.mode, "walk")
        self.assertFalse(hug.still_available())
        overlay.return_value.close.assert_called_once()
