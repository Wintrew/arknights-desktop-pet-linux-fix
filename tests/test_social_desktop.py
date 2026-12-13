"""Exercise a model decision through real Qt actors without using a network or user preferences."""
from concurrent.futures import Future
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from deskpet.desktop.social import SETTING
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.social.qwen import QwenError
from pet import Amiya


class SocialDesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.prefs = QSettings(str(folder / "prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.prefs))
        self.home = Amiya("阿米娅", size=60)
        self.desk = RoamingDesktop(self.home, identity_directory=folder / "identity")
        self.addCleanup(self.desk.close)
        self.social = self.desk.social
        self.guest = Amiya("塞雷娅", size=60, owner="private-device-name")
        self.guest.desktop = self.desk
        self.guest.local_guest = True
        self.desk.local_guests[self.guest] = float("inf")
        for i, pet in enumerate((self.home, self.guest)):
            pet.show()
            pet.timer.stop()
            area = pet.display.availableGeometry()
            pet.root.setX(area.center().x() + (i - .5)*pet.rig.standing_height)
            pet.root.setY(area.bottom()-6+pet.ground_offset())
            pet.facing = 1 if i == 0 else -1
        self.future = Future()
        self.request = self.enterContext(patch("deskpet.desktop.social.request_decision", return_value=self.future))
        roles = (self.home.rig.name, self.guest.rig.name, "蕾缪安")
        self.enterContext(patch("deskpet.desktop.social.load_roster_cards",
                                return_value={name: {"traits": "干员"} for name in roles}))
        self.enterContext(patch.dict(os.environ, {"DASHSCOPE_API_KEY": "test-dummy"}))

    def test_opt_in_and_real_pair_executor(self):
        self.social.tick()
        self.request.assert_not_called()
        self.home.show_settings().social.click()
        self.assertTrue(self.prefs.value(SETTING, type=bool))
        self.social.tick()
        self.social.tick()
        self.request.assert_called_once()
        payload, = self.request.call_args.args
        self.assertNotIn(self.guest.owner, str(payload))
        self.assertIn("B.high_five", payload["候选"])
        self.future.set_result({"choice": "B.high_five"})
        self.social.tick()
        pair = self.desk.pair_contact
        self.assertIs(pair.actor, self.guest)
        self.assertIs(pair.passenger, self.home)
        for _ in range(500):
            if self.desk.pair_contact is None:
                break
            self.desk.advance_pair_contact(self.guest, .04)
        self.desk.advance_policy()
        self.assertEqual(self.desk.policy_status, "completed")
        self.assertEqual((self.home.mode, self.guest.mode), ("walk", "walk"))
        self.social.next_request = 0.
        self.social.tick()
        self.request.assert_called_once()

    def test_user_interrupt_invalidates_even_after_walk_resumes(self):
        self.social.set_enabled(True)
        self.social.tick()
        self.desk.interrupt_actions(self.guest)
        self.future.set_result({"choice": "A.wave"})
        self.social.tick()
        self.assertIsNone(self.desk.policy_runner)

    def test_seated_home_can_be_pushed_by_a_passing_guest(self):
        self.home.set_wheelchair(True)
        self.social.set_enabled(True)
        self.social.tick()
        payload, = self.request.call_args.args
        choices = payload["候选"]
        self.assertIn("B.push_wheelchair", choices)
        self.assertNotIn("A.push_wheelchair", choices)
        for who in ("A", "B"):
            for action in ("drag", "hand_run", "carry", "broom_ride"):
                self.assertNotIn(f"{who}.{action}", choices)
        self.future.set_result({"choice": "B.push_wheelchair"})
        self.social.tick()
        pair = self.desk.pair_contact
        self.assertEqual((pair.action, pair.actor, pair.passenger),
                         ("push_wheelchair", self.guest, self.home))
        for _ in range(500):
            if self.desk.pair_contact is None:
                break
            self.desk.advance_pair_contact(self.guest, .04)
        self.desk.advance_policy()
        self.assertEqual(self.desk.policy_status, "completed")
        self.assertTrue(self.home.rig.wheelchair)
        self.assertGreater(self.home.rig.chair_travel, 0.)

    def test_stale_push_is_discarded_if_guest_stands_up(self):
        self.guest.set_wheelchair(True)
        self.social.set_enabled(True)
        self.social.tick()
        self.assertIn("A.push_wheelchair", self.request.call_args.args[0]["候选"])
        # Change the rig without sending an interaction signal to exercise
        # the second scene preparation that runs when a reply arrives.
        self.guest.rig.set_wheelchair(False)
        self.future.set_result({"choice": "A.push_wheelchair"})
        self.social.tick()
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNone(self.desk.policy_runner)

    def test_lemuen_uses_her_own_chair_in_the_encounter_view(self):
        self.guest.switch_role("蕾缪安")
        self.assertFalse(self.guest.rig.wheelchair)
        self.assertTrue(self.social.view(self.guest).wheelchair)
        self.social.set_enabled(True)
        self.social.tick()
        choices = self.request.call_args.args[0]["候选"]
        self.assertIn("A.push_wheelchair", choices)
        self.assertNotIn("B.push_wheelchair", choices)
        self.assertNotIn("A.drag", choices)
        self.assertNotIn("B.hand_run", choices)

    def test_greeting_runs_a_reply_from_the_other_actor(self):
        self.social.set_enabled(True)
        self.social.tick()
        self.future.set_result({"choice": "B.greet"})
        self.social.tick()
        for actor, expected in ((self.guest, "wave"), (self.home, "nod")):
            gesture = self.desk.gesture_action
            self.assertIs(gesture.actor, actor)
            self.assertEqual(gesture.action, expected)
            self.desk.advance_gesture(actor, gesture.duration)
            self.desk.advance_policy()
        self.assertEqual(self.desk.policy_status, "completed")

    def test_pets_that_have_walked_past_each_other_drop_a_late_greeting(self):
        self.social.set_enabled(True)
        self.social.tick()
        self.guest.root.setX(self.home.root.x()-10)
        self.future.set_result({"choice": "B.greet"})
        self.social.tick()
        self.assertIsNone(self.desk.policy_runner)

    def test_disable_during_request_then_enable_consumes_old_reply(self):
        self.social.set_enabled(True)
        self.social.tick()
        self.social.set_enabled(False)
        self.future.set_result({"choice": "A.wave"})
        self.social.set_enabled(True)
        self.social.tick()
        self.assertIsNone(self.desk.policy_runner)
        self.request.assert_called_once()

    def test_file_and_separation_take_priority(self):
        self.social.set_enabled(True)
        self.guest.carry_files(True)
        self.social.tick()
        self.request.assert_not_called()
        self.guest.carry_files(False)
        self.social.tick()
        self.assertIsNotNone(self.social.pending)
        self.guest.root.setX(self.home.root.x() + 3 * max(self.home.rig.standing_height,
                                                          self.guest.rig.standing_height))
        self.future.set_result({"choice": "B.high_five"})
        self.social.tick()
        self.assertIsNone(self.desk.pair_contact)

    def test_departing_visitor_keeps_walking(self):
        self.social.set_enabled(True)
        self.guest.exit_direction = 1
        self.social.tick()
        self.request.assert_not_called()

    def test_auth_failure_pauses_and_missing_key_never_sends(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": ""}):
            self.social.set_enabled(True)
            self.social.tick()
            self.request.assert_not_called()
            self.assertIn("DASHSCOPE_API_KEY", self.social.status)
        self.social.set_enabled(True)
        self.social.tick()
        self.future.set_exception(QwenError("密钥无效", 401))
        self.social.tick()
        self.assertFalse(self.social.timer.isActive())
        self.assertIn("密钥", self.social.status)
