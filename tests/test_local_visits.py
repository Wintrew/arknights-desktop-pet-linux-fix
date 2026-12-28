"""Exercise offline visitors through the desktop controller and actual Qt pets."""
import math
import os
import sys
from pathlib import Path
import tempfile
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QRectF, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QImage, QMouseEvent, QPainter, QRegion
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from deskpet.animation.actions._running import foot_sample
from deskpet.animation.contacts import world_anchor
from deskpet.animation.music import Rhythm
from deskpet.animation.outfits import outfit_choices, saved_outfit
from deskpet.animation.policy import validate_policy
from deskpet.animation.rig import CHEST
from deskpet.desktop.role_cards import LOCAL_VISIT_BLOCKED
from deskpet.desktop.screen_edges import DOWN, LEFT, RIGHT, UP, along, edge_distance
from deskpet.desktop.visit_blocks import LocalVisitBlocks
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya, visible_region


class LocalVisitsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建用于本地访客与社交动作测试的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        """建立隔离配置下的本机角色和桌面管理器。"""
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = QSettings(str(self.folder / "prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))
        self.home = Amiya("阿米娅", size=60)
        self.desk = RoamingDesktop(self.home, identity_directory=self.folder / "identity")
        self.addCleanup(self.desk.close)
        self.home.show()
        self.home.timer.stop()

    def spawn(self):
        """触发一次单机来访并返回新来的测试角色。"""
        previous = set(self.desk.local_guests)
        self.desk.next_local_visit = 0.
        self.desk.local_visit_tick()
        guest, = self.desk.local_guests.keys() - previous
        guest.timer.stop()
        area = guest.display.availableGeometry()
        edge = area.left() if guest.facing > 0 else area.right() + 1
        guest.root.setX(edge + guest.facing * guest.edge_span())
        guest.advance_crossing(.04)
        self.assertEqual(guest.mode, "walk")
        return guest

    def use_wide_display(self, *pets):
        """为需要并排摆放大角色或板凳的测试提供有足够空位的屏幕。"""
        area = QRect(0, 0, 1440, 900)
        display = self.home.display
        self.enterContext(patch.object(display, "geometry", return_value=area))
        self.enterContext(patch.object(display, "availableGeometry", return_value=area))
        self.enterContext(patch.object(display, "virtualSiblings", return_value=[display]))
        for pet in pets:
            pet.display = display
            pet.root = QPointF(area.center().x(), area.bottom()-6+pet.ground_offset())
        return area

    def test_accessible_from_settings_and_arrivals_respect_five_pet_limit(self):
        """验证设置入口可以启用单机访客，且桌面同时最多容纳五名角色。"""
        toggle = self.home.show_settings().visits
        self.assertFalse(toggle.isChecked())
        toggle.click()
        self.assertTrue(self.settings.value("localVisitsEnabled", False, type=bool))
        guests = [self.spawn() for _ in range(4)]
        self.assertFalse(self.desk.net.identity)
        self.assertEqual(len({guest.rig.name for guest in guests}), 4)
        for guest in guests:
            self.assertIs(guest.display, self.home.display)
            self.assertEqual(guest.owner, guest.rig.name)
            self.assertFalse(guest.name_rect.isEmpty())
        self.assertFalse(self.desk.has_local_visitor_room())
        self.desk.next_local_visit = 0.
        self.desk.local_visit_tick()
        self.assertEqual(len(self.desk.visitor_pets), 4)

        toggle.click()
        self.assertFalse(self.desk.local_visit_timer.isActive())
        self.assertTrue(all(guest.mode == "exit" for guest in guests))
        self.assertFalse(self.desk.has_local_visitor_room())
        leaving = guests[0]
        area = leaving.display.availableGeometry()
        edge = area.right() + 1 if leaving.facing > 0 else area.left()
        leaving.root.setX(edge + leaving.facing * leaving.edge_span())
        leaving.advance_crossing(.04)
        self.assertTrue(self.desk.has_local_visitor_room())

    def test_blocking_from_guest_menu_returns_files_and_survives_restart(self):
        guest = self.pair_on_desktop("万顷")
        path = self.folder / "暂存.txt"
        path.write_text("保留", encoding="utf-8")
        self.assertTrue(self.desk.files.drop(guest, [path]))
        parcel = self.desk.files.parcel_in_hand(guest)

        class BlockMenu(QMenu):
            def exec(self, pos):
                return next(a for a in self.actions() if a.text() == "屏蔽单机串门")

        with patch("pet.QMenu", BlockMenu):
            guest.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
        self.assertEqual(guest.mode, "exit")
        self.assertIs(self.desk.files.parcel_in_hand(self.home), parcel)
        self.settings.sync()
        saved = LocalVisitBlocks(QSettings(self.settings.fileName(), QSettings.IniFormat))
        self.assertTrue(saved.is_blocked("万顷"))
        self.assertFalse(saved.is_blocked(self.home.rig.name))
        guest.walkedOut.emit()
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=("阿米娅", "万顷")):
            self.desk.set_local_visits(True)
            self.desk.local_visit_tick()
            self.assertFalse(self.desk.local_guests)
            self.desk.visit_blocks.set_blocked("万顷", False)
            self.assertEqual(self.spawn().rig.name, "万顷")

    def join_residents(self, guest, *, replace=None, during_menu=None):
        """通过访客菜单加入常驻，队列已满时选择要替换的具体角色。"""
        class GuestMenu(QMenu):
            def exec(menu, pos):
                join, = (a for a in menu.actions() if a.text() == "加入常驻队列")
                self.assertTrue(join.isEnabled())
                if replace is None:
                    self.assertIsNone(join.menu())
                    action = join
                else:
                    choices = {child.text(): child for child in join.menu().actions()}
                    labels = {pet: f"替换 {pet.rig.name}" for pet in self.desk.residents}
                    labels[self.desk.home] = f"替换 {self.desk.home.rig.name}（主控）"
                    self.assertCountEqual(choices, labels.values())
                    action = choices[labels[replace]]
                    self.assertTrue(action.isEnabled())
                if during_menu:
                    during_menu()
                return action

        with patch("pet.QMenu", GuestMenu):
            guest.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))

    def test_guest_menu_keeps_local_visitor_outfit_and_files_without_dismissing_others(self):
        guest = self.pair_on_desktop("万顷")
        outfit = outfit_choices("万顷")[1][0]
        guest.switch_role("万顷", outfit)
        guest_rig = guest.rig
        other = self.pair_on_desktop("塞雷娅")
        other_rig = other.rig
        path = self.folder / "暂存.txt"
        path.write_text("保留", encoding="utf-8")
        self.assertTrue(self.desk.files.drop(guest, [path]))
        parcel = self.desk.files.parcel_in_hand(guest)
        self.assertIsNotNone(parcel)
        dialog = self.home.show_settings()

        self.join_residents(guest)

        self.assertIs(self.desk.home, self.home)
        self.assertEqual(self.desk.resident_roles, ("阿米娅", "万顷"))
        self.assertEqual(tuple(self.desk.residents), (guest,))
        self.assertEqual(tuple(self.desk.local_guests), (other,))
        self.assertIn("阿米娅", dialog.role.text())
        self.assertEqual((self.desk.net.role, self.desk.net.outfit), ("阿米娅", ""))
        self.assertIs(guest.rig, guest_rig)
        self.assertEqual(guest.rig.outfit, outfit)
        self.assertEqual(saved_outfit(self.settings, "万顷"), outfit)
        self.assertIs(self.desk.files.parcel_in_hand(guest), parcel)
        self.assertTrue(guest.rig.carrying and parcel.local_only)
        self.assertTrue(guest.isVisible())
        self.assertCountEqual(self.desk.visitor_pets, (guest, other))
        self.assertIs(other.rig, other_rig)
        self.assertTrue(other.isVisible())

    def test_departing_local_can_be_kept_even_halfway_out_and_stays(self):
        guest = self.pair_on_desktop("万顷")
        rig = guest.rig
        self.desk.end_local_visit(guest)
        guest.timer.stop()
        area = guest.display.availableGeometry()
        guest.root.setX(area.right()+10.)
        guest.redraw()
        self.assertTrue(guest.visible_departure())
        self.assertFalse(guest.acceptDrops())
        self.join_residents(guest)
        self.assertIn(guest, self.desk.residents)
        self.assertIs(guest.rig, rig)
        self.assertIsNone(guest.exit_direction)
        self.assertTrue(guest.acceptDrops())
        self.assertIn("万顷", self.settings.value("residentRoles"))
        self.assertTrue(area.contains(guest.root.toPoint()))
        self.assertEqual(guest.travel_direction, LEFT)
        guest.walkedOut.emit()
        self.desk.set_local_visits(False)
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            for _ in range(15):
                guest.last_time -= .04
                guest.tick()
        self.assertEqual(guest.mode, "walk")
        self.assertTrue(guest.isVisible())
        self.assertNotIn(guest, self.desk.local_guests)

    def test_departure_started_inside_replacement_menu_can_be_cancelled(self):
        self.desk.set_resident_roles(("阿米娅", "万顷", "塞雷娅"))
        guest = self.pair_on_desktop("伊芙利特")
        self.join_residents(guest, replace=self.home, during_menu=lambda: self.desk.end_local_visit(guest))
        self.assertIs(self.desk.home, guest)
        self.assertEqual(self.desk.resident_roles, ("伊芙利特", "万顷", "塞雷娅"))
        self.assertIsNone(guest.exit_direction)
        self.assertEqual(guest.mode, "walk")
        self.assertTrue(guest.acceptDrops())

    def test_departed_visitor_cannot_replace_a_resident_from_a_stale_menu(self):
        roles = ("阿米娅", "万顷", "塞雷娅")
        self.desk.set_resident_roles(roles)
        guest = self.pair_on_desktop("伊芙利特")
        self.desk.end_local_visit(guest)
        guest.timer.stop()
        self.join_residents(guest, replace=self.desk.residents[0], during_menu=guest.walkedOut.emit)
        self.assertEqual(self.desk.resident_roles, roles)
        self.assertNotIn(guest, self.desk.visitor_pets)
        self.assertTrue(guest.isHidden())

    def test_resident_settings_reuse_the_visible_departing_visitor(self):
        guest = self.pair_on_desktop("万顷")
        self.desk.end_local_visit(guest)
        guest.timer.stop()
        self.desk.set_resident_roles(("阿米娅", "万顷"))
        self.assertEqual(self.desk.residents, [guest])
        self.assertIsNone(guest.exit_direction)
        self.assertEqual(guest.mode, "walk")
        self.assertTrue(guest.acceptDrops())

    def test_departing_remote_guest_is_copied_without_interrupting_the_return(self):
        remote = Amiya("塞雷娅", owner="好友", size=60)
        remote.desktop = self.desk
        remote.show()
        self.desk.leaving.add(remote)
        remote.start_exit(RIGHT)
        remote.timer.stop()
        self.join_residents(remote)
        resident, = self.desk.residents
        self.assertIsNot(resident, remote)
        self.assertTrue(resident.local_guest)
        self.assertEqual(resident.rig.name, remote.rig.name)
        self.assertIsNone(resident.exit_direction)
        self.assertIn(remote, self.desk.leaving)
        self.assertEqual(remote.exit_direction, RIGHT)

    def test_guest_menu_preserves_both_seats_on_a_shared_bench(self):
        guest = self.pair_on_desktop("伊芙利特")
        area = self.home.rest_area()
        guest.start_rest()
        guest.advance_rest(.3, area)
        bench = guest.bench
        self.home.start_rest(bench)
        self.home.advance_rest(.3, area)
        self.assertEqual(list(bench.occupants.values()), [guest, self.home])

        self.join_residents(guest)

        self.assertEqual(self.desk.resident_roles, ("阿米娅", "伊芙利特"))
        self.assertEqual((self.home.mode, guest.mode), ("rest", "rest"))
        self.assertIs(self.home.bench, bench)
        self.assertIs(guest.bench, bench)
        self.assertEqual(list(bench.occupants.values()), [guest, self.home])

    def test_guest_menu_copies_remote_outfit_without_ending_visit(self):
        outfit = outfit_choices("万顷")[1][0]
        link = self.desk.net.watch(QTcpSocket())
        self.addCleanup(link.close)
        link.live = True
        link.offer = dict(role="万顷", outfit=outfit, size=60, direction=1)
        self.desk.net.incoming.add(link)
        self.desk.arrive(link, dict(link.offer, name="好友"))
        guest = self.desk.guests[link]
        guest.enter_screen(0)
        guest.timer.stop()
        rig = guest.rig
        self.assertEqual(rig.outfit, outfit)
        self.assertEqual(self.home.rig.outfit, "")

        self.join_residents(guest)

        resident, = self.desk.residents
        self.assertEqual(self.desk.resident_roles, ("阿米娅", "万顷"))
        self.assertEqual(resident.rig.outfit, outfit)
        self.assertEqual(saved_outfit(self.settings, "万顷"), outfit)
        self.assertTrue(resident.local_guest)
        self.assertIsNot(resident.rig, rig)

        class DuplicateMenu(QMenu):
            def exec(menu, pos):
                actions = {a.text(): a for a in menu.actions()}
                self.assertNotIn("加入常驻队列", actions)
                self.assertFalse(actions["已在常驻队列"].isEnabled())

        with patch("pet.QMenu", DuplicateMenu):
            guest.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
        self.assertFalse(self.desk.add_visitor_to_residents(guest))
        self.assertEqual(tuple(self.desk.residents), (resident,))
        self.assertIs(self.desk.guests[link], guest)
        self.assertIs(guest.rig, rig)
        self.assertEqual(guest.owner, "好友")
        self.assertTrue(guest.isVisible())
        self.assertFalse(link.closed)
        link.close()
        self.assertFalse(self.desk.guests)
        self.assertEqual(resident.rig.outfit, outfit)
        self.assertTrue(resident.isVisible())

    def test_full_guest_menu_can_replace_a_companion_without_switching_home(self):
        self.desk.set_resident_roles(("阿米娅", "万顷", "塞雷娅"))
        removed, kept = self.desk.residents
        guest = self.pair_on_desktop("伊芙利特")
        self.join_residents(guest, replace=removed)
        self.assertIs(self.desk.home, self.home)
        self.assertCountEqual(self.desk.residents, (guest, kept))
        self.assertNotIn(guest, self.desk.local_guests)
        self.assertNotIn(removed, self.desk.visitor_pets)
        self.assertTrue(removed.isHidden())
        self.assertTrue(guest.isVisible() and kept.isVisible())

    def test_full_guest_menu_can_replace_the_primary_and_keep_both_companions(self):
        self.desk.set_resident_roles(("阿米娅", "万顷", "塞雷娅"))
        companions = tuple(self.desk.residents)
        guest = self.pair_on_desktop("伊芙利特")
        rig = guest.rig
        dialog = self.home.show_settings()
        path = self.folder / "暂存.txt"
        path.write_text("保留", encoding="utf-8")
        self.assertTrue(self.desk.files.drop(self.home, [path]))
        parcel = self.desk.files.parcel_in_hand(self.home)
        self.assertIsNotNone(parcel)
        self.join_residents(guest, replace=self.home)
        self.assertIs(self.desk.home, guest)
        self.assertIs(guest.rig, rig)
        self.assertIs(self.desk.files.parcel_in_hand(guest), parcel)
        self.assertIs(dialog.home, guest)
        self.assertIn("伊芙利特", dialog.role.text())
        self.assertFalse(guest.local_guest)
        self.assertFalse(guest.owner)
        self.assertNotIn(guest, self.desk.local_guests)
        self.assertEqual(tuple(self.desk.residents), companions)
        self.assertEqual(self.desk.resident_roles, ("伊芙利特", "万顷", "塞雷娅"))
        self.assertEqual(self.desk.net.role, "伊芙利特")
        self.assertEqual(self.settings.value("role"), "伊芙利特")
        self.assertTrue(self.home.isHidden())

    def test_full_guest_menu_does_not_replace_a_new_occupant_in_the_same_slot(self):
        self.desk.set_resident_roles(("阿米娅", "万顷", "塞雷娅"))
        removed, kept = self.desk.residents
        guest = self.pair_on_desktop("伊芙利特")
        updated = ("阿米娅", "星极", "塞雷娅")
        self.join_residents(guest, replace=removed, during_menu=lambda: self.desk.set_resident_roles(updated))
        self.assertEqual(self.desk.resident_roles, updated)
        self.assertIn(kept, self.desk.residents)
        self.assertIn(guest, self.desk.local_guests)
        self.assertFalse(guest.menu_open)

    def test_guest_menu_rechecks_capacity_after_menu_opens(self):
        guest = self.pair_on_desktop("伊芙利特")
        roles = ("阿米娅", "万顷", "塞雷娅")
        self.join_residents(guest, during_menu=lambda: self.desk.set_resident_roles(roles))
        self.assertEqual(self.desk.resident_roles, roles)
        self.assertIn(guest, self.desk.local_guests)
        self.assertFalse(guest.menu_open)

    def test_guest_menu_ignores_selection_after_visitor_disappears(self):
        guest = self.pair_on_desktop("塞雷娅")
        original = self.home.rig
        self.join_residents(guest, during_menu=lambda: self.desk.end_local_visit(guest, immediate=True))
        self.assertEqual(self.desk.resident_roles, ("阿米娅",))
        self.assertNotIn(guest, self.desk.visitor_pets)
        self.assertIs(self.home.rig, original)
        self.assertFalse(self.settings.contains("role"))

    def test_blocked_portrait_and_preview_button_share_one_preference_across_outfits(self):
        self.home.show_role_picker()
        picker = self.home.role_picker
        self.app.processEvents()
        roles = picker.roles
        item = roles.findItems("万顷", Qt.MatchExactly)[0]
        roles.scrollToItem(item)
        point = roles.visualItemRect(item).center()
        labels = []

        class VisitMenu(QMenu):
            def exec(self, pos):
                action, = self.actions()
                labels.append(action.text())
                return action

        with patch("deskpet.desktop.role_picker.QMenu", VisitMenu):
            self.app.sendEvent(roles.viewport(), QContextMenuEvent(
                QContextMenuEvent.Mouse, point, roles.viewport().mapToGlobal(point)))
        self.assertEqual(labels, ["屏蔽单机串门"])
        self.assertTrue(item.data(LOCAL_VISIT_BLOCKED))
        self.assertIn("已屏蔽", item.toolTip())
        picker.search.setText("万顷")
        picker.outfits.setCurrentRow(1)
        self.assertEqual(picker.visit_button.text(), "解除屏蔽")
        self.assertTrue(picker.apply_button.isEnabled())
        picker.reject()
        self.assertEqual(self.home.rig.name, "阿米娅")
        self.assertEqual(saved_outfit(self.settings, "万顷"), "")
        self.home.show_role_picker()
        picker = self.home.role_picker
        picker.search.setText("万顷")
        picker.refresh_packs()
        self.assertTrue(picker.roles.currentItem().data(LOCAL_VISIT_BLOCKED))
        picker.visit_button.click()
        self.assertFalse(picker.roles.currentItem().data(LOCAL_VISIT_BLOCKED))
        self.assertFalse(self.desk.visit_blocks.is_blocked("万顷"))
        picker.search.setText("不存在的干员")
        self.assertTrue(picker.visit_button.isHidden())
        picker.reject()

    def test_selecting_a_visiting_role_replaces_it_before_showing_another_outfit(self):
        outfit = outfit_choices("万顷")[1][0]
        self.home.select_home_role("万顷", outfit)
        self.home.select_home_role("阿米娅")
        guest = self.pair_on_desktop("万顷")
        self.assertEqual(guest.rig.outfit, outfit)
        self.home.select_home_role("万顷", "")
        self.assertTrue(guest.isHidden())
        self.assertFalse(self.desk.local_guests)
        self.assertEqual((self.home.rig.name, self.home.rig.outfit), ("万顷", ""))
        self.assertEqual(saved_outfit(self.settings, "万顷"), "")
        self.desk.visit_blocks.set_blocked("万顷", True)
        self.home.select_home_role("万顷", outfit)
        self.assertEqual(self.home.rig.outfit, outfit)
        self.home.select_home_role("阿米娅")
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=("万顷",)):
            self.desk.next_local_visit = 0.
            self.desk.local_visit_tick()
            self.assertFalse(self.desk.local_guests)

    def test_gravity_settings_land_on_each_of_the_four_edges(self):
        pet = self.home
        area = self.use_wide_display(pet)
        dialog = pet.show_settings()
        for direction in (UP, RIGHT, LEFT, DOWN):
            with self.subTest(direction=direction):
                dialog.gravity.setCurrentIndex(dialog.gravity.findData(direction))
                self.assertEqual(self.settings.value("gravityDirection", type=int), direction)
                pet.root = QPointF(area.center())
                self.assertEqual(pet.mode, "fall")
                with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
                    for _ in range(70):
                        pet.last_time -= .04
                        pet.tick()
                        if pet.mode == "land":
                            break
                self.assertEqual((pet.mode, pet.surface), ("land", direction))
                sole = pet.root - along(direction, pet.ground_offset())
                self.assertAlmostEqual(edge_distance(area, sole, direction), 7 if direction > 0 else 6)

    def desktop_band(self):
        """接入本地乐队信号，使用独立配置和资源目录。"""
        from deskpet.desktop.rehearsal import Rehearsal

        self.settings.setValue("rehearsal/enabled", False)
        self.enterContext(patch("deskpet.animation.role_assets.pack_directory", return_value=self.folder))
        self.enterContext(patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)))
        concert = self.desk.rehearsal = Rehearsal(self.desk)
        self.addCleanup(concert.close)
        concert.server.mixChanged.emit(dict(job="test", enabled=True, tracks=[dict(id="drums")]))
        concert.band.advance()
        return concert

    def test_band_temporarily_grounds_home_and_visitors(self):
        guest = self.pair_on_desktop("万顷")
        home = self.home
        self.use_wide_display(home, guest)
        home.set_gravity_direction(UP)
        home.set_orbit_enabled(True)
        concert = self.desktop_band()
        dialog = home.show_settings()
        self.assertFalse(dialog.orbit.isEnabled() or dialog.gravity.isEnabled())
        self.assertFalse(dialog.orbit.isChecked())
        self.assertEqual(dialog.gravity.currentData(), DOWN)
        home.set_gravity_direction(LEFT)
        home.set_orbit_enabled(True)
        for pet in (home, guest):
            pet.tick()
            self.assertEqual((pet.gravity_direction, pet.orbit_enabled, pet.surface), (DOWN, False, DOWN))
        self.assertEqual(self.settings.value("gravityDirection", type=int), UP)
        self.assertTrue(self.settings.value("orbitEnabled", type=bool))
        concert.server.mixChanged.emit(dict(job="next", enabled=True, tracks=[dict(id="piano")]))
        concert.server.mixChanged.emit(dict(enabled=False))
        dialog.refresh()
        self.assertTrue(dialog.orbit.isEnabled() and dialog.gravity.isEnabled() and dialog.orbit.isChecked())
        self.assertEqual(dialog.gravity.currentData(), UP)
        for pet in (home, guest):
            pet.tick()
            self.assertEqual((pet.gravity_direction, pet.orbit_enabled, pet.surface), (UP, True, UP))

    def test_band_audience_walks_to_separate_free_spaces_before_cheering(self):
        home, guest = self.home, self.pair_on_desktop("万顷")
        area = self.use_wide_display(home, guest)
        concert = self.desktop_band()
        drums = concert.band.players["drums"]
        sync = dict(job="test", playing=True, active=["drums"], bpm=120,
                    playerRect=dict(x=0, y=0, width=area.width(), height=area.height()))
        concert.server.playbackSync.emit(sync)
        for pet in (home, guest):
            pet.root.setX(drums.geometry().center().x())
        for pet in (home, guest):
            pet.last_time -= .04
            pet.tick()
            target = concert.audience.targets[pet]
            self.assertEqual(pet.mode, "walk")
            self.assertGreater(abs(pet.root.x()-target), 1.)
            self.assertLessEqual(abs(pet.root.x()-drums.geometry().center().x()), pet.rig.walk_speed*.04+.01)
        for _ in range(400):
            concert.server.playbackSync.emit(sync)
            for pet in (home, guest):
                pet.last_time -= .04
                pet.tick()
            if home.mode == guest.mode == "dance":
                break
        for pet in (home, guest):
            self.assertEqual((pet.mode, pet.dance_move), ("dance", "应援跳"))
            x = pet.root.x()
            self.assertGreater(abs(x-drums.geometry().center().x()), drums.width()/2+30.)
            self.assertGreater(abs(x-area.center().x()), area.width()//9+30.)
        self.assertGreater(abs(home.root.x()-guest.root.x()), 100.)
        # Moving a musician onto a dancer invalidates just the occupied place.
        home_x, guest_x = home.root.x(), guest.root.x()
        drums.move(round(home_x-drums.width()/4), drums.y())
        concert.audience.next_layout = 0.
        home.tick()
        self.assertNotEqual(home_x, concert.audience.targets[home])
        self.assertEqual(guest_x, concert.audience.targets[guest])

    def test_band_audience_respects_benches_and_waits_if_the_floor_is_full(self):
        home = self.home
        area = self.use_wide_display(home)
        area.moveLeft(-area.width())
        concert = self.desktop_band()
        bench = SimpleNamespace(rect=QRectF(area), vacancy=lambda: None)
        self.enterContext(patch.object(self.desk, "benches_on", return_value=[bench]))
        sync = dict(job="test", playing=True, active=["drums"])
        concert.server.playbackSync.emit(sync)
        home.root.setX(area.center().x())
        home.tick()
        self.assertFalse(concert.audience.targets)
        self.assertEqual(home.mode, "walk")
        bench.rect.setWidth(area.width()*.60)
        concert.audience.next_layout = 0.
        home.tick()
        x = concert.audience.targets[home]
        self.assertGreater(x, bench.rect.right()+30.)
        self.assertLess(x, 0.)
        concert.server.playbackSync.emit(dict(sync, playing=False))
        self.assertFalse(concert.audience.targets)

    def test_orbit_visits_all_four_walls_and_can_be_disabled(self):
        pet = self.home
        area = self.use_wide_display(pet)
        dialog = pet.show_settings()
        dialog.orbit.click()
        self.assertTrue(self.settings.value("orbitEnabled", type=bool))
        self.assertTrue(pet.orbit_enabled)
        hit = []
        pet.wallHit.connect(hit.append)
        for direction in (RIGHT, UP, LEFT, DOWN, RIGHT):
            self.assertEqual(pet.travel_direction, direction)
            pet.root += along(direction, edge_distance(area, pet.root, direction)-pet.corner_margin(area))
            pet.walk_across_displays(area, 1)
            self.assertEqual((pet.surface, pet.mode), (direction, "corner"))
            for _ in range(10):
                pet.advance_corner(.04)
                outline = pet.basis().map(pet.silhouette()).boundingRect().translated(pet.root.toPoint())
                self.assertTrue(area.contains(outline), outline)
            self.assertEqual(pet.mode, "walk")
        self.assertEqual(hit, [RIGHT, UP, LEFT, DOWN, RIGHT])
        dialog.orbit.click()
        self.assertFalse(pet.orbit_enabled)
        self.assertEqual((pet.mode, pet.surface), ("fall", DOWN))

    def test_orbit_turns_keep_the_surface_size_and_the_marker_on_screen(self):
        actor = self.home
        actor.set_character_size(100)
        area = self.use_wide_display(actor)
        actor.set_orbit_enabled(True)
        actor.owner = "好友"
        for facing in (1, -1):
            actor.facing = facing
            for _ in range(4):
                direction = actor.travel_direction
                actor.align_to_surface(area, actor.ground_offset())
                actor.root += along(direction, edge_distance(area, actor.root, direction)-actor.corner_margin(area)-.1)
                actor.redraw()
                size = actor.size()
                previous = actor.arrow_rect.center()+actor.pos()
                actor.walk_across_displays(area, .2)
                self.assertEqual(actor.mode, "corner")
                actor.redraw()
                for frame in range(24):
                    if frame:
                        actor.advance_corner(1./60)
                    self.assertEqual(actor.size(), size)
                    self.assertTrue(area.contains(actor.badge_rect.translated(actor.pos())))
                    current = actor.arrow_rect.center()+actor.pos()
                    self.assertLess((current-previous).manhattanLength(), 25, (direction, frame))
                    previous = current
                self.assertEqual(actor.mode, "walk")

    def test_overdue_orbit_rest_walks_inward_from_either_corner(self):
        pet = self.home
        pet.set_orbit_enabled(True)
        area = self.use_wide_display(pet)
        now = time.monotonic()
        for facing, fraction in ((1, .36), (-1, .65), (1, .61), (-1, .33)):
            with self.subTest(facing=facing, fraction=fraction):
                pet.facing = facing
                pet.next_rest = now-120.
                start = area.left() if facing == 1 else area.right()+1
                pet.root.setX(start+facing*pet.corner_margin(area))
                with patch("pet.random.uniform", return_value=fraction) as choose:
                    self.assertFalse(pet.walk_to_rest(now, area, 2.))
                    pet.root.setX(start+facing*(fraction*area.width()-10.))
                    self.assertFalse(pet.walk_to_rest(now, area, 2.))
                    choose.assert_called_once()
                pet.root.setX(start+facing*fraction*area.width())
                self.assertTrue(pet.walk_to_rest(now, area, 2.))
                center = (pet.bench.rect.center().x()-area.left())/area.width()
                self.assertTrue(.2 < center < .8, center)
                self.assertEqual(pet.facing, facing)
                pet.start_rise()
                pet.advance_rest(.3, area)

    def test_orbit_rest_near_exit_waits_but_manual_seating_and_sharing_still_work(self):
        self.desk.set_local_visits(True)
        guest = self.spawn_bench_guest()
        pet = self.home
        area = self.use_wide_display(pet, guest)
        pet.set_orbit_enabled(True)
        pet.root.setX(area.right()-pet.corner_margin(area))
        pet.facing = 1
        pet.next_rest = 0.
        self.assertFalse(pet.walk_to_rest(time.monotonic(), area, 2.))
        pet.start_rest()
        self.assertIsNotNone(pet.bench)
        guest.next_rest = 0.
        guest.root.setX(pet.bench.seat_x(pet.bench.vacancy()))
        self.assertTrue(guest.walk_to_rest(time.monotonic(), area, 2.))
        self.assertIs(guest.bench, pet.bench)

    def test_population_setting_trims_only_the_excess_local_visitors(self):
        dialog = self.home.show_settings()
        self.assertEqual(dialog.pet_limit.currentData(), 5)
        self.assertEqual([dialog.pet_limit.itemData(i) for i in range(dialog.pet_limit.count())], list(range(3, 11)))
        dialog.visits.click()
        guests = [self.spawn() for _ in range(4)]
        dialog.pet_limit.setCurrentIndex(dialog.pet_limit.findData(3))
        self.assertEqual(self.settings.value("desktopPetLimit", type=int), 3)
        self.assertEqual(sum(guest.exit_direction is not None for guest in guests), 2)
        self.desk.make_room_for_remote_guests()
        self.assertEqual(sum(guest.exit_direction is not None for guest in guests), 2)
        self.assertFalse(self.desk.has_local_visitor_room())
        dialog.pet_limit.setCurrentIndex(dialog.pet_limit.findData(10))
        self.assertTrue(self.desk.has_local_visitor_room())

    def test_held_file_stays_local_and_passes_back_on_dismissal(self):
        """验证单机访客的文件只在本机暂存，送走访客时文件交还主角。"""
        self.desk.set_local_visits(True)
        guest = self.spawn()
        path = self.folder / "样本.txt"
        path.write_text("单机暂存", encoding="utf-8")
        files = self.desk.files
        with (patch.object(files, "trusted_devices", return_value={"one": None, "two": None}),
              patch.object(files, "devices", side_effect=AssertionError("local file opened LAN chooser"))):
            self.assertTrue(files.drop(guest, [path]))
            parcel = files.parcel_in_hand(guest)
            self.assertTrue(guest.rig.carrying and parcel.local_only)
            with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
                start = guest.root.x()
                for _ in range(6):
                    guest.last_time -= .025
                    guest.tick()
                self.assertEqual(guest.root.x(), start)
                self.assertEqual(guest.rig.walk_phase(), 0.)
                files.take(parcel)
                guest.last_time -= .025
                guest.tick()
                self.assertNotEqual(guest.root.x(), start)
            self.assertTrue(files.drop(guest, [path]))
            parcel = files.parcel_in_hand(guest)
            files.activate(parcel)
            files.show_picker(parcel)
            self.assertIsNone(parcel.picker)
            self.desk.local_guests[guest] = 0.
            self.desk.next_local_visit = math.inf
            self.desk.local_visit_tick()
            self.assertEqual(guest.mode, "walk")
            guest.sendHome.emit()
            self.assertEqual(guest.mode, "exit")
            self.assertIs(files.parcel_in_hand(self.home), parcel)
            self.assertTrue(parcel.local_only)
            self.assertEqual(parcel.paths[0].read_text(encoding="utf-8"), "单机暂存")

    def spawn_bench_guest(self):
        # Bench transitions require a standing rig. Lemuen has her own
        # chair and deliberately declines start_rest even on an empty seat.
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=("塞雷娅", "伊芙利特")):
            return self.spawn()

    def test_visit_with_a_wheelchair_leaves_the_bench_to_its_sitter(self):
        guest = self.pair_on_desktop("蕾缪安")
        self.home.start_rest()
        bench = self.home.bench
        guest.start_rest(bench, automatic=True)
        self.assertIsNone(guest.bench)
        self.assertEqual(guest.mode, "walk")
        self.assertEqual(list(bench.occupants.values()), [self.home])

    def test_visit_expiry_lets_the_guest_finish_resting(self):
        """验证访客停留期到了仍能完成当前的休息。"""
        self.desk.set_local_visits(True)
        guest = self.spawn_bench_guest()
        self.home.start_rest()
        bench = self.home.bench
        guest.root.setX(bench.seat_x(-self.home.facing))
        guest.start_rest(bench, automatic=True)
        guest.advance_rest(.26, guest.rest_area())
        self.desk.local_guests[guest] = 0.
        self.desk.next_local_visit = math.inf

        self.desk.local_visit_tick()
        self.assertEqual(guest.mode, "rest")
        self.assertIn(guest, bench.occupants.values())
        guest.rest_until = 0.
        guest.tick()
        self.assertEqual(guest.mode, "rise")
        self.desk.local_visit_tick()
        self.assertEqual(guest.mode, "rise")
        guest.advance_rest(.26, guest.rest_area())
        self.desk.local_visit_tick()
        self.assertEqual(guest.mode, "exit")
        self.assertEqual(list(bench.occupants.values()), [self.home])

    def test_expiry_and_walkout_both_allow_media_hover(self):
        """访客在悬停时到期或离场途中再次悬停，都能操作完整的媒体按钮。"""
        self.desk.set_local_visits(True)
        guest = self.spawn()
        guest.switch_role("缪尔赛思")
        guest.root.setX(guest.display.availableGeometry().center().x()-80)
        guest.redraw()
        self.desk.next_local_visit = math.inf
        self.desk.local_guests[guest] = 0.

        def hover(point, frames):
            with patch("pet.QCursor.pos", return_value=point):
                for _ in range(frames):
                    guest.last_time -= .035
                    guest.tick()

        outside = QPoint(-10000, -10000)
        for departing in (False, True):
            with self.subTest(departing=departing):
                position = QPointF(guest.root)
                chest = guest.origin + guest.basis().map(guest.rig.grip_point(CHEST, 0))
                hover(guest.mapToGlobal(chest.toPoint()), 24)
                self.desk.local_visit_tick()
                self.assertEqual(guest.mode, "hover")
                self.assertAlmostEqual(guest.root.x(), position.x())
                self.assertTrue(all(button.isVisible() for button in guest.buttons))
                with patch("pet.send_media", return_value=None) as send:
                    for i, button in enumerate(guest.buttons):
                        hover(guest.mapToGlobal(button.geometry().center()), 12)
                        self.assertTrue(button.isVisible())
                        QTest.mouseClick(button, Qt.LeftButton)
                        send.assert_called_with(i, guest)
                hover(outside, 14)
                if not departing:
                    self.desk.local_visit_tick()
                    guest.timer.stop()
                self.assertEqual(guest.mode, "exit")
                self.assertLess(guest.facing, 0)
                self.assertTrue(all(button.isHidden() for button in guest.buttons))
        self.assertLess(guest.root.x(), position.x())

    def test_grab_during_walkout_lands_then_finishes_once(self):
        """离场中可直接按住访客拖动，落地后沿原方向完成离场并释放名额。"""
        self.desk.set_local_visits(True)
        guest = self.spawn()
        guest.switch_role("缪尔赛思")
        area = guest.display.availableGeometry()
        guest.root.setX(area.center().x()+80)
        guest.sendHome.emit()
        guest.timer.stop()
        guest.advance_crossing(.04)
        point = guest.origin + guest.basis().map(guest.rig.grip_point(CHEST, 0))
        self.assertTrue(guest.input_contains(point.toPoint()))
        QTest.mousePress(guest, Qt.LeftButton, pos=point.toPoint())
        self.assertEqual(guest.mode, "held")
        self.assertIs(guest.mouseGrabber(), guest)
        guest.sendHome.emit()
        self.assertEqual(guest.mode, "held")
        target = guest.mapToGlobal(point.toPoint()) - QPoint(180, 100)
        with patch("pet.QCursor.pos", return_value=target):
            guest.last_time -= .035
            guest.tick()
            self.assertLess(guest.root.x(), area.center().x())
            self.assertLess(guest.root.y(), area.bottom()-60)
            QTest.mouseRelease(guest, Qt.LeftButton, pos=guest.mapFromGlobal(target))
        self.assertIsNone(guest.mouseGrabber())
        self.assertEqual(guest.mode, "fall")
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            for _ in range(80):
                guest.last_time -= .035
                guest.tick()
                if guest.mode == "exit":
                    break
            self.assertEqual((guest.mode, guest.facing), ("exit", 1))
            guest.root.setX(area.right()+guest.edge_span()+1)
            guest.tick()
        self.assertTrue(guest.isHidden())
        self.assertNotIn(guest, self.desk.local_guests)

    def test_departing_visitor_can_use_the_menu_and_partner_in_an_action(self):
        guest = self.pair_on_desktop("Mon3tr")
        self.desk.end_local_visit(guest)
        guest.timer.stop()
        self.assertEqual(guest.mode, "exit")

        class NodMenu(QMenu):
            def exec(self, pos):
                return next(a for a in self.actions() if a.text() == "点头" and a.isEnabled())

        with patch("pet.QMenu", NodMenu):
            guest.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
        self.assertEqual(guest.mode, "gesture")
        self.desk.end_gesture(interrupted=False)
        self.desk.advance_policy()
        self.assertIsNotNone(guest.exit_direction)
        guest.start_exit(guest.exit_direction)
        guest.timer.stop()
        self.assertIs(self.desk.nearby_contact_partner(self.home), guest)
        self.assertTrue(self.desk.start_pair_contact(self.home, "hug", guest))
        self.assertIn(guest, self.desk.pair_contact.pets)
        self.desk.end_pair_contact(interrupted=False)
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            guest.tick()
        self.assertEqual(guest.mode, "exit")

    def test_adjacent_benches_keep_a_gap_during_resize_and_rise(self):
        """验证相邻板凳在体型变化和起身时保持间隔。"""
        self.desk.set_local_visits(True)
        with patch("pet.QSettings", return_value=self.settings):
            guest = self.spawn_bench_guest()
        area = self.use_wide_display(self.home, guest)
        guest.facing = self.home.facing = 1
        guest.root.setX(self.home.root.x())
        self.home.start_rest()
        self.home.advance_rest(.3, area)
        first = self.home.bench
        original = first.rect.getRect()
        self.home.start_rise()
        guest.start_rest()
        self.assertIsNotNone(guest.bench)
        self.assertIsNot(guest.bench, first)
        guest.advance_rest(.3, area)
        for size in (60, 100, 80):
            guest.set_character_size(size)
            self.assertEqual(first.rect.getRect(), original)
            left, right = sorted((guest.bench.rect, first.rect), key=lambda rect: rect.left())
            self.assertGreaterEqual(right.left()-left.right(), first.gap-.01)
            self.assertGreaterEqual(left.left(), area.left())
            self.assertLessEqual(right.right(), area.right()+1)

    def test_full_bench_does_not_stop_a_passing_automatic_rester(self):
        """验证已坐满的板凳不会使经过的自动休息角色停在原地。"""
        self.desk.set_local_visits(True)
        sitter, walker = self.spawn_bench_guest(), self.spawn_bench_guest()
        area = self.use_wide_display(self.home, sitter, walker)
        self.home.start_rest()
        sitter.start_rest(self.home.bench)
        walker.root.setX(self.home.root.x())
        walker.next_rest = 0.
        now = time.monotonic()
        self.assertFalse(walker.walk_to_rest(now, area, 2.))
        self.assertIsNone(walker.bench)
        self.assertGreater(walker.next_rest, now)
        walker.root.setX(area.right()-64)
        walker.facing = 1
        self.assertTrue(walker.walk_to_rest(walker.next_rest+1., area, 2.))
        self.assertFalse(walker.bench.rect.intersects(self.home.bench.rect))

    def test_smaller_display_shares_or_defers_instead_of_stacking_benches(self):
        """验证空间缩小时优先共享座位，无法安排时延后休息。"""
        self.desk.set_local_visits(True)
        guest, walker = self.spawn_bench_guest(), self.spawn_bench_guest()
        area = QRect(-800, 0, 800, 600)
        display = SimpleNamespace(availableGeometry=lambda: area)
        for pet in (self.home, guest, walker):
            pet.display = display
        for pet, x in ((self.home, -690), (guest, -170)):
            pet.root.setX(x)
            pet.start_rest()
            pet.advance_rest(.3, area)

        width = self.home.bench.rect.width()
        area.setWidth(math.ceil(2*max(width/2, 62+.21*width)+10))
        self.home.advance_rest(.04, area)
        guest.advance_rest(.04, area)
        self.assertIsNone(guest.bench)
        self.assertEqual(guest.mode, "walk")
        guest.start_rest()
        self.assertIs(guest.bench, self.home.bench)
        walker.next_rest = 0.
        now = time.monotonic()
        self.assertFalse(walker.walk_to_rest(now, area, 2.))
        self.assertGreater(walker.next_rest, now)
        self.assertEqual(self.desk.benches_on(display), [self.home.bench])

    def test_rise_can_finish_when_the_other_sitter_cannot_redraw(self):
        self.desk.set_local_visits(True)
        guest = self.spawn_bench_guest()
        home = self.home
        area = home.rest_area()
        home.start_rest()
        home.advance_rest(.3, area)
        bench = home.bench
        guest.start_rest(bench)
        guest.advance_rest(.3, area)
        guest.redraw()
        home.start_rise()
        with patch.object(guest, "redraw", side_effect=RuntimeError("partner rig unavailable")):
            home.advance_rest(.3, area)
        self.assertEqual(home.mode, "walk")
        self.assertIsNone(home.bench)
        self.assertTrue(home.can_switch_role)
        self.assertEqual(list(bench.occupants.values()), [guest])
        self.assertTrue(guest.background_layer.isVisible())
        self.assertTrue(home.background_layer.isHidden())
        home.select_home_role(guest.rig.name)
        self.assertEqual(home.rig.name, guest.rig.name)
        self.assertFalse(bench.occupants)

    def test_shared_bench_composes_current_frames_once_per_clock_tick(self):
        """验证同一拍只合成一次，裁剪后的画面与逐人完整合成一致。"""
        self.desk.set_local_visits(True)
        guest = self.spawn_bench_guest()
        home = self.home
        area = home.rest_area()
        home.start_rest()
        bench = home.bench
        home.advance_rest(.3, area)
        guest.root.setX(bench.seat_x(-home.facing))
        guest.start_rest(bench)
        guest.advance_rest(.3, area)
        layer = home.background_layer
        home.timer.start()
        guest.timer.start()
        clock = home.timer._clock
        self.assertIs(guest.timer._clock, clock)

        def assert_composite(*sitters):
            self.assertEqual(list(bench.occupants.values()), list(sitters))
            expected = QImage(layer.source.size(), layer.source.format())
            expected.setDevicePixelRatio(layer.source.devicePixelRatio())
            expected.fill(Qt.transparent)
            with QPainter(expected) as painter:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.translate(-layer.pos())
                painter.drawImage(bench.rect, bench.image)
                for sitter in sitters:
                    painter.drawImage(sitter.pos(), sitter.frame)
            self.assertEqual(layer.source, expected)

        with patch.object(layer, "show_bench", wraps=layer.show_bench) as compose:
            before = [actor.frame.cacheKey() for actor in (home, guest)]
            clock._advance()
            compose.assert_called_once()
            for actor, previous in zip((home, guest), before):
                self.assertNotEqual(actor.frame.cacheKey(), previous)
            assert_composite(home, guest)

            # A visitor retrying on the GUI thread must still share this tick.
            compose.reset_mock()
            with patch.object(guest.timer, "_serial_until", float("inf")):
                clock._advance()
            compose.assert_called_once()
            assert_composite(home, guest)

            self.desk.end_local_visit(guest, immediate=True)
            assert_composite(home)
            compose.reset_mock()
            previous = home.frame.cacheKey()
            clock._advance()
            compose.assert_called_once()
            self.assertNotEqual(home.frame.cacheKey(), previous)
            assert_composite(home)

    def test_shared_bench_stays_in_one_layer_and_passes_to_remaining_sitter(self):
        """验证共坐角色层级相邻，首位角色离开后由另一位绘制板凳。"""
        self.desk.set_local_visits(True)
        walker, guest = self.spawn_bench_guest(), self.spawn_bench_guest()
        area = self.home.rest_area()
        self.home.start_rest()
        self.home.advance_rest(.3, area)
        self.home.redraw()
        order = [self.home, walker, guest]

        def raise_window(pet):
            """在测试层级列表中把指定角色移到最前面。"""
            order.remove(pet)
            order.append(pet)

        with patch.object(Amiya, "raise_", raise_window):
            guest.start_rest(self.home.bench)
            guest.advance_rest(.3, area)
            self.assertEqual(order, [walker, self.home, guest])
            for front in (False, True):
                if front:
                    walker.raise_()
                for sitter in (self.home, guest):
                    walker.root.setX(sitter.root.x())
                    walker.redraw()
                    self.assertEqual(order.index(walker), 2 if front else 0)
        guest.redraw()
        self.assertTrue(self.home.background_layer.isVisible())
        self.assertTrue(guest.background_layer is None or guest.background_layer.isHidden())
        self.home.start_rise()
        self.home.advance_rest(.3, area)
        self.assertEqual(list(guest.bench.occupants.values()), [guest])
        self.assertTrue(self.home.background_layer.isHidden())
        self.assertTrue(guest.background_layer.isVisible())
        self.assertTrue(guest.background_layer.windowFlags() & Qt.WindowTransparentForInput)

    def test_dismissed_sitter_stands_and_walks_to_edge_without_being_clipped(self):
        """验证坐着的访客被送走时先起身，再完整走向屏幕边缘。"""
        self.desk.set_local_visits(True)
        guest = self.spawn_bench_guest()
        # The default offscreen Qt display is narrow enough for the original
        # edge viewport to reach the middle. Use a wider desktop here.
        area = QRect(0, 0, 1920, 1080)
        guest.display = SimpleNamespace(availableGeometry=lambda: area)
        guest.root.setX(area.center().x() + 30)
        guest.start_rest()
        guest.advance_rest(.26, area)
        bench = guest.bench
        seated_x = guest.root.x()

        guest.sendHome.emit()
        guest.sendHome.emit()
        self.assertEqual(guest.mode, "rise")
        self.assertFalse(guest.acceptDrops())
        self.assertIn(guest, bench.occupants.values())
        self.assertEqual(guest.root.x(), seated_x)
        guest.advance_rest(.26, area)
        self.assertEqual(guest.mode, "exit")
        self.assertFalse(bench.occupants)
        for _ in range(5):
            # The Spine origin can be below the floor for an authored rig.
            # The viewport must follow the departing pet horizontally.
            self.assertGreaterEqual(guest.origin.x(), 0)
            self.assertLess(guest.origin.x(), guest.width())
            self.assertFalse(visible_region(guest.frame, guest.size()).isEmpty())
            previous_x = guest.root.x()
            guest.advance_crossing(.04)
            self.assertAlmostEqual(guest.root.x()-previous_x, guest.rig.walk_speed*.04)
        guest.root.setX(area.right() + 1 + guest.edge_span())
        guest.advance_crossing(.04)
        self.assertNotIn(guest, self.desk.local_guests)
        self.assertTrue(guest.isHidden())

    def test_available_guests_share_the_same_dance_clock(self):
        """验证可跳舞的访客随本机角色共享节拍时钟。"""
        self.desk.set_local_visits(True)
        # A wheelchair visitor follows the music seated and cannot perform the knee lifts.
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=("万顷", "缄默德克萨斯")):
            partner, other = self.spawn(), self.spawn()
        area = self.home.display.availableGeometry()
        center = area.center().x()
        for pet, x in ((self.home, center - 53), (partner, center + 53), (other, center + 215)):
            pet.root.setX(x)
        music = self.home.music = SimpleNamespace(stop_event=Event())
        self.home.dance_choice = "交替提膝"
        start = time.monotonic()
        for frame in range(80):
            now = start + frame * .04
            music.state = Rhythm(now, start, .5, True, .8, "轻快", "展开")
            for pet in (self.home, partner, other):
                self.desk.duet_tick(pet, .04, now, area)
        self.assertIs(self.desk.duet.guest, partner)
        for pet in (self.home, partner, other):
            self.assertEqual((pet.mode, pet.dance_move), ("dance", "交替提膝"))
            self.assertAlmostEqual(pet.dance_beats, self.desk.duet.beat)
        other.carry_files(True)
        self.assertEqual(other.mode, "walk")
        self.assertFalse(self.desk.duet_tick(other, .04, now, area))

    def pair_on_desktop(self, role="缄默德克萨斯"):
        """让指定来访角色与本机角色在同屏进入可互动距离。"""
        self.desk.set_local_visits(True)
        with patch("deskpet.network.roaming_ui.random.choice", side_effect=lambda values: role
                   if isinstance(values[0], str) else 1):
            guest = self.spawn()
        area = self.home.display.availableGeometry()
        self.home.root.setX(area.center().x()-40.)
        guest.root.setX(area.center().x()+45.)
        self.home.redraw()
        guest.redraw()
        return guest

    def test_context_menu_separates_single_and_group_operations(self):
        guest = self.pair_on_desktop("予愿安洁莉娜")
        layout = []

        class Menu(QMenu):
            def exec(self, pos):
                layout[:] = [(action.text(), action.isEnabled(), action.isSeparator())
                             for action in self.actions()]

        def inspect():
            with patch("pet.QMenu", Menu):
                self.home.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
            return [text for text, _, _ in layout]

        texts = inspect()
        self.assertNotIn("加入常驻队列", texts)
        solo, group = texts.index("单人操作"), texts.index("多人操作")
        self.assertFalse(layout[solo][1])
        self.assertFalse(layout[group][1])
        self.assertTrue(layout[group-1][2])
        self.assertLess(texts.index("单手招呼"), group)
        self.assertGreater(texts.index("一起坐安洁莉娜的魔法扫帚"), group)
        first_setting = texts.index("圆凳竞赛")
        self.assertEqual(texts[first_setting+1:first_setting+3], ["基建宿舍…", "设置"])
        if sys.platform == "win32":
            first_setting -= 1
            self.assertEqual(texts[first_setting], "动捕直播间…")
        self.assertTrue(layout[first_setting-1][2])
        guest.hide()
        self.assertNotIn("多人操作", inspect())

    def test_pair_actions_maintain_contact_and_return_to_walk(self):
        """验证双人接触动作保持锚点约束，完成后双方能继续走路。"""
        guest = self.pair_on_desktop()
        for mode in ("drag", "carry"):
            with self.subTest(mode=mode):
                center = self.home.display.availableGeometry().center().x()
                self.home.root.setX(center-40.)
                guest.root.setX(center+45.)
                self.assertTrue(self.desk.start_pair_contact(self.home, mode, guest))
                pair = self.desk.pair_contact
                checked = 0
                for _ in range(math.ceil((pair.travel_time+5.)/.04)):
                    self.desk.advance_pair_contact(guest, .04)
                    self.desk.advance_pair_contact(self.home, .04)
                    if self.desk.pair_contact is None:
                        break
                    if pair.elapsed is None or not pair.lift_time <= pair.elapsed < pair.lift_time+pair.travel_time:
                        continue
                    grip = pair.hand_driver() if mode == "drag" else pair.shoulder_driver()
                    self.assertLess((grip-pair.passenger_anchor()).manhattanLength(), 5.)
                    clearance = pair.ground_passenger(guest.angle)-guest.root.y()
                    if mode == "drag":
                        self.assertGreaterEqual(clearance, -.12*guest.rig.standing_height-1.)
                    else:
                        self.assertGreater(clearance, 10.)
                    checked += 1
                self.assertGreater(checked, 10)
                self.assertIsNone(self.desk.pair_contact)
                self.assertEqual((self.home.mode, guest.mode), ("walk", "walk"))

    def test_newsboy_hug_window_wraps_the_guest_without_covering_her_face(self):
        actor = self.home
        outfit = next(key for key, label in outfit_choices("阿米娅") if label == "报童")
        actor.switch_role("阿米娅", outfit)
        guest = self.pair_on_desktop("凯尔希")
        self.assertTrue(self.desk.run_policy("hug()", actor, guest))
        pair = self.desk.pair_contact
        self.assertIs(pair.pets[pair.front_index], guest)
        samples = 0
        for _ in range(200):
            self.desk.advance_pair_contact(actor, 1/30)
            if self.desk.pair_contact is None:
                break
            elapsed = pair.elapsed-pair.approach_time
            if pair.contact_start+.15 < elapsed < pair.contact_end-.15:
                overlay = pair.overlay
                self.assertTrue(overlay.isVisible())
                self.assertEqual(overlay.windowHandle().transientParent(), guest.windowHandle())
                ratio = overlay.frame.devicePixelRatio()
                mouth = guest.root+guest.basis().map(guest.rig.mouth())
                hand = world_anchor(actor, "hand", pair.hands[0][0])
                for point, visible in ((mouth, False), (hand, True)):
                    pixel = ((point-QPointF(overlay.pos()))*ratio).toPoint()
                    self.assertTrue(overlay.frame.rect().contains(pixel))
                    self.assertEqual(overlay.frame.pixelColor(pixel).alpha() > 0, visible)
                samples += 1
        self.assertGreater(samples, 12)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNone(pair.overlay)
        self.assertFalse(overlay.isVisible())

    def test_hand_run_and_broom_ride_are_playable_and_release_both_pets(self):
        actor = self.home
        guest = self.pair_on_desktop("予愿安洁莉娜")
        center = actor.display.availableGeometry().center().x()
        for action in ("hand_run", "broom_ride"):
            with self.subTest(action=action):
                actor.root.setX(center-40.)
                guest.root.setX(center+45.)
                self.assertTrue(self.desk.run_policy(f"{action}()", actor, guest))
                pair = self.desk.pair_contact
                samples = 0
                planted, airborne = 0, 0
                last_x = None
                cruise_steps = []
                for _ in range(840):
                    self.desk.advance_pair_contact(actor, .0125)
                    if self.desk.pair_contact is None:
                        break
                    t = pair.elapsed-pair.approach_time
                    if action == "hand_run" and .32 < t < .25+pair.duration:
                        a, b = (world_anchor(pet, "hand", hand) for pet, hand in zip(pair.pets, pair.hands))
                        self.assertLess((a-b).manhattanLength(), 7.)
                        samples += 1
                        running = t-.27
                        if pair.ramp < running < pair.duration-pair.ramp:
                            self.assertAlmostEqual(abs(actor.root.x()-guest.root.x()), pair.gap)
                            x = actor.root.x()
                            if last_x is not None:
                                cruise_steps.append(abs(x-last_x))
                            last_x = x
                            phase = abs(x-pair.stage)/pair.stride
                            lifts = [foot_sample(phase+.5*side, pair.stride, actor.rig.standing_height)[1]
                                     for side in (0, 1)]
                            soles = [actor.root+actor.basis().map(actor.rig.sole_point(side)) for side in (0, 1)]
                            for lift, sole in zip(lifts, soles):
                                if lift == 0.:
                                    self.assertAlmostEqual(sole.y(), pair.floor, delta=1.5)
                                    planted += 1
                            if min(lifts) > 2.:
                                self.assertTrue(all(sole.y() < pair.floor-1. for sole in soles))
                                airborne += 1
                    if action == "broom_ride" and .65 < t < .61+pair.flight_time:
                        self.assertIs(pair.pilot, guest)
                        self.assertLess(actor.root.y(), pair.floor-20.)
                        samples += 1
                self.assertGreater(samples, 6)
                if action == "hand_run":
                    self.assertGreater(planted, 6)
                    self.assertGreater(airborne, 1)
                    self.assertGreater(len(cruise_steps), 5)
                    self.assertLess(max(cruise_steps)-min(cruise_steps), .01)
                self.desk.advance_policy()
                self.assertEqual(self.desk.policy_status, "completed")
                self.assertEqual((actor.mode, guest.mode), ("walk", "walk"))

    def test_angelina_can_pilot_the_broom_alone_and_click_to_land(self):
        self.home.switch_role("予愿安洁莉娜")
        area = self.home.display.availableGeometry()
        cursor = QPoint(area.center().x()+130, area.top()+150)

        class BroomMenu(QMenu):
            def exec(self, pos):
                return next(action for action in self.actions() if action.text() == "骑魔法扫帚")

        with (patch("pet.QMenu", BroomMenu),
              patch("deskpet.animation.actions.broom_ride.left_button_pressed", return_value=False) as pressed,
              patch("deskpet.animation.actions.broom_ride.QCursor.pos", return_value=cursor)):
            self.home.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
            flight = self.desk.pair_contact
            self.assertTrue(flight.follow_cursor)
            self.assertEqual(flight.pets, (self.home,))
            self.assertTrue(self.home.windowFlags() & Qt.WindowTransparentForInput)
            self.assertTrue(self.home.input_region.isEmpty())
            self.assertFalse(self.settings.value("mousePassthrough", False, type=bool))
            self.assertEqual(self.desk.tray_land.text(), "扫帚降落")
            for _ in range(65):
                self.desk.advance_pair_contact(self.home, .025)
            self.assertLess(self.home.root.y(), flight.floor-60.)
            pressed.return_value = True
            self.desk.advance_pair_contact(self.home, .025)
            self.assertIsNotNone(flight.landing_from)
            self.assertEqual(self.home.mode, "pair")
            for _ in range(112):
                self.desk.advance_pair_contact(self.home, .025)
                self.assertIsNotNone(self.home.rig.broom_sprite(1.))
            self.assertEqual(self.home.mode, "walk")
            self.assertIsNone(self.home.broom_mirror)
            self.assertFalse(self.home.windowFlags() & Qt.WindowTransparentForInput)
            self.assertIsNone(self.desk.tray_land)

    def test_broom_renders_behind_each_nearby_operator_and_passes_clicks_through(self):
        actor = self.home
        angelina = self.pair_on_desktop("予愿安洁莉娜")
        guest = self.pair_on_desktop("缄默德克萨斯")
        angelina.rig.walk(True)
        angelina.rig.step(.18, 0, 0., 0., walk_broom=True)
        for facing in (-1, 1):
            with self.subTest(facing=facing):
                angelina.facing = facing
                angelina.redraw()
                layer = angelina.background_layer
                self.assertTrue(layer.isVisible())
                self.assertTrue(layer.windowFlags() & Qt.WindowTransparentForInput)
                source = visible_region(layer.source, layer.size()).translated(layer.pos())
                exposed = source - angelina.body_region.translated(angelina.pos())
                left = exposed.boundingRect()
                left.setRight(left.center().x())
                left_side = exposed.intersected(left)
                right_side = exposed - left_side
                # Cover two exposed parts with character silhouettes at two stacking positions.
                for blocking, side in zip((actor, guest), (left_side, right_side)):
                    self.assertFalse(side.isEmpty())
                    spot = side.begin().center()
                    self.assertFalse(angelina.input_contains(angelina.mapFromGlobal(spot)))
                    blocking.root += QPointF(spot)-world_anchor(blocking, "chest")
                    blocking.redraw()
                actor.raise_()
                layer.raise_()
                behind = visible_region(layer.composed_frame(), layer.size()).translated(layer.pos())
                for blocking in (actor, guest):
                    solid = blocking.body_region.translated(blocking.pos()) & source
                    self.assertFalse(solid.isEmpty())
                    self.assertFalse((solid - behind).isEmpty())

    def test_broom_crew_turns_as_one_and_lands_from_an_outside_click(self):
        actor, angelina = self.home, self.pair_on_desktop("予愿安洁莉娜")
        area = actor.display.availableGeometry()
        with (patch("deskpet.animation.actions.broom_ride.left_button_pressed", return_value=True) as pressed,
              patch("deskpet.animation.actions.broom_ride.QCursor.pos", return_value=QPoint(area.right(), 160)) as cursor):
            self.assertTrue(self.desk.start_broom_flight(actor, angelina))
            flight = self.desk.pair_contact
            self.assertTrue(all(p.windowFlags() & Qt.WindowTransparentForInput for p in flight.pets))
            for _ in range(88):
                self.desk.advance_pair_contact(actor, .025)
            self.assertIsNone(flight.landing_from)  # The click that opened the menu is still held.
            self.assertGreater(angelina.broom_mirror, .98)
            right = flight.position.x()

            pressed.return_value = False
            cursor.return_value = QPoint(area.left(), 200)
            mirrors = []
            separations = []
            for _ in range(20):
                self.desk.advance_pair_contact(actor, .025)
                self.assertEqual(actor.basis(), angelina.basis())
                inverse, invertible = angelina.basis().inverted()
                self.assertTrue(invertible)
                offset = inverse.map(world_anchor(actor, "hip")-world_anchor(angelina, "hip"))
                self.assertAlmostEqual(offset.x(), -flight.spacing, delta=.01)
                self.assertLessEqual(offset.y(), .08*angelina.rig.standing_height+.01)
                mirrors.append(angelina.broom_mirror)
                separations.append(angelina.root.x()-actor.root.x())
            self.assertLess(flight.position.x(), right-60.)
            self.assertTrue(any(abs(mirror) < .4 for mirror in mirrors))
            self.assertLess(mirrors[-1], -.98)
            self.assertGreater(separations[0], 0.)
            self.assertLess(separations[-1], 0.)

            pressed.return_value = True
            self.desk.advance_pair_contact(actor, .025)
            landing = QPointF(flight.landing_from)
            cursor.return_value = QPoint(area.right(), area.top())
            for _ in range(20):
                self.desk.advance_pair_contact(actor, .025)
            self.assertEqual(flight.position.x(), landing.x())
            self.assertGreater(flight.position.y(), landing.y())
            self.assertLess(flight.position.y(), flight.floor-10.)
            actor.set_mouse_passthrough(True)
            for _ in range(112):
                self.desk.advance_pair_contact(actor, .025)
            self.assertIsNone(self.desk.pair_contact)
            for pet in (actor, angelina):
                self.assertEqual(pet.mode, "walk")
                self.assertIsNone(pet.broom_mirror)
                self.assertFalse(pet.flight_passthrough)
                self.assertTrue(pet.windowFlags() & Qt.WindowTransparentForInput)
                self.assertAlmostEqual(pet.root.y(), flight.floor+pet.rig.support()[2], delta=.2)

    def test_mon3tr_drags_face_up_by_one_ankle_on_both_sides(self):
        """验证 Mon3tr 在两种朝向下都能被拖住一只脚踝，且脸朝上。"""
        actor, guest = self.home, self.pair_on_desktop("Mon3tr")
        center = actor.display.availableGeometry().center().x()
        for direction in (1, -1):
            with self.subTest(direction=direction):
                actor.root.setX(center-direction*40.)
                guest.root.setX(center+direction*45.)
                guest.facing = direction
                self.assertTrue(self.desk.start_pair_contact(actor, "drag", guest))
                pair = self.desk.pair_contact
                checked = 0
                with patch.object(actor.rig, "crouch", wraps=actor.rig.crouch) as crouch:
                    for _ in range(math.ceil((pair.travel_time+5.)/.04)):
                        self.desk.advance_pair_contact(actor, .04)
                        if self.desk.pair_contact is None:
                            break
                        if pair.elapsed is None or not pair.lift_time <= pair.elapsed < pair.lift_time+pair.travel_time:
                            continue
                        basis = guest.basis()
                        self.assertLess(basis.map(QPointF(1., 0.)).y(), -.9)
                        self.assertLessEqual(guest.y()+guest.body_region.boundingRect().bottom(), pair.area.bottom())
                        trunk = pair.drag_trunk(guest.silhouette())
                        torso_y = guest.root.y()+basis.map(trunk).boundingRect().bottom()
                        self.assertLessEqual(torso_y, pair.floor+.1)
                        hip = world_anchor(guest, "hip")
                        self.assertLess(pair.floor-hip.y(), .32*guest.rig.standing_height)
                        held = pair.passenger_anchor()
                        self.assertGreater(direction*(hip.x()-held.x()), 0.)
                        self.assertLess((held-pair.hand_driver()).manhattanLength(), 5.)
                        free = world_anchor(guest, "leg", 1-pair.leg)
                        self.assertGreater((free-held).manhattanLength(), .08*guest.rig.standing_height)
                        checked += 1
                self.assertLessEqual(max(call.args[0] for call in crouch.call_args_list), .09*pair.height)
                self.assertGreater(checked, 10)
                self.assertIsNone(self.desk.pair_contact)

    def test_held_drag_waits_for_menu_release_then_uses_grounded_rise(self):
        """验证持续拖行在用户松手前保持接触，结束时被拖者逐步起身。"""
        actor, guest = self.home, self.pair_on_desktop("Mon3tr")
        self.assertTrue(self.desk.run_policy("drag(hold=True)\nnod()", actor, guest))
        pair = self.desk.pair_contact
        for _ in range(math.ceil((pair.travel_time+3.)/.04)):
            self.desk.advance_pair_contact(actor, .04)
        self.assertIs(self.desk.pair_contact, pair)
        self.assertIsNone(pair.release_at)
        self.assertEqual(pair.phase, "hold")
        self.assertGreater(pair.elapsed, pair.lift_time+pair.travel_time)
        self.assertLess((pair.hand_driver()-pair.passenger_anchor()).manhattanLength(), 5.)

        class ReleaseMenu(QMenu):
            def exec(self, pos):
                """在测试菜单里选择主动结束拖行。"""
                return next(action for action in self.actions() if action.text() == "结束拖行")

        with patch("pet.QMenu", ReleaseMenu):
            guest.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(10, 10), QPoint(10, 10)))
        self.assertIs(self.desk.pair_contact, pair)
        self.assertIsNotNone(pair.release_at)
        self.assertEqual(pair.phase, "release")
        self.assertEqual(self.desk.policy_status, "running")
        rise_angles = []
        for _ in range(90):
            self.desk.advance_pair_contact(actor, .04)
            if pair.rise is not None and self.desk.pair_contact is not None:
                rise_angles.append(abs(guest.angle))
                if abs(guest.angle) > .18:
                    bottom = guest.root.y()+guest.basis().map(guest.silhouette()).boundingRect().bottom()
                    self.assertLessEqual(bottom, pair.floor+2.)
            if self.desk.pair_contact is None:
                break
        self.assertGreater(len(rise_angles), 10)
        self.assertGreater(rise_angles[0], rise_angles[-1])
        self.assertIsNone(self.desk.pair_contact)
        self.desk.advance_policy()
        self.assertEqual(self.desk.gesture_action.action, "nod")
        for _ in range(30):
            self.desk.advance_gesture(actor, .04)
        self.desk.advance_policy()
        self.assertEqual(self.desk.policy_status, "completed")
        self.assertEqual((actor.mode, guest.mode), ("walk", "walk"))

    def test_recovery_is_shared_by_drag_and_carry(self):
        """验证不同体型的拖行和肩扛共用起身流程，并恢复正确的鞋底高度。"""
        actor = self.home
        self.use_wide_display(actor)
        for role, size in (("缄默德克萨斯", 60), ("纯烬艾雅法拉", 80), ("Mon3tr", 100)):
            guest = self.pair_on_desktop(role)
            actor.set_character_size(size)
            guest.set_character_size(size)
            for action in ("drag", "carry"):
                with self.subTest(role=role, size=size, action=action):
                    center = actor.display.availableGeometry().center().x()
                    actor.root.setX(center-40.)
                    guest.root.setX(center+45.)
                    self.assertTrue(self.desk.start_pair_contact(actor, action, guest))
                    pair = self.desk.pair_contact
                    sampled = []
                    for _ in range(math.ceil((pair.travel_time+5.)/.04)):
                        self.desk.advance_pair_contact(actor, .04)
                        if pair.rise is not None and self.desk.pair_contact is not None:
                            sampled.append((pair.rise.elapsed, guest.angle, guest.root.y()))
                        if self.desk.pair_contact is None:
                            break
                    self.assertGreater(len(sampled), 10)
                    self.assertAlmostEqual(sampled[-1][1], 0., delta=.07)
                    self.assertLess(abs(sampled[-1][2]-(pair.floor+guest.rig.support()[2])), 3.)
                    self.assertEqual((actor.mode, guest.mode), ("walk", "walk"))

    def test_transport_keeps_the_rotated_passenger_visible_above_the_floor(self):
        """验证两种搬运的窗口保留横躺乘员，并在起身后恢复走路视口。"""
        actor = self.home
        area = self.use_wide_display(actor)
        guest = self.pair_on_desktop("大肥鱼")
        actor.set_character_size(100)
        guest.set_character_size(100)
        for action in ("drag", "carry"):
            with self.subTest(action=action):
                actor.root.setX(area.center().x()-45.)
                guest.root.setX(area.center().x()+45.)
                self.assertTrue(self.desk.start_pair_contact(actor, action, guest))
                pair = self.desk.pair_contact
                for _ in range(math.ceil((pair.travel_time+5.)/.04)):
                    self.desk.advance_pair_contact(actor, .04)
                    if pair.elapsed is not None and pair.elapsed >= pair.lift_time+pair.travel_time*.48:
                        break
                self.assertIs(self.desk.pair_contact, pair)
                self.assertGreater(abs(guest.angle), 1.)
                body = guest.basis().map(guest.silhouette()).translated(guest.root.toPoint())
                above_floor = QRect(area.left(), area.top(), area.width(), pair.floor+1-area.top())
                body = body.intersected(above_floor)
                self.assertFalse(body.isEmpty())
                missing = body - QRegion(guest.geometry())
                visible = visible_region(guest.frame, guest.size()).translated(guest.pos())

                for _ in range(math.ceil((pair.travel_time+3.)/.04)):
                    self.desk.advance_pair_contact(actor, .04)
                    if self.desk.pair_contact is None:
                        break
                self.assertIsNone(self.desk.pair_contact)
                self.assertEqual((actor.mode, guest.mode), ("walk", "walk"))
                self.assertEqual((guest.width(), guest.height()), guest.viewport_size(area))
                self.assertTrue(missing.isEmpty(), missing.boundingRect())
                self.assertTrue(visible.boundingRect().adjusted(-2, -2, 2, 2).contains(body.boundingRect()))

    def test_menu_starts_pair_and_mouse_grab_releases_other_pet(self):
        """验证右键能启动双人动作，抓起一人会及时释放另一人。"""
        guest = self.pair_on_desktop()
        actor = self.home

        class CarryMenu(QMenu):
            def exec(self, pos):
                """在模拟菜单中选中扛起缄默德克萨斯的动作。"""
                return next(action for action in self.actions() if action.text() == "把缄默德克萨斯扛上肩")

        with patch("pet.QMenu", CarryMenu):
            actor.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(10, 10), QPoint(10, 10)))
        pair = self.desk.pair_contact
        self.assertIsNotNone(pair)
        for _ in range(150):
            self.desk.advance_pair_contact(actor, .04)
            if pair.elapsed is not None and pair.elapsed >= pair.lift_time:
                break
        self.assertTrue(guest.mode == "pair" and abs(guest.angle) > 1.)
        global_pos = world_anchor(actor, "chest")
        local = global_pos-QPointF(actor.pos())
        actor.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, local, global_pos,
                                         Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.assertIsNone(self.desk.pair_contact)
        self.assertEqual((actor.mode, guest.mode), ("held", "fall"))
        self.assertEqual(self.desk.policy_status, "interrupted")
        self.assertFalse(pair.overlay.isVisible())
        actor.cancel_pointer_interaction()

    def test_carrying_mon3tr_resumes_both_pets_after_overlay_deletion(self):
        """验证扛起 Mon3tr 结束并销毁覆盖层后，两名角色都能走路。"""
        actor, guest = self.home, self.pair_on_desktop("Mon3tr")

        class CarryMenu(QMenu):
            def exec(self, pos):
                """在模拟菜单中选中扛起 Mon3tr 的动作。"""
                return next(action for action in self.actions() if action.text() == "把Mon3tr扛上肩")

        with patch("pet.QMenu", CarryMenu):
            actor.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(10, 10), QPoint(10, 10)))
        pair = self.desk.pair_contact
        for _ in range(190):
            self.desk.advance_pair_contact(actor, .04)
            if self.desk.pair_contact is None:
                break
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNotNone(pair.overlay)
        self.assertFalse(pair.overlay.frame.isNull())
        QCoreApplication.sendPostedEvents(pair.overlay, QEvent.DeferredDelete)
        self.desk.advance_policy()
        self.assertEqual(self.desk.policy_status, "completed")
        self.assertEqual((actor.mode, guest.mode), ("walk", "walk"))

        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            for pet in (actor, guest):
                start_x = pet.root.x()
                pet.last_time -= .04
                pet.tick()
                self.assertNotEqual(pet.root.x(), start_x)

    def test_policy_file_menu_runs_example_with_and_without_a_partner(self):
        """验证策略文件可从菜单执行，并根据是否有伙伴选择动作。"""
        actor = self.home
        path = Path(__file__).resolve().parents[1] / "docs/examples/interaction.policy"
        for partner in (None, self.pair_on_desktop()):
            with self.subTest(partner=bool(partner)):
                if partner is None:
                    # Hide the visitor in this branch, while keeping its fixture for the next run.
                    guest, = self.desk.local_guests
                    guest.hide()
                else:
                    partner.show()
                with patch("deskpet.network.roaming_ui.QFileDialog.getOpenFileName", return_value=(str(path), "")) as dialog:
                    self.desk.open_policy(actor, partner)
                    self.assertIn("*.policy", dialog.call_args.args[-1])
                actions = []
                for _ in range(200):
                    current = self.desk.gesture_action or self.desk.pair_contact
                    if current is not None:
                        if not actions or current is not actions[-1]:
                            actions.append(current)
                        if current is self.desk.gesture_action:
                            self.desk.advance_gesture(actor, .04)
                        else:
                            self.desk.advance_pair_contact(actor, .04)
                    if self.desk.policy_runner is None:
                        break
                    self.desk.policy_clock -= .04
                    self.desk.advance_policy()
                self.assertEqual(self.desk.policy_status, "completed")
                self.assertEqual(actions[0].action, "wave")
                self.assertEqual(len(actions), 2)
                if partner is None:
                    self.assertEqual(actions[1].action, "nod")
                else:
                    self.assertIs(actions[1].passenger, partner)

    def test_prop_menu_draws_the_held_sprite_and_removes_it_on_interrupt(self):
        from deskpet.animation.interaction_props import INTERACTION_PROPS

        actor = self.home
        for key, prop in INTERACTION_PROPS.items():
            with self.subTest(item=key):
                class ItemMenu(QMenu):
                    def exec(self, pos):
                        return next(action for action in self.actions() if action.text() == prop.label)

                with patch("pet.QMenu", ItemMenu):
                    actor.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
                action = self.desk.gesture_action
                self.assertIs(action.prop, prop)
                self.desk.advance_gesture(actor, action.duration*.54)
                composed = actor.frame.copy()
                with patch.object(action, "paint_item", return_value=QRectF()):
                    actor.redraw()
                self.assertNotEqual(composed, actor.frame)
                self.desk.interrupt_actions(actor)
                self.assertIsNone(self.desk.gesture_action)
                self.assertEqual(self.desk.policy_status, "interrupted")
                self.assertFalse(actor.rig.carrying)

    def test_can_start_checks_carry_space_without_starting_the_action(self):
        """验证判断扛起需要的空间时不会提前开始该动作。"""
        actor, partner = self.home, self.pair_on_desktop()
        roles = {"self": actor, "partner": partner}
        program = validate_policy({
            "op": "if", "condition": {"op": "can_start", "action": {"op": "carry"}},
            "then": {"op": "carry"}, "else": {"op": "nod"},
        })
        condition = program["condition"]
        self.assertTrue(self.desk.check_policy_condition(condition, roles))
        self.assertIsNone(self.desk.pair_contact)
        self.assertEqual((actor.mode, partner.mode), ("walk", "walk"))

        edge = actor.display.availableGeometry().left()
        height = actor.rig.standing_height
        actor.root.setX(edge+.24*height)
        partner.root.setX(edge+.58*height)
        self.assertIs(self.desk.nearby_contact_partner(actor, partner), partner)
        self.assertFalse(self.desk.check_policy_condition(condition, roles))
        self.assertTrue(self.desk.run_policy(program, actor, partner))
        self.assertIsNone(self.desk.pair_contact)
        self.assertEqual(self.desk.gesture_action.action, "nod")

    def test_attempt_checks_space_once_and_does_not_fall_back_after_a_grab(self):
        """验证尝试动作只在启动时检查空间，被鼠标中断后不会再执行备用动作。"""
        actor, partner = self.home, self.pair_on_desktop()
        program = "attempt(carry(), otherwise=nod())"
        prepare = self.desk._prepare_pair_contact
        with patch.object(self.desk, "_prepare_pair_contact", wraps=prepare) as called:
            self.assertTrue(self.desk.run_policy(program, actor, partner))
            called.assert_called_once_with(actor, "carry", partner)
            self.assertIs(self.desk.pair_contact.passenger, partner)
            self.desk.interrupt_actions(actor)
            self.desk.advance_policy()
            self.assertEqual(self.desk.policy_status, "interrupted")
            self.assertIsNone(self.desk.gesture_action)

            called.reset_mock()
            edge = actor.display.availableGeometry().left()
            height = actor.rig.standing_height
            actor.root.setX(edge+.24*height)
            partner.root.setX(edge+.58*height)
            self.assertTrue(self.desk.run_policy(program, actor, partner))
            called.assert_called_once_with(actor, "carry", partner)
            self.assertIsNone(self.desk.pair_contact)
            self.assertEqual(self.desk.gesture_action.action, "nod")

    def test_pickup_policy_waits_for_the_actual_grasp(self):
        """验证拾取策略在角色实际握住文件后才推进后续动作。"""
        actor = self.home
        path = self.folder / "道具.txt"
        path.write_text("held", encoding="utf-8")
        files = self.desk.files
        self.assertTrue(files.drop(actor, [path]))
        files.drop_from_hand(actor)
        packet = files.fallen_packets[actor]
        roles = {"self": actor}
        pickup_ready = {"op": "can_start", "action": {"op": "pickup", "actor": "self"}}
        actor.mode = "hover"
        self.assertTrue(self.desk.check_policy_condition({"op": "has_fallen_item", "actor": "self"}, roles))
        self.assertFalse(self.desk.check_policy_condition(pickup_ready, roles))
        actor.mode = "walk"
        self.assertTrue(self.desk.check_policy_condition(pickup_ready, roles))
        self.assertTrue(self.desk.run_policy({"op": "pickup"}, actor))
        self.assertEqual(self.desk.policy_status, "running")
        area = actor.display.availableGeometry()
        for _ in range(240):
            if actor not in files.fallen_packets:
                break
            packet.advance(.025)
            files.recover_packet(actor, .025, area)
            self.desk.advance_policy()
        self.assertTrue(packet.picked_up)
        self.assertTrue(actor.rig.carrying)
        self.assertEqual(self.desk.policy_status, "completed")
