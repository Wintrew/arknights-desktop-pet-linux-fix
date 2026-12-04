"""Exercise the desktop and visit protocol over isolated loopback sockets."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QSettings
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWidgets import QApplication

from deskpet.network.lan import Roaming
from deskpet.animation.music import Rhythm
from pet import Amiya, display_neighbor
from deskpet.network.roaming_ui import RoamingDesktop


class RoamingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.desks = []
        for i in range(3):
            settings = QSettings(str(Path(tmp.name) / f"{i}.ini"), QSettings.IniFormat)
            with patch("pet.QSettings", return_value=settings):
                home = Amiya()
                desk = RoamingDesktop(home, identity_directory=Path(tmp.name) / f"identity-{i}")
            self.addCleanup(desk.close)
            self.desks.append(desk)
            home.show()
            home.timer.stop()
            self.assertFalse(desk.net.identity)
            self.assertFalse(desk.tray.icon().isNull())
            desk.net.local_networks = lambda: []
            desk.net.start(QHostAddress.LocalHost, 0)
        self.owner, self.host, self.third = self.desks

    def discover_mesh(self):
        for desk in self.desks:
            for other in self.desks:
                if desk != other:
                    desk.net.announce(QHostAddress.LocalHost, other.net.udp.localPort())
        self.until(lambda: all(len(d.net.peers) == 2 for d in self.desks))

    def until(self, condition):
        deadline = time.monotonic() + 4
        while not condition():
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail("Visit did not reach the expected state")
            time.sleep(.002)

    def walk_to_wall(self, pet):
        if pet.mode == "enter":
            self.finish_walk(pet)
        while neighbor := display_neighbor(pet.display, 1):
            pet.display = neighbor
        screen = pet.display.availableGeometry()
        pet.root.setX(screen.right()-60)
        pet.facing = 1
        with patch.object(pet, "update_hover"):
            pet.tick()

    def finish_walk(self, pet):
        for _ in range(600):
            if pet.mode == "walk" or pet.isHidden():
                return
            pet.advance_crossing(.04)
        self.fail("Edge animation did not finish")

    def choose(self, desk):
        return patch("deskpet.network.lan.random.choice", return_value=desk.net.identity)

    def visit(self):
        with self.choose(self.host), patch("deskpet.network.lan.random.random", return_value=.249):
            self.walk_to_wall(self.owner.home)
            self.until(lambda: len(self.host.guests) == 1)
        return next(iter(self.host.guests.values()))

    def test_guest_removed_from_roster_stays_on_older_host(self):
        self.discover_mesh()
        self.owner.net.begin_visit(self.host.net.identity, dict(role="克丽斯腾", size=100, direction=1))
        self.until(lambda: self.owner.net.pending is None)
        self.assertIsNone(self.owner.net.active)
        self.assertFalse(self.host.guests)
        self.assertTrue(self.owner.home.isVisible())

    def test_tray_window_seating_switch_applies_to_arriving_guests(self):
        self.host.tray_actions()
        groups = {a.text(): a for a in self.host.tray_menu.actions()}
        self.assertEqual(set(groups), {"召回我的桌宠", "设置", "退出桌宠"})
        self.assertEqual({text for text, action in groups.items() if action.menu()}, {"设置"})
        toggle = next(a for a in groups["设置"].menu().actions() if a.text() == "允许坐上窗沿")
        self.assertTrue(toggle.isChecked())
        toggle.trigger()
        self.discover_mesh()
        visitor = self.visit()
        self.assertFalse(visitor.window_seating_enabled)
        self.assertTrue(self.owner.home.window_seating_enabled)
        self.host.tray_actions()
        toggle = next(a for a in groups["设置"].menu().actions() if a.text() == "允许坐上窗沿")
        self.assertFalse(toggle.isChecked())
        toggle.trigger()
        self.assertTrue(visitor.window_seating_enabled)

    def test_recall_a_dancing_visitor_over_the_visit_connection(self):
        self.discover_mesh()
        guest = self.visit()
        guest.timer.stop()
        self.finish_walk(guest)
        home = self.host.home
        # The receiver has two adjacent displays. The visitor arrived on the
        # left while the local pet is dancing on the right.
        displays = []
        for x in (-800, 0):
            display = Mock()
            display.geometry.return_value = display.availableGeometry.return_value = QRect(x, 0, 800, 600)
            display.virtualSiblings.return_value = displays
            displays.append(display)
        guest.display, home.display = displays
        guest.root.setX(-230.)
        home.root.setX(380.)
        home.dance_choice = "交替提膝"
        music = SimpleNamespace(stop_event=Event(), error="")
        home.music = music
        start = time.monotonic()
        crossed = False
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)), \
             patch("pet.time.monotonic") as clock:
            for frame in range(1800):
                now = start + frame/50
                music.state = Rhythm(now, start, .5, True, .8, "激昂", "展开")
                clock.return_value = now
                home.tick()
                guest.tick()
                crossed |= guest.mode == "cross"
                if home.mode == guest.mode == "dance" and guest.dance_move == "交替提膝":
                    break
            else:
                self.fail("A network visitor did not join the host's dance")
            self.assertAlmostEqual(home.dance_beats, guest.dance_beats, delta=.05)
        self.assertTrue(crossed)
        self.assertIs(guest.display, home.display)
        self.assertIsNone(guest.music)
        self.owner.net.recall()
        self.until(lambda: not self.host.guests and self.owner.net.active is None)
        self.assertTrue(self.owner.home.isVisible())
        self.assertIs(home.music, music)
        self.assertFalse(music.stop_event.is_set())

    def test_tray_recovers_a_hidden_local_pet_without_a_visit(self):
        home = self.owner.home
        home.hide()
        self.owner.tray_actions()
        self.assertTrue(self.owner.tray_recall.isEnabled())
        self.owner.tray_recall.trigger()
        self.assertTrue(home.isVisible())
        self.assertTrue(home.timer.isActive())
        self.assertEqual(home.mode, "walk")
        self.assertTrue(home.display.availableGeometry().intersects(home.frameGeometry()))

    def test_wall_rename_hop_and_tray_recall(self):
        self.discover_mesh()
        with patch("deskpet.network.lan.random.random", return_value=.25):
            self.walk_to_wall(self.owner.home)
            self.assertIsNone(self.owner.net.pending)
        self.owner.home.switch_role("缪尔赛思")
        self.owner.home.set_character_size(80)
        self.owner.net.rename("博士")
        visitor = self.visit()
        self.assertEqual(self.owner.home.mode, "exit")
        self.assertEqual(visitor.mode, "enter")
        self.finish_walk(self.owner.home)
        self.assertTrue(self.owner.home.isHidden())
        self.assertTrue(self.host.home.isVisible() and visitor.isVisible())
        self.assertEqual((visitor.rig.name, visitor.size_percent, visitor.owner), ("缪尔赛思", 80, "博士"))
        self.assertFalse(visitor.name_rect.isEmpty())
        with patch("deskpet.network.roaming_ui.QInputDialog.getText", return_value=("小兔", True)):
            self.owner.edit_name()
        self.until(lambda: visitor.owner == "小兔")
        with self.choose(self.third), patch("deskpet.network.lan.random.random", return_value=.1):
            self.walk_to_wall(visitor)
            self.until(lambda: self.third.guests and not self.host.guests)
        self.owner.tray_actions()
        recall = next(a for a in self.owner.tray_menu.actions() if a.text() == "召回我的桌宠")
        self.assertTrue(recall.isEnabled())
        recall.trigger()
        self.until(lambda: self.owner.home.isVisible() and not self.third.guests)

    def test_walk_out_and_in_share_pose_and_edge_offset(self):
        self.discover_mesh()
        home = self.owner.home
        self.owner.net.rename("来访者")
        home.rig.set_walk_phase(.45)
        visitor = self.visit()
        home.timer.stop()
        visitor.timer.stop()
        self.assertEqual((home.mode, visitor.mode), ("exit", "enter"))
        left = visitor.display.availableGeometry().left()
        right = home.display.availableGeometry().right()+1
        # The network and GUI may run one tick between the two events.
        self.assertAlmostEqual(home.root.x()-right, visitor.root.x()-left, delta=8.)
        self.assertAlmostEqual(home.rig.walk_phase(), visitor.rig.walk_phase(), delta=.08)
        for _ in range(25):
            home.advance_crossing(.02)
            visitor.advance_crossing(.02)
        self.assertAlmostEqual(home.root.x()-right, visitor.root.x()-left, delta=8.)
        self.assertTrue(home.isVisible())
        self.finish_walk(home)
        self.finish_walk(visitor)
        self.assertTrue(home.isHidden() and visitor.isVisible())
        self.assertEqual(visitor.mode, "walk")

    def test_shared_bench_arrival_expiry_and_recall(self):
        self.discover_mesh()
        home = self.host.home
        home.next_rest = 0
        with patch.object(home, "update_hover"):
            home.tick()
        self.assertEqual(home.mode, "rest")
        self.assertIsNotNone(home.rest_until)
        guest = self.visit()
        self.finish_walk(guest)
        guest.timer.stop()
        bench = home.bench
        seat = bench.seat_x(-home.facing)
        guest.root.setX(seat-5)
        with patch.object(guest, "update_hover"):
            for _ in range(10):
                guest.last_time -= .04
                guest.tick()
                if guest.mode == "rest":
                    break
        self.assertIs(guest.bench, bench)
        self.assertIsNone(bench.vacancy())
        self.assertEqual(guest.facing, -home.facing)
        self.assertGreater((guest.rest_x-home.rest_x)*guest.facing, 0)
        self.assertTrue(59 < guest.rest_until-time.monotonic() <= 300)
        self.assertIsNone(self.host.nearest_seat(self.third.home, home.rest_area()))
        for _ in range(8):
            guest.advance_rest(.04, home.rest_area())
        guest.rest_until = time.monotonic()-1
        guest.tick()
        self.assertEqual(guest.mode, "rise")
        guest.advance_rest(.30, home.rest_area())
        self.assertEqual(guest.mode, "walk")
        self.assertIsNone(guest.bench)
        self.assertEqual(bench.vacancy(), -home.facing)
        guest.start_rest(bench)
        self.owner.net.recall()
        self.until(lambda: not self.host.guests)
        self.assertEqual(list(bench.occupants.values()), [home])

    def test_four_visitor_reservations_then_reuse(self):
        host = self.host.net
        visitors = [Roaming(str(i)) for i in range(5)]
        offer = dict(role="阿米娅", size=60, direction=1)
        for visitor in visitors:
            self.addCleanup(visitor.stop)
            visitor.local_networks = lambda: []
            visitor.start(QHostAddress.LocalHost, 0)
            host.announce(QHostAddress.LocalHost, visitor.udp.localPort())
            self.until(lambda: host.identity in visitor.peers)
        for visitor in visitors:
            visitor.begin_visit(host.identity, offer)
        self.until(lambda: len(self.host.guests) == 4 and all(v.pending is None for v in visitors))
        refused, = [v for v in visitors if v.active is None]
        next(v for v in visitors if v.active).recall()
        self.until(lambda: len(self.host.guests) == 3)
        refused.begin_visit(host.identity, offer)
        self.until(lambda: len(self.host.guests) == 4 and refused.active)

    def test_one_way_discovery_unicast_and_reciprocal_visits(self):
        mac, windows = self.owner, self.host
        self.third.net.stop()
        # Only Windows' broadcast reaches the Mac. Its unicast answer lets
        # Windows discover it even without the reciprocal broadcast.
        windows.net.announce(QHostAddress.LocalHost, mac.net.udp.localPort())
        self.until(lambda: mac.net.identity in windows.net.peers and windows.net.identity in mac.net.peers)
        # Now remove even the Windows -> Mac discovery and listening paths.
        # The Mac can still connect to Windows to offer its own screen.
        windows.net.peers.clear()
        mac.net.server.close()
        mac.net.pulse()
        self.until(lambda: mac.net.identity in windows.net.invited)
        with patch("deskpet.network.lan.random.random", return_value=0.):
            with self.choose(windows):
                self.walk_to_wall(mac.home)
                self.until(lambda: len(windows.guests) == 1)
            with self.choose(mac):
                self.walk_to_wall(windows.home)
                self.until(lambda: len(mac.guests) == 1)
        self.finish_walk(mac.home)
        self.finish_walk(windows.home)
        self.assertTrue(mac.home.isHidden() and windows.home.isHidden())
        self.assertEqual(windows.net.active.peer, mac.net.identity)
        self.assertTrue(windows.net.active.standby)
        windows.net.recall()
        self.until(lambda: not mac.guests and windows.home.isVisible())
        self.assertTrue(mac.home.isHidden() and windows.guests)
        mac.net.recall()
        self.until(lambda: not windows.guests and mac.home.isVisible())

    def test_idle_invites_do_not_create_visitors(self):
        self.discover_mesh()
        self.owner.net.pulse()
        self.until(lambda: any(d.net.invited for d in (self.host, self.third)))
        for d in self.desks:
            self.assertFalse(d.guests)
            self.assertIsNone(d.net.active)
        self.owner.set_enabled(False)
        self.until(lambda: all(not d.net.invited for d in (self.host, self.third)))

    def test_disconnect_disable_and_canceled_handoff(self):
        self.discover_mesh()
        self.visit()
        link = next(iter(self.host.guests))
        link.deadline = 0.
        self.host.net.pulse()
        self.until(lambda: self.owner.net.active is None and self.owner.home.mode == "walk" and not self.host.guests)
        self.visit()
        self.host.set_enabled(False)
        self.until(lambda: self.owner.net.active is None and self.owner.home.mode == "walk" and not self.host.guests)
        with self.choose(self.third), patch("deskpet.network.lan.random.random", return_value=0.):
            self.walk_to_wall(self.owner.home)
            self.assertIsNotNone(self.owner.net.pending)
            self.owner.cancel_departure()
        self.app.processEvents()
        self.assertTrue(self.owner.home.isVisible())
        self.assertIsNone(self.owner.net.pending)
        self.assertFalse(self.third.guests)
