"""Exercise local user settings, the original animation runner and walk-time handoff."""
import os
from pathlib import Path
import tempfile
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QSettings
from PySide6.QtWidgets import QApplication

from deskpet.desktop.social import LOCAL_SETTING, SETTING
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class OfflineEncounterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.prefs = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
        self.prefs.setValue("updates/automatic", False)
        self.enterContext(patch("pet.QSettings", return_value=self.prefs))
        self.remote = self.enterContext(patch("deskpet.desktop.social.request_decision",
                                               side_effect=AssertionError("unexpected network request")))
        self.p = Amiya("阿米娅", size=60)
        self.d = RoamingDesktop(self.p, identity_directory=root/"identity")
        self.addCleanup(self.d.close)
        self.q = self.d.new_local_pet("新约能天使")
        self.d.local_guests[self.q] = float("inf")
        self.area = self.p.display.availableGeometry()
        for pet in (self.p, self.q):
            pet.show()
            pet.timer.stop()
        self.place()
        self.s = self.d.social
        self.s.set_local_enabled(True)
        self.local = self.s.local
        self.local.rng.seed(123)
        self.enterContext(patch("pet.QCursor.pos", return_value=self.area.topLeft()))

    def place(self):
        for i, pet in enumerate((self.p, self.q)):
            pet.root.setX(self.area.center().x() + (i-.5)*120)
            pet.root.setY(self.area.bottom()-6+pet.ground_offset())
            pet.facing = 1-2*i

    def start(self, op):
        self.local.request_trial(op)
        self.s.tick()
        self.assertIsNone(self.local.trial)
        self.assertEqual(self.local.kind, op)

    def run_scene(self, until_motion=False):
        actions = set()
        for i in range(420):
            for pet in (self.p, self.q):
                pet.last_time = monotonic() - .04
                pet.tick()
                if self.d.gesture_action:
                    actions.add(self.d.gesture_action.action)
                if self.d.pair_contact:
                    actions.add(self.d.pair_contact.action)
            self.d.advance_policy()
            if self.local.motion:
                actions.add(self.local.motion.kind)
                if until_motion:
                    return actions
            if i % 15 == 0:
                self.s.tick()
            if not self.local.members:
                return actions
        self.fail("local action did not release its participants")

    def assert_free(self):
        for pet in (self.p, self.q):
            self.assertIsNone(pet.social_walk)
            self.assertFalse(self.d.policy_controls(pet))
        self.assertFalse(self.local.members)
        self.assertIsNone(self.d.policy_runner)
        self.assertIsNone(self.d.gesture_action)
        self.assertIsNone(self.d.pair_contact)

    def test_automatic_selection_card_fallback_and_pair_cooldown(self):
        self.assertTrue(self.prefs.value(LOCAL_SETTING, type=bool))
        self.assertFalse(self.s.enabled)
        with patch.object(self.local.mind, "choose", return_value=("greet", True)) as choose:
            self.s.tick()
            self.assertIs(self.d.gesture_action.actor, self.q)
            self.assertEqual(self.run_scene(), {"wave", "nod"})
            self.assert_free()
            self.local.last.clear()
            self.local.next_pair = 0.
            self.place()
            self.s.tick()
            choose.assert_called_once()
        self.remote.assert_not_called()

    def test_chase_catch_then_stroll_counts_two_shared_experiences(self):
        a, b = self.p.rig.name, self.q.rig.name
        self.start("chase")
        self.assertEqual(self.run_scene(), {"wave", "nod", "chase", "high_five"})
        self.assert_free()
        self.assertEqual(self.local.mind.affinity(a, b), .25)
        self.place()
        self.start("stroll")
        self.assertEqual(self.run_scene(), {"wave", "nod", "stroll"})
        self.assert_free()
        self.assertEqual(self.local.mind.buddy(a), b)
        self.assertIn("固定搭档", self.local.status)

    def test_stop_during_greeting_and_during_travel_never_awards_history(self):
        self.start("greet")
        self.s.set_local_enabled(False)
        self.assert_free()
        self.assertFalse(self.s.timer.isActive())
        self.s.set_local_enabled(True)
        self.start("chase")
        self.run_scene(until_motion=True)
        self.q.carry_files(True)
        self.assert_free()
        self.assertEqual(self.local.mind.affinity(self.p.rig.name, self.q.rig.name), 0.)
        self.local.request_trial("greet")
        self.s.tick()
        self.assert_free()
        self.assertTrue(self.q.rig.carrying)

    def test_visitor_departure_and_player_control_preempt_the_pair(self):
        self.start("stroll")
        self.run_scene(until_motion=True)
        self.p.interactionStarted.emit()
        self.assert_free()
        self.place()
        self.start("high_five")
        self.d.end_local_visit(self.q)
        self.assert_free()
        self.assertIsNotNone(self.q.exit_direction)

    def test_pickup_is_read_only_and_only_observed_once(self):
        self.p.mode = "held"
        self.p.grab_start = QPointF(120, 80)
        original = (QPointF(self.p.root), self.p.facing)
        self.s.tick()
        self.assertIs(self.d.gesture_action.actor, self.q)
        self.assertFalse(self.d.policy_controls(self.p))
        self.assertEqual(self.local.members, (self.q,))
        self.d.advance_gesture(self.q, 1.)
        self.d.advance_policy()
        self.local.next_watch = 0.
        self.s.tick()
        self.assert_free()
        self.assertEqual(self.p.mode, "held")
        self.assertEqual((self.p.root, self.p.facing), original)

    def test_idle_mouse_wakes_only_own_short_break(self):
        self.local.next_idle = 0.
        self.s.tick()
        pet, _ = self.local.rest
        self.assertEqual(pet.mode, "rest")
        with patch("deskpet.desktop.local_social.QCursor.pos", return_value=pet.root.toPoint()):
            self.s.tick()
        self.assertEqual(pet.mode, "rise")
        self.assertIsNone(self.local.rest)
        pet.finish_rise()
        pet.start_rest()
        self.s.set_local_enabled(False)
        self.assertEqual(pet.mode, "rest")

    def test_settings_trials_switch_modes_without_sending(self):
        dialog = self.p.show_settings()
        self.assertTrue(dialog.local_social.isChecked())
        self.assertTrue(dialog.try_social.isEnabled())
        actions = dialog.try_social.menu().actions()
        next(item for item in actions if item.text() == "击掌").trigger()
        self.s.tick()
        self.assertIsNotNone(self.d.pair_contact)
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": ""}):
            dialog.social.click()
            self.assert_free()
            self.assertFalse(dialog.local_social.isChecked())
            self.assertTrue(self.prefs.value(SETTING, type=bool))
            self.assertFalse(dialog.try_social.isEnabled())
            dialog.local_social.click()
        self.assertFalse(dialog.social.isChecked())
        self.assertFalse(self.prefs.value(SETTING, type=bool))
        self.assertTrue(self.prefs.value(LOCAL_SETTING, type=bool))
        self.remote.assert_not_called()

    def test_remote_user_and_busy_modes_do_not_trigger(self):
        with patch.object(self.d, "stool_race", True):
            self.s.tick()
            self.assert_free()
        with patch.object(self.d, "local_guests", {}), patch.object(self.d, "guests", {"remote": self.q}):
            self.s.tick()
            self.assert_free()
        self.p.facing, self.q.facing = -1, 1
        self.s.tick()
        self.assert_free()
