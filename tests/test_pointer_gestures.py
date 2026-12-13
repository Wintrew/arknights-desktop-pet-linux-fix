"""Check the pointer gestures through the actual desktop widget and Spine rig."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from deskpet.animation.actions.tickle import Tickle
from deskpet.animation.contacts import world_anchor
from deskpet.animation.policy import TICKLE_DURATION
from deskpet.animation.policy_source import load_policy_source
from deskpet.animation.rig import CHEST, HAND, LEG
from deskpet.desktop.pinned_pose import PinnedPose
from deskpet.desktop.pointer_motion import TickleMotion
from deskpet.desktop.screen_edges import LEFT, UP, edge_distance
from pet import Amiya


class PointerGesturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pet(self, role="阿米娅"):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(folder) / "prefs.ini"), QSettings.IniFormat)
        with patch("pet.QSettings", return_value=settings):
            pet = Amiya(role, size=100)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet._window_seating_enabled = False
        return pet

    def test_held_countdown_restarts_on_motion_and_pins_only_after_four_seconds(self):
        pet = self.pet()
        area = pet.display.availableGeometry()
        cursor = QPointF(area.center())
        pet.rig.walk(False)
        pet.mode, pet.grip, pet.side = "held", HAND, 0
        pet.grab_start = cursor + QPointF(0, 90)
        pet.last_cursor = cursor

        def frame(now, offset=0):
            position = cursor + QPointF(offset, 0)
            pet.last_time = now-.02
            with patch("pet.QCursor", SimpleNamespace(pos=lambda: position.toPoint())), \
                    patch("pet.time", SimpleNamespace(monotonic=lambda: now)):
                pet.tick()

        frame(10.)
        frame(11.99, 2)
        self.assertIsNone(pet.pin_hold.progress)
        frame(12.5)
        self.assertAlmostEqual(pet.pin_hold.progress, .25)
        tip = pet.pin_countdown_rect(pet.rect())
        self.assertFalse(tip.isEmpty())
        self.assertFalse(pet.body_region.contains(tip.center()))
        frame(13.8, 10)
        self.assertIsNone(pet.pin_hold.progress)
        frame(15.8, 10)
        self.assertAlmostEqual(pet.pin_hold.progress, 0.)
        frame(17.9, 10)
        self.assertEqual(pet.mode, "pinned")
        self.assertIsNone(pet.grab_start)
        anchor = QPointF(pet.pin.anchor)
        frame(18., 30)
        self.assertEqual(pet.pin.anchor, anchor)
        self.assertLess((world_anchor(pet, "hand", 0)-anchor).manhattanLength(), .001)
        pet.unpin()
        self.assertEqual(pet.mode, "fall")
        self.assertIsNone(pet.pin)

    def test_drag_from_orbit_releases_toward_selected_gravity(self):
        pet = self.pet()
        pet.set_orbit_enabled(True)
        pet.set_gravity_direction(LEFT)
        area = pet.display.availableGeometry()
        pet.mode, pet.surface = "walk", UP
        pet.root = QPointF(area.center())
        pet.align_to_surface(area, pet.ground_offset())
        pet.redraw()
        chest = pet.origin + pet.basis().map(pet.rig.grip_point(CHEST, 0))
        press = QMouseEvent(QMouseEvent.MouseButtonPress, chest, chest+QPointF(pet.pos()),
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        pet.mousePressEvent(press)
        self.assertEqual(pet.mode, "held")
        target = QPointF(area.center()) + QPointF(80, 0)
        release = QMouseEvent(QMouseEvent.MouseButtonRelease, target-QPointF(pet.pos()), target,
                              Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        pet.mouseReleaseEvent(release)
        self.assertEqual((pet.mode, pet.surface), ("fall", LEFT))
        for _ in range(60):
            pet.last_time -= .04
            pet.tick()
            if pet.mode == "land":
                break
        self.assertEqual(pet.mode, "land")
        self.assertAlmostEqual(edge_distance(area, pet.root, LEFT)+pet.ground_offset(), 6.)

    def test_pinned_free_hand_aims_without_moving_the_contact(self):
        pet = self.pet()
        pet.rig.walk(False)
        pet.mode, pet.grip, pet.side = "pinned", HAND, 0
        pet.pin = PinnedPose(QPointF(pet.display.availableGeometry().center()))
        far = pet.pin.anchor+QPointF(700, 0)
        pet.pin.advance(pet, far, .02, 0.)
        cursor = world_anchor(pet, "shoulder", 1) + QPointF(48, 10)
        before = (world_anchor(pet, "hand", 1)-cursor).manhattanLength()
        for i in range(30):
            pet.pin.advance(pet, cursor, .02, i*.02)
        self.assertEqual(pet.pin.side, 1)
        self.assertLess((world_anchor(pet, "hand", 1)-cursor).manhattanLength(), before)
        self.assertLess((world_anchor(pet, "hand", 0)-pet.pin.anchor).manhattanLength(), .001)
        pet.rig.carrying, pet.rig.carry_side = True, 1
        pet.pin.advance(pet, cursor, .02, .7)
        self.assertIsNone(pet.pin.side)

    def test_switching_to_a_single_arm_keeps_that_arm_at_the_fixed_contact(self):
        pet = self.pet()
        pet.mode, pet.grip, pet.side = "pinned", HAND, 1
        pet.pin = PinnedPose(QPointF(pet.display.availableGeometry().center()))
        pet.switch_role("塔露拉（友方）")
        cursor = world_anchor(pet, "chest") + QPointF(30, 10)
        for step in range(20):
            pet.pin.advance(pet, cursor, .02, step*.02)
        self.assertEqual(pet.side, 0)
        self.assertIsNone(pet.pin.side)
        self.assertLess((world_anchor(pet, "hand", 0)-pet.pin.anchor).manhattanLength(), .001)

    def test_disconnect_of_a_pinned_screen_releases_the_old_contact(self):
        pet = self.pet()
        removed = object()
        replacement = pet.display
        pet.display = removed
        pet.mode, pet.grip = "pinned", CHEST
        pet.pin = PinnedPose(QPointF(-150, 300))
        with patch.object(QApplication, "screens", return_value=[removed, replacement]):
            pet.display_removed(removed)
        self.assertIs(pet.display, replacement)
        self.assertIsNone(pet.pin)
        self.assertEqual(pet.mode, "fall")
        self.assertTrue(replacement.availableGeometry().contains(pet.root.toPoint()))

    def test_reversals_on_torso_trigger_a_local_tickle(self):
        pet = self.pet()
        pet.mode = "hover"
        pet.rig.walk(False)
        pet.rig.step(.3, 0, 0., 0.)
        pet.redraw()
        chest = pet.rig.grip_point(CHEST, 0)
        hip = pet.rig.hip()
        center = pet.origin+pet.basis().map((chest+hip)*.5)
        left, right = center-QPointF(10, 0), center+QPointF(10, 0)
        self.assertTrue(all(pet.body_region.contains(point.toPoint()) for point in (left, right)))
        for i, point in enumerate((left, right, left, right, left)):
            event = QMouseEvent(QMouseEvent.MouseMove, point, point+QPointF(pet.pos()),
                                Qt.NoButton, Qt.NoButton, Qt.NoModifier)
            with patch("pet.time", SimpleNamespace(monotonic=lambda: 10.+.08*i)):
                pet.mouseMoveEvent(event)
        self.assertAlmostEqual(pet.tickle_started, 10.32)
        self.assertEqual(pet.mode, "hover")
        soles = tuple(pet.rig.sole_point(side) for side in (0, 1))
        palms = tuple(pet.rig.palm(side) for side in (0, 1))
        hip = pet.rig.hip()
        pet.apply_tickle(pet.tickle_phase(10.47))
        self.assertGreater(pet.rig.hip().y(), hip.y()+4.)
        self.assertLess(pet.rig.sole_point(0).y(), soles[0].y()-5.)
        self.assertLess((pet.rig.sole_point(1)-soles[1]).manhattanLength(), .5)
        for side in (0, 1):
            self.assertGreater((pet.rig.palm(side)-palms[side]).manhattanLength(), 6.)
        pet.rig.step(0., 0, 0., 0., redraw=False)
        pet.apply_tickle(pet.tickle_phase(10.82))
        self.assertLess(pet.rig.sole_point(1).y(), soles[1].y()-5.)
        self.assertLess((pet.rig.sole_point(0)-soles[0]).manhattanLength(), .5)

    def test_pinned_tickle_moves_only_free_limbs_with_one_solve_per_hand(self):
        pet = self.pet()
        pet.rig.walk(False)
        pet.mode = "pinned"
        anchor = QPointF(pet.display.availableGeometry().center())
        for grip, side, name in ((CHEST, 0, "chest"), (HAND, 0, "hand"), (HAND, 1, "hand"),
                                 (LEG, 0, "leg"), (LEG, 1, "leg")):
            with self.subTest(grip=grip, side=side):
                pet.grip, pet.side = grip, side
                pet.angle = 3. if grip == LEG else 0.
                pet.pin = PinnedPose(anchor)
                pet.tickle_started = None
                cursor = anchor+QPointF(16, 36)
                for i in range(12):
                    pet.pin.advance(pet, cursor, .02, i*.02)
                pet.tickle_started = 1.
                with (patch.object(pet.rig, "aim_hand", wraps=pet.rig.aim_hand) as aim,
                      patch.object(pet.rig, "rotate_leg", wraps=pet.rig.rotate_leg) as tuck):
                    pet.pin.advance(pet, cursor, .02, 1.+.38*TICKLE_DURATION)
                self.assertCountEqual([call.args[0] for call in aim.call_args_list],
                                      [i for i in (0, 1) if (grip, side) != (HAND, i)])
                self.assertCountEqual([call.args[0] for call in tuck.call_args_list],
                                      [i for i in (0, 1) if (grip, side) != (LEG, i)])
                self.assertLess((world_anchor(pet, name, side)-anchor).manhattanLength(), .001)

    def test_tickle_expression_changes_from_startle_to_smile_and_respects_override(self):
        pet = self.pet()
        with (patch.object(pet.rig, "set_action_face", wraps=pet.rig.set_action_face) as face,
              patch.object(pet.rig, "set_blink", wraps=pet.rig.set_blink) as blink):
            for phase in (.13, .38):
                pet.rig.step(0., 0, 0., 0., redraw=False)
                pet.apply_tickle(phase)
            self.assertEqual([call.args[0] for call in face.call_args_list], [2, 1])
            self.assertAlmostEqual(blink.call_args.args[0], .19/.44)
            face.reset_mock()
            blink.reset_mock()
            pet.face_override = 3
            pet.rig.step(0., 0, 0., 0., face=3, redraw=False)
            pet.apply_tickle(.38)
            face.assert_not_called()
            blink.assert_not_called()

    def test_slow_motion_and_one_sweep_do_not_tickle(self):
        gesture = TickleMotion()
        for i in range(6):
            self.assertFalse(gesture.update(QPointF(i*9, 0), i*.06))
        gesture.reset()
        for i in range(6):
            self.assertFalse(gesture.update(QPointF(i % 2*20, 0), i*.30))

    def test_script_exposes_the_same_tickle_reaction(self):
        node = load_policy_source("tickle(intensity=0.6)")
        self.assertEqual(node, {"op": "tickle", "actor": "self", "duration_s": .85, "intensity": .6})
        pet = self.pet()
        action = Tickle(pet, duration=.85, intensity=.6)
        pet.mode = "gesture"
        self.assertTrue(action.advance(.19))
        self.assertFalse(action.advance(.66))
        action.release()
        self.assertEqual(pet.mode, "walk")
