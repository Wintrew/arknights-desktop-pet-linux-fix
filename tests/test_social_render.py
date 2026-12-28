"""Check social draw ordering with the real frame queue and lightweight sprites."""
import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QObject, QPointF, QRect, Qt
from PySide6.QtGui import QImage, QPainter

from deskpet.animation.actions._gesture import GestureAction
from deskpet.animation.actions._pair import FaceToFaceAction
from deskpet.animation.rig import FOREARM, PALM
from deskpet.desktop.frame_rate import FrameClock, FrameTimer
from deskpet.desktop.quick_display import PetFrameDisplay
from pet import Amiya
from tests.test_contact_layers import Chip


class SocialRenderTest(unittest.TestCase):
    def setUp(self):
        self.clock = FrameClock(60)
        self.clock.pending_draws = []
        self.clock.pending_layers = {}
        self.events = []

    def actor(self, name):
        pet = QObject()
        pet.settings = SimpleNamespace(value=lambda key, default: default)
        pet.timer = FrameTimer(pet)
        pet.timer._clock = self.clock
        pet.rig = SimpleNamespace(draw=lambda: self.events.append("draw " + name))
        pet.redraw = lambda: self.events.append("present " + name)
        return pet

    def flush(self):
        draws = self.clock.pending_draws
        self.clock.pending_draws = None
        for _, draw, _ in draws:
            draw()
        for _, _, present in draws:
            present()
        for compose in self.clock.pending_layers:
            compose()

    def gesture(self, op, *, last=False, timer=True):
        p = self.actor(op)
        if not timer:
            del p.timer
        gesture = SimpleNamespace(action=op, actor=p, rig=p.rig, elapsed=0., duration=1.,
                                  _step_base=lambda dt: None, pose=lambda: None)
        return GestureAction.advance(gesture, 1. if last else .1)

    def pair(self, op="high_five", *, last=False, serial=None, timer=True):
        pets = self.actor("back"), self.actor("front")
        if serial is not None:
            pets[serial].timer._serial_until = math.inf
        if not timer:
            del pets[1].timer
        pair = SimpleNamespace(action=op, pets=pets, elapsed=0., approach_time=.2, end_time=.8,
                               approach=lambda dt: None, gesture=lambda dt, elapsed: None)
        return FaceToFaceAction.advance(pair, 1. if last else .4)

    def test_wave_and_nod_join_same_frame(self):
        self.assertTrue(self.gesture("wave"))
        self.assertTrue(self.gesture("nod"))
        self.assertEqual(self.events, [])
        self.assertEqual(len(self.clock.pending_draws), 2)
        self.flush()
        self.assertEqual(self.events, ["draw wave", "draw nod", "present wave", "present nod"])

    def test_other_gestures_release_and_no_timer_stay_immediate(self):
        self.assertTrue(self.gesture("use_item"))
        self.assertFalse(self.gesture("wave", last=True))
        self.assertTrue(self.gesture("nod", timer=False))
        self.assertEqual(len(self.clock.pending_draws), 0)
        self.assertEqual(self.events, ["draw use_item", "present use_item", "draw wave",
                                      "present wave", "draw nod", "present nod"])

    def test_high_five_waits_for_both_sprites_even_during_serial_recovery(self):
        for serial in (None, 0, 1):
            with self.subTest(serial=serial):
                self.clock.pending_draws = []
                self.clock.pending_layers = {}
                self.events.clear()
                self.assertTrue(self.pair(serial=serial))
                self.assertEqual(len(self.clock.pending_draws), 2 if serial is None else 1)
                self.flush()
                self.assertCountEqual(self.events[:2], ["draw back", "draw front"])
                self.assertEqual(self.events[2:], ["present back", "present front"])

    def test_high_five_mesh_overlay_matches_input_at_fractional_scale_and_clears(self):
        front = Chip([(FOREARM[0], 4, 10, 'green'), (PALM[0], 10, 5, 'red')])
        back = Chip([(FOREARM[1], 3, 6, 'blue'), (PALM[1], 8, 4, 'yellow')])
        front.mode = "pair"
        front.root = back.root = QPointF(-310, 400)
        front.mesh_frame = object()
        front.devicePixelRatioF = lambda: 1.5
        front.desktop = SimpleNamespace(pair_contact=SimpleNamespace(
            action="high_five", front_index=0, hands=(0, 1), pets=(front, back), contact_active=True))
        image = QImage(80, 60, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        origin = QPointF(30, 20)
        painter = QPainter(image)
        try:
            Amiya.paint_pair_contact(front, painter, origin)
        finally:
            painter.end()
        pos, tile = front._hand_overlay
        self.assertEqual(pos, origin)
        self.assertEqual(tile.devicePixelRatioF(), 1.5)
        self.assertEqual(image.pixelColor(39, 25), tile.pixelColor(14, 7))
        self.assertGreater(tile.pixelColor(14, 7).alpha(), 0)
        display = SimpleNamespace(_contact=front._hand_overlay, item=Mock())
        PetFrameDisplay._present_image(display, image.rect(), (), True)
        display.item.submit.assert_called_once_with(tile)
        display.item.setPosition.assert_called_once_with(origin)
        display.item.setSize.assert_called_once_with(QRect(0, 0, 24, 12).size())
        display._contact = None
        PetFrameDisplay._present_image(display, image.rect(), (), True)
        display.item.setVisible.assert_called_with(False)

    def test_hug_release_and_no_timer_use_synchronous_pair_path(self):
        self.assertTrue(self.pair("hug"))
        self.assertFalse(self.pair(last=True))
        self.assertTrue(self.pair(timer=False))
        self.assertEqual(len(self.clock.pending_draws), 0)
        self.assertEqual(self.events, ["draw back", "draw front", "present back", "present front"] * 3)
