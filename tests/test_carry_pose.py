"""Sample real rigs with the idle clip frozen to isolate the carry pose."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRect
from PySide6.QtGui import QRegion

from deskpet.animation.actions.carry import Carry, _restless_passengers
from deskpet.animation.contacts import world_anchor
from tests.test_high_five import PosedPet


class CarryPoseTest(unittest.TestCase):
    def pair(self, role, direction=1):
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1200, 700))
        actor = PosedPet("阿米娅", 100, screen, 500.)
        rider = PosedPet(role, 100, screen, 500.+direction*150.)
        for pet in (actor, rider):
            self.addCleanup(pet.rig.close)
        rider.facing = direction
        pair = Carry(actor, rider)
        actor.root.setX(pair.staging_x)
        pair.advance(.04)
        rider.angle = pair.angle
        return pair

    def test_both_directions_support_one_side_and_let_the_wrists_hang(self):
        for direction in (-1, 1):
            pair = self.pair("伊芙利特", direction)
            pair.elapsed = pair.lift_time
            pair.pose_passenger(0., 1.)
            rider = pair.passenger
            offset = (pair.shoulder_driver().x()-pair.actor.root.x())*direction
            self.assertGreater(offset, .08*pair.height)
            for arm in rider.rig.profile.hand_sides:
                drop = world_anchor(rider, "hand", arm)-world_anchor(rider, "shoulder", arm)
                self.assertGreater(drop.y(), .6*rider.rig.arm_span(arm))

    def test_only_restless_rider_kicks_then_settles(self):
        def boots(pair, seconds):
            pair.elapsed = pair.lift_time+seconds
            pair.pose_passenger(0., 1.)
            pet = pair.passenger
            return tuple(pet.basis().map(pet.rig.sole_point(i)-pet.rig.hip()).y() for i in (0, 1))

        for role, kicks in (("伊芙利特", True), ("缄默德克萨斯", False)):
            pair = self.pair(role)
            start = boots(pair, 0.)
            first, second = boots(pair, .32), boots(pair, .54)
            if kicks:
                self.assertGreater(first[0]-second[0], 15.)
                self.assertGreater(second[1]-first[1], 15.)
            else:
                self.assertEqual(first, start)
                self.assertEqual(second, start)
            self.assertEqual(boots(pair, 1.5), start)

    def test_missing_cards_keep_rider_relaxed(self):
        _restless_passengers.cache_clear()
        self.addCleanup(_restless_passengers.cache_clear)
        with patch("deskpet.animation.actions.carry.load_roster_cards", side_effect=FileNotFoundError):
            self.assertFalse(self.pair("伊芙利特").struggles)

    def test_long_accessory_swapping_sides_does_not_snap_the_rider(self):
        pair = self.pair("伊芙利特")
        rider = pair.passenger
        pair.elapsed = pair.lift_time
        pair.pose_passenger(0., 1.)
        previous = pair.angle
        # Put the lowest point first beyond the head, then beyond the feet.
        for y in (-200, -10):
            rider.silhouette = lambda: QRegion(120, y, 30, 40)
            for _ in range(5):
                rider.angle = pair.angle
                pair.apply_contact(1/60, 1., rider.root)
                self.assertLess(abs(previous-rider.angle), .10)
                self.assertLess((pair.shoulder_driver()-pair.passenger_anchor()).manhattanLength(), 1.)
                previous = rider.angle
        self.assertGreater(pair.extra_lift, 0.)
        self.assertLessEqual(pair.extra_lift, .13*pair.height)
