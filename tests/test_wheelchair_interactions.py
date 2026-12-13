"""Right-click and policy entry points with two real offline desktop pets."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication, QMenu

from deskpet.animation.actions.push_wheelchair import PushWheelchair
from deskpet.animation.music import Rhythm
from deskpet.animation.outfits import outfit_choices
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


PICNIC = "build_char_1016_agoat2_epoque#34"


class WheelchairInteractionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def neighbours(self, home_role, guest_role, *, outfit=""):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = QSettings(str(folder/"preferences.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        home = Amiya(home_role, size=60, outfit=outfit)
        self.desk = RoamingDesktop(home, identity_directory=folder/"identity")
        self.addCleanup(self.desk.close)
        home.show()
        home.timer.stop()
        self.desk.set_local_visits(True)
        with patch("deskpet.network.roaming_ui.random.choice",
                   side_effect=lambda seq: guest_role if isinstance(seq[0], str) else 1):
            self.desk.local_visit_tick()
        guest, = self.desk.local_guests
        guest.timer.stop()
        area = home.display.availableGeometry()
        guest.root.setX(area.left()+guest.edge_span())
        guest.advance_crossing(.04)
        for pet, dx in ((home, -45.), (guest, 45.)):
            pet.root.setX(area.center().x()+dx)
            pet.redraw()
        self.assertIs(self.desk.nearby_contact_partner(home), guest)
        return home, guest

    def menu(self, pet, select=None):
        enabled = {}

        class Menu(QMenu):
            def exec(self, pos):
                for action in self.actions():
                    if action.isEnabled() and not action.isSeparator():
                        enabled[action.text()] = action.isChecked()
                        if action.text() == select:
                            action.trigger()
                            return action

        with patch("pet.QMenu", Menu):
            pet.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
        if select is not None:
            self.assertIn(select, enabled)
        return enabled

    def check_restrictions(self, rider, neighbour):
        for actor, other in ((rider, neighbour), (neighbour, rider)):
            enabled = self.menu(actor)
            for label in (f"拖拉{other.rig.name}", f"把{other.rig.name}扛上肩",
                          f"拉着{other.rig.name}的手跑", "一起坐安洁莉娜的魔法扫帚"):
                self.assertNotIn(label, enabled)
            for command in ("drag", "carry", "hand_run", "broom_ride"):
                self.assertFalse(self.desk.start_pair_contact(actor, command, other), command)
                self.assertFalse(self.desk.run_policy(f"{command}()", actor, other), command)
                self.assertIsNone(self.desk.pair_contact)
            self.assertFalse(self.desk.start_broom_flight(actor, other))
        self.assertNotIn("后空翻", self.menu(rider))
        rider.start_flip()
        self.assertEqual(rider.mode, "walk")

    def check_push(self, pusher, passenger, running):
        pair = self.desk.pair_contact
        self.assertIsInstance(pair, PushWheelchair)
        self.assertEqual(pair.pets, (pusher, passenger))
        self.assertEqual(pair.running, running)
        self.assertEqual((pusher.mode, passenger.mode), ("pair", "pair"))
        self.desk.advance_pair_contact(passenger, .04)
        self.assertEqual(pair.elapsed, 0.)
        for _ in range(300):
            self.desk.advance_pair_contact(pusher, .04)
            if pair.elapsed > pair.approach_time+pair.grasp_time+pair.ramp:
                break
        self.assertTrue(pair.grips)
        self.assertEqual(pusher.facing, passenger.facing)
        self.assertGreater(pair.direction*(passenger.root.x()-pair.stage), 0.)
        self.assertAlmostEqual(passenger.root.y()-passenger.rig.support()[2], pair.floor, delta=1.)
        if passenger.rig.wheelchair:
            self.assertGreater(passenger.rig.chair_travel, 0.)
            wheel = passenger.rig.wheelchair_layout.ground
            self.assertAlmostEqual(passenger.root.y()+wheel.y(), pair.floor, delta=1.)
        return pair

    def finish(self, pair):
        for _ in range(300):
            if self.desk.pair_contact is None:
                break
            self.desk.advance_pair_contact(pair.actor, .04)
        self.assertIsNone(self.desk.pair_contact)
        self.desk.advance_policy()
        self.assertEqual(tuple(pet.mode for pet in pair.pets), ("walk", "walk"))

    def test_lemuen_outfits_reject_unsafe_pair_commands_from_either_side(self):
        actor, rider = self.neighbours("予愿安洁莉娜", "蕾缪安")
        for outfit, _ in outfit_choices("蕾缪安"):
            with self.subTest(outfit=outfit):
                rider.switch_role("蕾缪安", outfit)
                self.check_restrictions(rider, actor)
                self.assertNotIn("离开轮椅", self.menu(rider))
                self.assertNotIn("坐上轮椅", self.menu(rider))
                self.assertFalse(self.desk.start_pair_contact(rider, "push_wheelchair", actor))
        self.menu(actor, "推着蕾缪安走")
        self.finish(self.check_push(actor, rider, False))

    def test_passenger_can_ask_exusiai_to_run_and_still_be_seated_at_the_end(self):
        rider, actor = self.neighbours("阿米娅", "新约能天使")
        self.menu(rider, "坐上轮椅")
        self.assertTrue(rider.rig.wheelchair)
        self.assertIsNotNone(rider.rig.wheelchair_layout)
        self.assertIn("推着阿米娅跑", self.menu(actor))
        self.menu(rider, "让新约能天使推我跑")
        self.finish(self.check_push(actor, rider, True))
        self.assertTrue(rider.rig.wheelchair)
        self.menu(rider, "离开轮椅")
        self.assertFalse(rider.rig.wheelchair)
        self.assertIn("后空翻", self.menu(rider))

    def test_manual_chair_blocks_the_broom_and_leaving_restores_normal_actions(self):
        rider, other = self.neighbours("予愿安洁莉娜", "万顷")
        rider.set_wheelchair(True)
        self.check_restrictions(rider, other)
        self.assertNotIn("骑魔法扫帚", self.menu(rider))
        self.assertFalse(self.desk.start_broom_flight(rider))
        rider.set_wheelchair(False)
        enabled = self.menu(rider)
        self.assertIn("骑魔法扫帚", enabled)
        self.assertIn("拉着万顷的手跑", enabled)
        self.assertNotIn("让万顷推我走", enabled)
        self.assertTrue(self.desk.run_policy("hand_run()", other, rider))
        self.desk.end_pair_contact()

    def test_two_seated_neighbours_cannot_push_each_other(self):
        home, guest = self.neighbours("蕾缪安", "新约能天使")
        self.menu(guest, "坐上轮椅")
        for actor, target in ((home, guest), (guest, home)):
            prefixes = (f"推着{target.rig.name}", f"让{target.rig.name}推我")
            self.assertFalse(any(label.startswith(prefixes) for label in self.menu(actor)))
            self.assertFalse(self.desk.run_policy("push_wheelchair()", actor, target))
            self.assertIsNone(self.desk.pair_contact)
        self.menu(guest, "离开轮椅")
        self.menu(guest, "推着蕾缪安跑")
        self.check_push(guest, home, True)
        self.desk.interrupt_actions(home)
        self.assertIsNone(self.desk.pair_contact)
        self.assertEqual((home.mode, guest.mode), ("walk", "walk"))

    def test_change_outfit_and_follow_music_without_standing_or_jumping(self):
        rider, guest = self.neighbours("纯烬艾雅法拉", "蕾缪安")
        self.assertTrue(rider.set_wheelchair(True))
        rider.switch_role(rider.rig.name, PICNIC)
        self.assertTrue(rider.rig.wheelchair)
        self.assertFalse(rider.rig.mount_visible)
        for pet in (rider, guest):
            pet.set_character_size(80, remember=False)
            floor = pet.display.availableGeometry().bottom()-6
            pet.dance_choice = "并步横移"
            start = pet.root.x()
            palms = []
            for i in range(40):
                now = pet.last_time+i*.04
                beat = Rhythm(now, pet.last_time, .5, True, .8, "激昂", "高潮")
                self.assertTrue(pet.dance_tick(.04, now, floor, state=beat))
                self.assertAlmostEqual(pet.root.x(), start)
                self.assertAlmostEqual(pet.root.y()-pet.ground_offset(), floor)
                self.assertIsNone(pet.rig.turn_phase)
                palms.append(pet.rig.palm(0).y())
            self.assertGreater(max(palms)-min(palms), 2.)
            for i in range(13):
                pet.dance_tick(.04, now+2., floor, state=beat)
            self.assertEqual(pet.mode, "walk")
        self.assertTrue(rider.set_wheelchair(False))
        self.assertTrue(rider.rig.mount_visible)

    def test_picnic_sheep_hides_during_push_and_respects_the_menu_preference(self):
        actor, rider = self.neighbours("纯烬艾雅法拉", "蕾缪安", outfit=PICNIC)
        self.assertTrue(self.menu(actor)["显示小羊"])
        self.assertTrue(actor.rig.mount_visible)
        self.assertTrue(self.desk.run_policy("push_wheelchair()", actor, rider))
        pair = self.check_push(actor, rider, False)
        self.assertFalse(actor.rig.mount_visible)
        self.assertTrue(actor.rig.mount_enabled)
        self.assertTrue(actor.rig.mount_suspended)
        self.finish(pair)
        self.assertFalse(actor.rig.mount_suspended)
        actor.rig.step(.3, 0, 0., 0.)
        self.assertTrue(actor.rig.mount_visible)
        self.menu(actor, "显示小羊")
        self.assertFalse(actor.rig.mount_enabled)
        self.assertFalse(self.menu(actor)["显示小羊"])
        self.assertTrue(self.desk.start_pair_contact(actor, "push_wheelchair", rider))
        self.desk.advance_pair_contact(actor, .04)
        self.desk.end_pair_contact()
        self.assertFalse(actor.rig.mount_suspended)
        actor.rig.step(.3, 0, 0., 0.)
        self.assertFalse(actor.rig.mount_visible)
        self.menu(actor, "显示小羊")
        self.assertTrue(actor.rig.mount_enabled)
        self.assertTrue(actor.rig.mount_visible)
