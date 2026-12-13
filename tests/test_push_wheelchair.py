"""Exercise the real passenger mesh, arm IK and grip pixels without a desktop."""
import unittest

from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QTransform

from deskpet.animation.actions.push_wheelchair import PushWheelchair
from deskpet.animation.contacts import world_anchor
from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import DENSITY, Rig


class _Screen:
    def availableGeometry(self):
        return QRect(-1440, 70, 1440, 820)


class _Partner:
    display = _Screen()
    face_override = None
    mode = "pair"
    facing = 1
    angle = 0.

    def __init__(self, rig, x):
        self.rig = rig
        self.size_percent = round(100*rig.scale)
        self.root = QPointF(x, 880.)

    def basis(self):
        return QTransform().rotateRadians(self.angle).scale(self.facing, 1.)

    def redraw(self):
        pass


class PushWheelchairTest(unittest.TestCase):
    def pet(self, name, x, *, outfit="", scale=1.):
        rig = Rig(name, factor=scale, outfit=outfit)
        self.addCleanup(rig.close)
        rig.walk(False)
        rig.step(.25, 0, 0., 0.)
        return _Partner(rig, x)

    def check_contact(self, pair):
        actor, chair = pair.pets
        self.assertEqual(actor.facing, chair.facing)
        self.assertAlmostEqual(pair.direction*(chair.root.x()-actor.root.x()), pair.gap)
        self.assertAlmostEqual(chair.root.y()-chair.rig.support()[2], pair.floor, delta=.1)
        self.assertEqual(len(pair.grips), len(pair.hands))
        inverse, _ = chair.basis().inverted()
        rig = chair.rig
        for side, target in pair.grips.items():
            palm = world_anchor(actor, "hand", side)
            self.assertLess((palm-target).manhattanLength(), 1.5)
            # Check the actual chair image independently of IK. The palm
            # should cover a solid push grip, not stop in transparent space.
            local = inverse.map(palm-chair.root)
            pixel = ((rig.base+local*DENSITY)*(rig.frame.width()/rig.size)).toPoint()
            self.assertTrue(rig.paint_region.contains(pixel))
            self.assertGreater(rig.frame.pixelColor(pixel).alpha(), 180)

    def test_both_lemuen_chairs_roll_in_either_direction(self):
        for outfit, _ in outfit_choices("蕾缪安"):
            for direction in (-1, 1):
                with self.subTest(outfit=outfit, direction=direction):
                    pusher = self.pet("阿米娅", -720.-direction*160., scale=.85)
                    rider = self.pet("蕾缪安", -720., outfit=outfit)
                    pair = PushWheelchair(pusher, rider)
                    self.assertTrue(pair.can_start)
                    self.assertFalse(pair.running)
                    self.assertEqual(pair.direction, direction)
                    pair.advance(pair.approach_time)
                    pair.advance(pair.grasp_time)
                    self.assertAlmostEqual(rider.root.x(), pair.stage)
                    previous = pair.stage
                    increments = []
                    for _ in range(30):
                        pair.advance(pair.duration/30.)
                        self.check_contact(pair)
                        self.assertAlmostEqual(pusher.angle, 0.)
                        increments.append(direction*(rider.root.x()-previous))
                        previous = rider.root.x()
                    self.assertGreater(min(increments), 0.)
                    self.assertAlmostEqual(sum(increments), pair.distance)
                    self.assertLess(increments[0], increments[10])
                    self.assertLess(increments[-1], increments[10])
                    self.assertFalse(pair.advance(pair.release_time+.01))

    def test_exusiai_runs_but_the_rider_stays_grounded(self):
        pusher = self.pet("新约能天使", -780.)
        rider = self.pet("蕾缪安", -620.)
        pair = PushWheelchair(pusher, rider)
        self.assertTrue(pair.running)
        pair.advance(pair.approach_time+pair.grasp_time)
        pair.advance(pair.ramp)
        start = rider.root.x()
        airborne = False
        for _ in range(35):
            pair.advance(.02)
            self.check_contact(pair)
            self.assertGreater(pusher.angle, 0.)
            soles = (pusher.root+pusher.basis().map(pusher.rig.sole_point(i)) for i in (0, 1))
            airborne |= all(sole.y() < pair.floor-1. for sole in soles)
        self.assertTrue(airborne)
        self.assertGreater(rider.root.x()-start, 1.6*pusher.rig.walk_speed*.7)
        self.assertAlmostEqual(rider.angle, 0.)

    def test_edge_hold_does_not_restart_or_skip_the_release(self):
        actor = self.pet("万顷", -255.)
        rider = self.pet("蕾缪安", -80.)
        pair = PushWheelchair(actor, rider)
        self.assertTrue(pair.can_start)
        pair.hold = True
        pair.advance(pair.approach_time+pair.grasp_time+pair.duration)
        docked = rider.root.x()
        self.assertLess(docked, pair.area.right()-.38*rider.rig.standing_height)
        self.assertTrue(pair.advance(1.))
        self.check_contact(pair)
        self.assertAlmostEqual(rider.root.x(), docked)
        pair.hold = False
        self.assertTrue(pair.advance(.05))
        self.assertFalse(pair.advance(pair.release_time))
        pair.release()
        self.assertEqual((actor.mode, rider.mode), ("walk", "walk"))

    def test_interrupt_removes_the_extra_grips_from_the_passenger_frame(self):
        actor = self.pet("新约能天使", -830.)
        rider = self.pet("蕾缪安", -645.)
        rider.rig.set_render_density(1.5)
        pair = PushWheelchair(actor, rider)
        pair.advance(pair.approach_time+pair.grasp_time+.46)
        self.check_contact(pair)
        before = rider.rig.frame.copy()
        pair.release(interrupted=True)
        self.assertFalse(pair.grips)
        self.assertNotEqual(before, rider.rig.frame)
        self.assertEqual((actor.mode, rider.mode), ("walk", "walk"))

    def test_only_a_standing_pusher_can_push_a_wheelchair(self):
        actor = self.pet("阿米娅", -780.)
        standing = self.pet("万顷", -620.)
        rider = self.pet("蕾缪安", -780.)
        self.assertFalse(PushWheelchair(actor, None).can_start)
        self.assertFalse(PushWheelchair(actor, standing).can_start)
        self.assertFalse(PushWheelchair(rider, standing).can_start)
