"""Joint coverage is checked in pixels as well as at the two palm anchors."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from deskpet.animation.actions.carry import Carry
from deskpet.animation.actions.drag import Drag
from deskpet.animation.actions.hand_run import HandRun
from deskpet.animation.actions.high_five import HighFive
from deskpet.animation.actions.hug import Hug
from deskpet.animation.contact_layers import contact_layers, paint_contact
from deskpet.animation.contacts import world_anchor
from deskpet.animation.outfits import outfit_choices
from deskpet.animation.rig import FOOT, FOREARM, HEAD, PALM, SHIN, UPPER_ARM, Rig
from tests.test_high_five import PosedPet


class Chip:
    """A tiny rig whose upper arm, sleeve, hand and face occupy known pixels."""

    def __init__(self, parts, root=QPointF(), facing=1):
        self.parts = parts
        self.rig = self
        self.root = root
        self.facing = facing

    def basis(self):
        return QTransform().scale(self.facing, 1.)

    def paint_rect(self):
        return QRectF(0, 0, 24, 12)

    def paint(self, painter):
        painter.fillRect(QRectF(2, 0, 18, 12), Qt.white)

    def paint_parts(self, painter, mask):
        for flag, start, size, colour in self.parts:
            if flag & mask:
                painter.fillRect(QRectF(start, 0, size, 12), QColor(colour))


def render_patch(pair, bounds, density):
    tile = QImage(bounds.size()*density, QImage.Format_ARGB32_Premultiplied)
    tile.setDevicePixelRatio(density)
    tile.fill(Qt.transparent)
    p = QPainter(tile)
    try:
        p.translate(-QPointF(bounds.topLeft()))
        paint_contact(p, pair, density)
    finally:
        p.end()
    return tile


class ContactLayerTests(unittest.TestCase):
    def test_hug_wraps_only_below_face_and_inside_silhouette(self):
        front = Chip([(HEAD, 8, 3, 'blue')])
        back = Chip([(UPPER_ARM[1], 0, 19, 'red'), (FOREARM[1], 4, 9, 'green'),
                     (PALM[1], 12, 12, 'yellow')])
        pair = SimpleNamespace(pets=(front, back), front_index=0, contact_active=True,
                               action="hug", hands=([0], [1, 0]))
        for ratio in (1., 1.5, 2.):
            for direction in (-1, 1):
                front.facing = back.facing = direction
                front.root = back.root = QPointF(24 if direction == -1 else 0, 0)
                q = render_patch(pair, QRect(0, 0, 24, 12), ratio)
                for x, c in ((3, None), (6, 'green'), (9, None), (15, 'yellow'), (22, None)):
                    px = int((24-x if direction == -1 else x)*ratio)
                    self.assertEqual(q.pixelColor(px, 4), QColor(c) if c else QColor(Qt.transparent))

    def test_joined_palms_interleave_and_follow_a_turn(self):
        front = Chip([(FOREARM[0], 4, 10, 'green'), (PALM[0], 10, 5, 'red')])
        back = Chip([(FOREARM[1], 3, 6, 'blue'), (PALM[1], 8, 4, 'yellow')])
        pair = SimpleNamespace(pets=(front, back), front_index=0, contact_active=True,
                               action='hand_run', hands=(0, 1))
        for action in ('hand_run', 'high_five'):
            pair.action = action
            q = render_patch(pair, QRect(0, 0, 24, 12), 1.)
            for x, c in ((3, 'blue'), (6, 'green'), (9, 'yellow'), (11, 'red')):
                self.assertEqual(q.pixelColor(x, 4), QColor(c))
            # The front hand alone must not overpaint its own sleeve.
            self.assertEqual(q.pixelColor(13, 4).alpha(), 0)
        back.parts.append((HEAD, 8, 2, 'black'))
        q = render_patch(pair, QRect(0, 0, 24, 12), 1.)
        self.assertEqual(q.pixelColor(9, 4).alpha(), 0)
        pair.hands = (1, 0)
        self.assertEqual(render_patch(pair, QRect(0, 0, 24, 12), 1.).pixelColor(11, 4).alpha(), 0)
        pair.hands = (0, 1)
        pair.contact_active = False
        self.assertEqual(render_patch(pair, QRect(0, 0, 24, 12), 1.).pixelColor(11, 4).alpha(), 0)

    def test_drag_and_wheelchair_grips_keep_the_correct_side(self):
        pair = SimpleNamespace(front_index=0, action='drag', hand=1, leg=0)
        self.assertEqual(contact_layers(pair).passes, ((0, SHIN[0] | FOOT[0]), (1, PALM[1])))
        pair.action = 'push_wheelchair'
        pair.hands = [1]
        self.assertEqual(contact_layers(pair).passes, ((0, FOREARM[1] | PALM[1]),))

    def test_carry_both_boots_behind_carrier_and_hands_clear_of_face(self):
        carrier = Chip([(FOREARM[0], 0, 14, 'red'), (HEAD, 6, 7, 'blue')])
        rider = Chip([(SHIN[1], 3, 2, 'white'), (FOOT[1], 5, 1, 'white'),
                      (FOOT[0], 7, 1, 'white'), (PALM[1], 8, 2, 'green'),
                      (HEAD, 10, 2, 'white')], QPointF(12, 0))
        rider.basis = lambda: QTransform().rotate(90)
        pair = SimpleNamespace(pets=(carrier, rider), front_index=Carry.front_index,
                               contact_active=True, action="carry")
        q = render_patch(pair, QRect(0, 0, 24, 24), 1.)
        self.assertEqual(q.pixelColor(4, 8), QColor('green'))
        self.assertEqual(q.pixelColor(4, 10), QColor('white'))
        for x in (4, 8):
            for y in (3, 5, 7):
                self.assertEqual(q.pixelColor(x, y).alpha(), 0)
        for y in (8, 10):
            self.assertEqual(q.pixelColor(8, y).alpha(), 0)

    def test_long_bangs_leave_room_for_both_faces_during_a_one_arm_hug(self):
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 900, 600))
        a = PosedPet("缪尔赛思", 100, screen, 350.)
        b = PosedPet("塞雷娅", 100, screen, 550.)
        for pet in (a, b):
            pet.raise_ = Mock()
            self.addCleanup(pet.rig.close)
        pair = Hug(a, b)
        with patch('deskpet.animation.actions.hug.ContactOverlay'):
            while pair.elapsed < pair.approach_time+pair.contact_start+.25:
                pair.advance(1/30)
            left, right = (p.root+p.basis().map(p.rig.mouth()) for p in pair.pets)
            self.assertGreater(right.x()-left.x(), .15*min(pair.heights))
            pair.release()

    def test_clipboard_stays_out_of_grips_even_when_turning(self):
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1200, 700))
        for action in (HighFive, HandRun, Carry, Drag):
            with self.subTest(action=action.action):
                a = PosedPet("缪尔赛思", 100, screen, 470.)
                b = PosedPet("塞雷娅", 100, screen, 650.)
                self.addCleanup(a.rig.close)
                self.addCleanup(b.rig.close)
                a.control = SimpleNamespace(steers=lambda key: key in ("drag", "carry"))
                empty = min(a.rig.profile.hand_sides, key=lambda s: a.rig.shoulder(s).x())
                pair = action(a, b)
                self.assertTrue(pair.can_start)
                if action in (Carry, Drag):
                    for _ in range(150):
                        pair.advance(1/30)
                        if pair.elapsed is not None:
                            break
                    self.assertIsNotNone(pair.elapsed)
                    self.assertEqual(pair.hand, empty)
                elif action is HandRun:
                    self.assertEqual(pair.hands[0], empty)
                    pair.direction *= -1
                    self.assertEqual(pair._inside_hands()[0], empty)
                else:
                    self.assertEqual(pair.hands[0], empty)
                    while pair.elapsed < pair.approach_time+pair.contact_start:
                        pair.advance(1/30)
                    palm = world_anchor(a, "hand", empty)
                    self.assertLess((palm-world_anchor(b, "hand", pair.hands[1])).manhattanLength(), 2.)
                    self.assertGreater(palm.y(), (a.root+a.basis().map(a.rig.mouth())).y())

    @patch('deskpet.animation.actions.hug.ContactOverlay')
    def test_newsboy_hug_keeps_the_mouth_visible_in_both_directions(self, overlay):
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 900, 600))
        outfit = next(key for key, label in outfit_choices("阿米娅") if label == "报童")
        for direction in (-1, 1):
            a = PosedPet("凯尔希", 100, screen, 450.-direction*72.)
            b = PosedPet("阿米娅", 100, screen, 450.+direction*72.)
            self.addCleanup(a.rig.close)
            b.rig.close()
            b.rig = Rig("阿米娅", outfit=outfit)
            self.addCleanup(b.rig.close)
            b.rig.step(.27, 0, 0., 0.)
            a.raise_ = b.raise_ = Mock()
            pair = Hug(a, b)
            self.assertEqual(pair.front_index, 0)
            samples = 0
            while pair.advance(1/30):
                if not pair.contact_active:
                    continue
                bounds = QRect(275, 330, 350, 280)
                q = render_patch(pair, bounds, 1.)
                for pet in (a, b):
                    mouth = (pet.root + pet.basis().map(pet.rig.mouth())).toPoint()-bounds.topLeft()
                    self.assertTrue(q.rect().contains(mouth))
                    self.assertEqual(q.pixelColor(mouth).alpha(), 0)
                if pair.contact_start < pair.elapsed-pair.approach_time < pair.contact_end:
                    side = pair.hands[1][0]
                    elbow = b.root+b.basis().map(b.rig.elbow(side))
                    self.assertGreater(elbow.y(), world_anchor(b, 'shoulder', side).y())
                    self.assertGreater(world_anchor(b, 'hand', side).y(), world_anchor(a, 'chest').y())
                    samples += 1
            self.assertGreater(samples, 20)
            pair.release()
            self.assertFalse(pair.contact_active)
