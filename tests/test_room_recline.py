"""Check the room adapter against the original Spine action clips."""
from contextlib import closing
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtGui import QTransform

from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import Rig
from deskpet.animation.roster import ROSTER
from deskpet.rooms import recline


def actor(rig):
    rig.walk(False)
    rig.step(.4, 1, 0., 0.)
    return SimpleNamespace(rig=rig, facing=1, angle=0., side=1,
                           mode="hover", control=SimpleNamespace(scale=.8))


class ReclineTest(unittest.TestCase):
    def test_authored_pose_moves_without_sliding_and_restores_idle(self):
        with closing(Rig("阿米娅", .7)) as rig:
            pet = actor(rig)
            initial = rig.head_bounds()
            state = recline.start(pet)
            self.assertEqual(pet.mode, "hover")
            self.assertGreater(rig.paint_rect().width(), rig.paint_rect().height())
            first = rig.frame.copy()
            offset = state.offset(pet)
            state.step(.65)
            self.assertNotEqual(first, rig.frame)
            self.assertEqual(state.offset(pet), offset)
            pet.control.scale *= .5
            self.assertEqual(state.offset(pet), offset*.5)
            rig.set_scale(1.4)
            self.assertEqual(state.offset(pet), offset)
            pet.facing = -1
            state.step(.2)
            self.assertEqual(state.offset(pet).x(), -offset.x())
            self.assertEqual(state.offset(pet).y(), offset.y())
            rig.set_scale(.7)
            state.stop()
            state.stop()
            self.assertLess((rig.head_bounds().center()-initial.center()).manhattanLength(), .1)
            self.assertEqual(pet.angle, 0.)

    def test_head_and_feet_follow_the_headboard_in_both_directions(self):
        for name in ("阿米娅", "牙仙", "37", "十四行诗"):
            with self.subTest(role=name), closing(Rig(name, .6)) as rig:
                pet = actor(rig)
                state = recline.start(pet)
                for facing in (1, -1):
                    pet.facing = facing
                    state.step(.15)
                    transform = QTransform().rotateRadians(pet.angle).scale(facing, 1)
                    head = transform.map(rig.head_bounds().center()) * pet.control.scale + state.offset(pet)
                    foot = transform.map(rig.sole_point(0)) * pet.control.scale + state.offset(pet)
                    self.assertLess(facing*head.x(), 0)
                    self.assertGreater(facing*foot.x(), 0)
                    self.assertGreater(abs(head.x()-foot.x()), abs(head.y()-foot.y()))
                state.stop()
                self.assertEqual(pet.angle, 0.)

    def test_missing_clip_does_not_change_the_pose(self):
        with closing(Rig()) as rig:
            pet = actor(rig)
            frame = rig.frame.copy()
            with patch.object(rig.api, "model_sleep", return_value=0):
                self.assertIsNone(recline.start(pet))
            self.assertEqual(rig.frame, frame)
            self.assertEqual(pet.angle, 0.)

    def test_each_role_and_outfit_has_a_playable_sleep_clip(self):
        for name in ROSTER:
            for key, title in outfit_choices(name):
                with self.subTest(role=name, outfit=title), closing(Rig(name, .4, outfit=key)) as rig:
                    pet = actor(rig)
                    state = recline.start(pet)
                    self.assertIsNotNone(state)
                    state.step(.5)
                    self.assertFalse(rig.paint_rect().isEmpty())
                    state.stop()
