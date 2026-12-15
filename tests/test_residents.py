"""Exercise persistent residents alongside random visitors on a real Qt desktop."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication

from deskpet.desktop.screen_edges import LEFT
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


TEAM = ("阿米娅", "万顷", "塞雷娅")


class ResidentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prefs = str(self.folder / "prefs.ini")
        self.enterContext(patch("pet.QSettings", side_effect=lambda *_: QSettings(prefs, QSettings.IniFormat)))
        self.start_desktop()
        self.addCleanup(self.close_desktop)

    def start_desktop(self):
        self.home = Amiya(size=60)
        self.desk = RoamingDesktop(self.home, identity_directory=self.folder / "identity")
        self.home.show()
        self.home.timer.stop()

    def close_desktop(self):
        if self.desk is not None:
            pets = (self.home, *self.desk.visitor_pets)
            self.desk.close()
            self.desk = None
            for pet in pets:
                QCoreApplication.sendPostedEvents(pet, QEvent.DeferredDelete)

    def visit(self, *available):
        """Only offer the given roles to the random visitor pool."""
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=available):
            self.desk.next_local_visit = 0.
            self.desk.local_visit_tick()

    def assert_team(self, roles):
        self.assertEqual(self.desk.resident_roles, roles)
        self.assertEqual(self.home.rig.name, roles[0])
        self.assertEqual(tuple(pet.rig.name for pet in self.desk.residents), roles[1:])
        for pet in self.desk.residents:
            self.assertIs(pet.desktop, self.desk)
            self.assertTrue(pet.local_guest)
            self.assertTrue(pet.isVisible())
            self.assertIsNone(pet.exit_direction)
            self.assertIn(pet, self.desk.visitor_pets)
            self.assertNotIn(pet, self.desk.local_guests)

    def test_residents_are_restored_without_enabling_random_visits(self):
        self.assert_team(TEAM[:1])
        self.desk.set_resident_roles(TEAM)
        self.assert_team(TEAM)
        self.desk.settings.sync()
        self.close_desktop()
        self.start_desktop()
        self.assertFalse(self.desk.local_visit_timer.isActive())
        self.assertFalse(self.desk.local_guests)
        self.assert_team(TEAM)

    def test_missing_pack_on_restart_does_not_erase_the_roster_or_hide_other_residents(self):
        self.desk.set_resident_roles(TEAM)
        self.desk.settings.sync()
        self.close_desktop()
        with patch("deskpet.desktop.residents.role_available", side_effect=lambda name: name != TEAM[1]):
            self.start_desktop()
            self.assert_team((TEAM[0], TEAM[2]))
            self.close_desktop()
        self.start_desktop()
        self.assert_team(TEAM)

    def test_invalid_edits_keep_existing_pets_and_saved_roster(self):
        self.desk.set_resident_roles(TEAM[:2])
        original = tuple(self.desk.residents)
        for invalid in ((), (TEAM[0], TEAM[0]), (*TEAM[:2], TEAM[1]), (*TEAM, "伊芙利特"),
                        (TEAM[1], TEAM[0]), (TEAM[0], "未知干员")):
            with self.subTest(roles=invalid), self.assertRaises(ValueError):
                self.desk.set_resident_roles(invalid)
        # A known role may have lost its optional resource pack.
        with (patch("deskpet.desktop.residents.role_available", side_effect=lambda name: name != TEAM[2]),
              self.assertRaises(ValueError)):
            self.desk.set_resident_roles(TEAM)
        self.assert_team(TEAM[:2])
        self.assertEqual(tuple(self.desk.residents), original)
        self.assertEqual(tuple(self.desk.visitor_pets), original)
        self.desk.settings.sync()
        self.close_desktop()
        self.start_desktop()
        self.assert_team(TEAM[:2])

    def test_visit_pool_blocking_and_disabling_only_affect_random_guests(self):
        self.desk.set_resident_roles(TEAM)
        self.desk.set_local_visits(True)
        self.visit(*TEAM)
        self.assertFalse(self.desk.local_guests)
        self.visit(*TEAM, "伊芙利特")
        visitor, = self.desk.local_guests
        self.assertEqual(visitor.rig.name, "伊芙利特")
        visitor.enter_screen(0)
        self.desk.visit_blocks.set_blocked(TEAM[1], True)
        self.desk.set_local_visits(False)
        self.assertIsNotNone(visitor.exit_direction)
        self.assert_team(TEAM)

    def test_adding_an_existing_visitor_leaves_one_copy_with_no_deadline(self):
        self.desk.set_local_visits(True)
        self.visit(TEAM[1])
        guest, = self.desk.local_guests
        guest.enter_screen(0)
        self.desk.set_resident_roles(TEAM[:2])
        self.assert_team(TEAM[:2])
        self.assertFalse(self.desk.local_guests)
        self.assertEqual(tuple(self.desk.visitor_pets), tuple(self.desk.residents))

    def test_population_limit_counts_residents_and_trims_only_random_visitors(self):
        self.desk.set_resident_roles(TEAM)
        self.desk.set_local_visits(True)
        self.desk.set_desktop_pet_limit(4)
        with patch.object(self.desk.net, "pending_visitor_peers", return_value={"incoming"}):
            self.assertFalse(self.desk.has_local_visitor_room())
        self.visit("伊芙利特")
        visitor, = self.desk.local_guests
        visitor.enter_screen(0)
        self.assertFalse(self.desk.has_local_visitor_room())
        self.visit("星极")
        self.assertEqual(len(self.desk.visitor_pets), 3)
        self.desk.set_desktop_pet_limit(3)
        self.assertIsNotNone(visitor.exit_direction)
        visitor.walkedOut.emit()
        self.assertFalse(self.desk.has_local_visitor_room())
        self.assertFalse(self.desk.local_guests)
        self.assert_team(TEAM)

    def test_removing_and_closing_release_windows_rigs_and_held_files(self):
        self.desk.set_resident_roles(TEAM)
        kept, removed = self.desk.residents
        removed.enter_screen(0)
        sample = self.folder / "暂存.txt"
        sample.write_text("保留", encoding="utf-8")
        self.assertTrue(self.desk.files.drop(removed, [sample]))
        parcel = self.desk.files.parcel_in_hand(removed)
        self.assertTrue(parcel.local_only)
        removed_rig, kept_rig = removed.rig, kept.rig
        self.desk.set_resident_roles(TEAM[:2])
        self.assert_team(TEAM[:2])
        self.assertEqual(tuple(self.desk.visitor_pets), (kept,))
        self.assertIs(self.desk.files.parcel_in_hand(self.home), parcel)
        self.assertTrue(removed.isHidden())
        self.assertFalse(removed.timer.isActive())
        QCoreApplication.sendPostedEvents(removed, QEvent.DeferredDelete)
        self.assertIsNone(removed_rig.handle)
        self.close_desktop()
        self.assertIsNone(kept_rig.handle)
        self.assertEqual(sample.read_text(encoding="utf-8"), "保留")

    def test_new_and_existing_residents_follow_desktop_settings(self):
        self.desk.set_resident_roles(TEAM[:2])
        self.desk.set_character_size(80)
        self.home.set_frame_rate(45)
        self.home.set_character_opacity(75)
        self.home.set_orbit_enabled(True)
        self.home.set_gravity_direction(LEFT)
        self.home.set_show_head_labels(False)
        self.desk.set_resident_roles(TEAM)
        self.assert_team(TEAM)
        for pet in self.desk.residents:
            self.assertEqual((pet.size_percent, pet.frame_rate, pet.opacity_percent), (80, 45, 75))
            self.assertTrue(pet.orbit_enabled)
            self.assertEqual(pet.gravity_direction, LEFT)
            self.assertFalse(pet.show_head_labels)
