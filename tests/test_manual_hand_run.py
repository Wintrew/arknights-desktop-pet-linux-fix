"""Hand contact, side changes and projected footfalls under keyboard control."""
import unittest
from types import SimpleNamespace

from PySide6.QtCore import QRect, Qt

from deskpet.animation.actions._running import foot_sample
from deskpet.animation.actions.hand_run import HandRun
from deskpet.animation.contacts import world_anchor
from deskpet.desktop.manual_control import ManualControl
from tests.test_high_five import PosedPet


class Runner(PosedPet):
    def basis(self):
        return super().basis().scale(self.control.scale, self.control.scale)


class ManualHandRunTest(unittest.TestCase):
    def pair(self, positions):
        area = QRect(190, -70, 800, 600)
        screen = SimpleNamespace(availableGeometry=lambda: area)
        runners = []
        for role, x in zip(("阿米娅", "予愿安洁莉娜"), positions):
            pet = Runner(role, 60, screen, x)
            self.addCleanup(pet.rig.close)
            pet.control = ManualControl(None)
            pet.control.area = area
            runners.append(pet)
        actor, guest = runners
        self.control = actor.control
        self.control.active = True
        self.control.guide = SimpleNamespace(present=lambda *args: None, isVisible=lambda: False)
        self.control.order = SimpleNamespace(sync=lambda pet, **kwargs: None)
        pair = HandRun(actor, guest)
        self.assertTrue(pair.can_start)
        while pair.elapsed < pair.approach_time+.35:
            self.assertTrue(pair.advance(.025))
        return pair

    def check_contact(self, pair):
        self.assertAlmostEqual(pair.passenger.root.x()-pair.actor.root.x(),
                               pair.toward*pair.gap*self.control.scale)
        a, b = (world_anchor(p, "hand", hand) for p, hand in zip(pair.pets, pair.hands))
        self.assertLess((a-b).manhattanLength(), 7.)

    def test_join_without_runway_then_reverse_without_swapping_partners(self):
        pair = self.pair((210., 270.))
        self.assertAlmostEqual(pair.actor.root.x(), pair.area.left()+pair.margins[0])
        start = pair.actor.root.x()
        for _ in range(95):
            self.assertTrue(pair.advance(.04))
        self.assertEqual(pair.actor.root.x(), start)
        self.check_contact(pair)
        for key, direction in ((Qt.Key_Right, 1), (Qt.Key_A, -1)):
            self.control.keys = {key}
            for _ in range(14):
                previous = pair.actor.root.x()
                self.assertTrue(pair.advance(.025))
                self.assertAlmostEqual(pair.actor.root.x()-previous, direction*220*.025)
                self.assertTrue(all(p.facing == direction for p in pair.pets))
                self.check_contact(pair)
            self.control.keys.clear()
            stopped = pair.actor.root.x()
            for _ in range(10):
                self.assertTrue(pair.advance(.025))
            self.assertEqual(pair.actor.root.x(), stopped)
            self.assertTrue(all(p.angle == 0. for p in pair.pets))
            self.check_contact(pair)

    def test_depth_scales_gap_and_feet_and_stops_at_the_far_edge(self):
        pair = self.pair((632., 548.))
        self.control.keys = {Qt.Key_W}
        planted = 0
        for _ in range(75):
            self.assertTrue(pair.advance(.025))
            self.check_contact(pair)
            if pair.run_blend == 1.:
                pet = pair.actor
                for side in range(2):
                    phase = pair.travel/pair.stride+.5*side
                    if foot_sample(phase, pair.stride, pet.rig.standing_height)[1] == 0.:
                        sole = pet.root+pet.basis().map(pet.rig.sole_point(side))
                        self.assertAlmostEqual(sole.y(), pair.floor, delta=1.5)
                        planted += 1
        self.assertGreater(planted, 10)
        self.assertEqual(self.control.depth, self.control.span)
        self.assertEqual(pair.run_blend, 0.)
        self.control.keys = {Qt.Key_Down}
        for _ in range(75):
            self.assertTrue(pair.advance(.025))
        self.assertEqual(self.control.depth, 0.)
        self.check_contact(pair)
