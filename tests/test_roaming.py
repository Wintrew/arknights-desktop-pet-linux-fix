"""Exercise the desktop and visit protocol over isolated loopback sockets."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QSettings
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWidgets import QApplication, QMenu

from deskpet.network.lan import Roaming
from deskpet.animation.music import Rhythm
from deskpet.animation.outfits import saved_outfit
from deskpet.animation.rig import CHEST
from deskpet.desktop.screen_edges import LEFT, UP, DOWN, along, edge_distance
from pet import Amiya, display_neighbor
from deskpet.network.roaming_ui import RoamingDesktop


class RoamingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建局域网串门测试使用的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        """在环回地址建立三个拥有独立身份的测试桌面。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        visitor_settings = QSettings(str(Path(tmp.name) / "visitors.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=visitor_settings))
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
        """在测试桌面之间显式发送发现消息，等待各端互相可见。"""
        for desk in self.desks:
            for other in self.desks:
                if desk != other:
                    desk.net.announce(QHostAddress.LocalHost, other.net.udp.localPort())
        self.until(lambda: all(len(d.net.peers) == 2 for d in self.desks))

    def until(self, condition):
        """处理 Qt 事件直到串门条件成立，或报告等待超时。"""
        deadline = time.monotonic() + 4
        while not condition():
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail("Visit did not reach the expected state")
            time.sleep(.002)

    def walk_to_wall(self, pet):
        """将角色移到最外层屏幕的右边缘并触发走到墙边的一帧。"""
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
        """推进边缘入场或离场动画，直到角色恢复走路或隐藏。"""
        for _ in range(600):
            if pet.mode == "walk" or pet.isHidden():
                return
            pet.advance_crossing(.04)
        self.fail("Edge animation did not finish")

    def choose(self, desk):
        """返回固定随机串门目标为指定桌面的替换器。"""
        return patch("deskpet.network.lan.random.choice", return_value=desk.net.identity)

    def visit(self):
        """触发本机角色以符合概率的方式到访宿主，并返回创建的访客。"""
        with self.choose(self.host), patch("deskpet.network.lan.random.random", return_value=.249):
            self.walk_to_wall(self.owner.home)
            self.until(lambda: len(self.host.guests) == 1)
        return next(iter(self.host.guests.values()))

    def test_guest_removed_from_roster_stays_on_older_host(self):
        """验证使用已移除干员发起访问时，角色继续显示在本机桌面。"""
        self.discover_mesh()
        self.owner.net.begin_visit(self.host.net.identity, dict(role="克丽斯腾", size=100, direction=1))
        self.until(lambda: self.owner.net.pending is None)
        self.assertIsNone(self.owner.net.active)
        self.assertFalse(self.host.guests)
        self.assertTrue(self.owner.home.isVisible())

    def test_tray_window_seating_switch_applies_to_arriving_guests(self):
        """验证托盘修改的窗沿开关也作用于随后到访的角色。"""
        groups = {a.text(): a for a in self.host.tray_menu.actions()}
        expected = {"召回我的桌宠", "鼠标穿透", "圆凳竞赛", "设置", "退出桌宠"}
        if sys.platform == "win32":
            expected.add("动捕直播间…")
            with patch("deskpet.mocap.studio.Studio") as studio:
                groups["动捕直播间…"].trigger()
                groups["动捕直播间…"].trigger()
                studio.assert_called_once_with(self.host.home)
                self.assertEqual(studio.return_value.showNormal.call_count, 2)
        self.assertEqual(set(groups), expected)
        self.assertIsNone(groups["设置"].menu())
        groups["设置"].trigger()
        dialog = self.host.home.settings_dialog
        self.assertIs(dialog, self.host.home.show_settings())
        toggle = dialog.seating
        self.assertTrue(toggle.isChecked())
        toggle.click()
        self.discover_mesh()
        visitor = self.visit()
        self.assertFalse(visitor.window_seating_enabled)
        self.assertTrue(self.owner.home.window_seating_enabled)
        groups["鼠标穿透"].trigger()
        self.assertTrue(visitor.mouse_passthrough)
        self.assertFalse(self.owner.home.mouse_passthrough)
        groups["鼠标穿透"].trigger()
        self.assertFalse(visitor.mouse_passthrough)
        groups["设置"].trigger()
        dialog = self.host.home.settings_dialog
        self.assertIs(dialog, self.host.home.show_settings())
        toggle = dialog.seating
        self.assertFalse(toggle.isChecked())
        toggle.click()
        self.assertTrue(visitor.window_seating_enabled)

    def test_settings_network_switch_updates_embedded_trust_and_handles_failure(self):
        """关闭穿屏仍可管理信任，启动失败时还原开关，重启后显示相同身份。"""
        desk = self.host
        peer = self.owner.net.identity
        local = desk.net.identity
        desk.files.trust.grant(peer, "同伴")
        dialog = desk.home.show_settings()
        dialog.tabs.setCurrentIndex(1)
        self.assertIs(dialog.trust.window(), dialog)
        self.assertEqual(dialog.trust.devices.count(), 1)
        self.assertIn(local, dialog.trust.identity.text())
        dialog.network.click()
        self.assertFalse(desk.net.identity)
        self.assertFalse(dialog.trust.add.isEnabled())
        self.assertEqual(dialog.trust.devices.count(), 1)
        with (patch.object(desk.net, "start", side_effect=OSError("占用")),
              patch("deskpet.network.roaming_ui.QMessageBox.warning") as warning):
            dialog.network.click()
            warning.assert_called_once()
            self.assertFalse(dialog.network.isChecked())
        start = desk.net.start
        with patch.object(desk.net, "start", side_effect=lambda: start(QHostAddress.LocalHost, 0)):
            dialog.network.click()
        self.assertTrue(dialog.network.isChecked())
        self.assertIn(local, dialog.trust.identity.text())
        self.assertTrue(desk.settings.value("lan/enabled", type=bool))
        dialog.name.setText("新名字")
        dialog.close()
        self.assertEqual(desk.net.name, "新名字")

    def test_recall_a_dancing_visitor_over_the_visit_connection(self):
        """验证可以通过串门连接召回正在跳舞的访客。"""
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
        """验证没有当前串门时，托盘召回仍能恢复隐藏的本机角色。"""
        home = self.owner.home
        home.hide()
        self.assertTrue(self.owner.tray_recall.isEnabled())
        self.owner.tray_recall.trigger()
        self.assertTrue(home.isVisible())
        self.assertTrue(home.timer.isActive())
        self.assertEqual(home.mode, "walk")
        self.assertTrue(home.display.availableGeometry().intersects(home.frameGeometry()))

    def test_visit_preserves_the_selected_outfit(self):
        """局域网访客保持主人选定的服装，不改动本机角色。"""
        self.discover_mesh()
        outfit = "build_char_002_amiya_winter#1"
        self.host.visit_blocks.set_blocked("阿米娅", True)
        self.owner.home.switch_role("阿米娅", outfit)
        visitor = self.visit()
        self.assertEqual(visitor.rig.outfit, outfit)
        self.assertEqual(self.host.home.rig.outfit, "")

    def test_guest_menu_previews_an_outfit_locally_then_adds_a_resident(self):
        """临时换肤只影响来访窗口，好友召回后仍穿来访时的服装。"""
        source, preview = "build_char_002_amiya_winter#1", "build_char_002_amiya_epoque#4"
        owner, home = self.owner.home, self.host.home
        owner.select_home_role("阿米娅", source)
        home.select_home_role("万顷")
        self.discover_mesh()
        guest = self.visit()
        guest.timer.stop()
        self.finish_walk(guest)
        self.finish_walk(owner)
        active, incoming = self.owner.net.active, guest.visit_link
        self.assertEqual(guest.rig.outfit, source)

        def settings(pet):
            return {key: pet.settings.value(key) for key in pet.settings.allKeys()}

        def select(label, outfit=None):
            class GuestMenu(QMenu):
                def exec(menu, pos):
                    action, = (a for a in menu.actions() if a.text() == label)
                    self.assertTrue(action.isEnabled())
                    if outfit is not None:
                        action, = (a for a in action.menu().actions() if a.data() == outfit)
                        self.assertTrue(action.isEnabled())
                    return action

            with patch("pet.QMenu", GuestMenu):
                guest.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))

        owner_before, host_before, guest_before = settings(owner), settings(home), settings(guest)
        select("切换皮肤", preview)
        self.assertEqual((guest.rig.name, guest.rig.outfit), ("阿米娅", preview))
        self.assertEqual((home.rig.name, home.rig.outfit), ("万顷", ""))
        self.assertEqual((self.host.net.role, self.host.net.outfit), ("万顷", ""))
        self.assertEqual((owner.rig.name, owner.rig.outfit), ("阿米娅", source))
        self.assertEqual((settings(owner), settings(home), settings(guest)),
                         (owner_before, host_before, guest_before))

        select("加入常驻队列")
        resident, = self.host.residents
        self.assertIsNot(resident, guest)
        self.assertEqual((resident.rig.name, resident.rig.outfit), ("阿米娅", preview))
        self.assertEqual(home.rig.name, "万顷")
        self.assertEqual(saved_outfit(home.settings, "阿米娅"), preview)
        self.assertIs(self.host.guests[incoming], guest)
        self.assertIs(self.owner.net.active, active)
        self.assertEqual(incoming.offer["outfit"], source)
        self.assertEqual(guest.rig.outfit, preview)
        self.assertEqual((self.owner.net.role, self.owner.net.outfit), ("阿米娅", source))
        self.assertEqual((owner.rig.name, owner.rig.outfit), ("阿米娅", source))
        self.assertEqual((settings(owner), settings(guest)), (owner_before, guest_before))

        self.owner.net.recall()
        self.until(lambda: not self.host.guests and self.owner.net.active is None and owner.isVisible())
        self.assertEqual((owner.rig.name, owner.rig.outfit), ("阿米娅", source))
        self.assertEqual((resident.rig.name, resident.rig.outfit), ("阿米娅", preview))
        self.assertTrue(resident.isVisible())

    def test_friend_replaces_same_local_visitor_even_during_walkout(self):
        self.discover_mesh()
        self.host.home.switch_role("万顷")
        self.host.set_local_visits(True)
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=("阿米娅",)):
            self.host.local_visit_tick()
        local, = self.host.local_guests
        self.finish_walk(local)
        self.host.end_local_visit(local)
        local.timer.stop()
        outfit = "build_char_002_amiya_winter#1"
        self.owner.home.switch_role("阿米娅", outfit)
        visitor = self.visit()
        self.assertFalse(self.host.local_guests)
        self.assertEqual(visitor.rig.outfit, outfit)
        self.assertTrue(visitor.isVisible())

    def test_wall_rename_hop_and_tray_recall(self):
        """验证碰墙串门后可以同步改名、继续串访及从托盘召回。"""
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
        self.assertEqual((visitor.rig.name, visitor.size_percent, visitor.owner),
                         ("缪尔赛思", self.host.home.size_percent, "博士"))
        self.assertFalse(visitor.name_rect.isEmpty())
        settings = self.owner.home.show_settings(network=True)
        settings.name.setText(" 小兔 ")
        settings.name.editingFinished.emit()
        self.assertEqual(settings.name.text(), "小兔")
        self.assertEqual(self.owner.settings.value("lan/name"), "小兔")
        self.assertTrue(settings.trust.isVisible())
        settings.close()
        self.until(lambda: visitor.owner == "小兔")
        with self.choose(self.third), patch("deskpet.network.lan.random.random", return_value=.1):
            self.walk_to_wall(visitor)
            self.until(lambda: self.third.guests and not self.host.guests)
        recall = next(a for a in self.owner.tray_menu.actions() if a.text() == "召回我的桌宠")
        self.assertTrue(recall.isEnabled())
        recall.trigger()
        self.until(lambda: self.owner.home.isVisible() and not self.third.guests)

    def test_walk_out_and_in_share_pose_and_edge_offset(self):
        """验证发送端出场和接收端进场延续同一相位和离墙距离。"""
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

    def test_vertical_wall_triggers_visit_and_preserves_return_direction(self):
        self.discover_mesh()
        home = self.owner.home
        home.set_orbit_enabled(True)
        self.host.home.set_orbit_enabled(True)
        home.surface, home.facing = LEFT, -1
        area = home.display.availableGeometry()
        home.align_to_surface(area, home.ground_offset())
        home.root += along(UP, edge_distance(area, home.root, UP)-59)
        with self.choose(self.host), patch("deskpet.network.lan.random.random", return_value=.1):
            home.walk_across_displays(area, 1)
            self.until(lambda: self.host.guests)
        guest = next(iter(self.host.guests.values()))
        home.timer.stop()
        guest.timer.stop()
        self.assertEqual((home.mode, home.travel_direction), ("exit", UP))
        self.assertEqual((guest.mode, guest.travel_direction, guest.surface), ("enter", UP, LEFT))
        self.assertAlmostEqual(edge_distance(area, home.root, UP),
                               -edge_distance(guest.display.availableGeometry(), guest.root, DOWN), delta=8.)
        self.finish_walk(home)
        self.finish_walk(guest)
        self.assertTrue(home.isHidden())
        with self.choose(self.owner), patch("deskpet.network.lan.random.random", return_value=.1):
            area = guest.display.availableGeometry()
            guest.root += along(UP, edge_distance(area, guest.root, UP)-59)
            guest.walk_across_displays(area, 1)
            self.until(lambda: self.owner.net.active is None)
        self.assertEqual((home.mode, home.travel_direction, home.surface), ("enter", UP, LEFT))

    def test_departing_visitor_can_hover_at_edge_and_release_capacity(self):
        """已断开连接的步行访客可在边缘悬停，离场后收回预留的访客名额。"""
        self.discover_mesh()
        guest = self.visit()
        guest.timer.stop()
        self.finish_walk(guest)
        link = guest.visit_link
        area = guest.display.availableGeometry()
        guest.root.setX(area.left()+35)
        guest.wall_attempt = guest.facing = -1
        link.close()
        guest.timer.stop()
        self.assertIn(guest, self.host.leaving)
        self.assertFalse(guest.acceptDrops())
        guest.advance_crossing(.04)
        chest = guest.origin + guest.basis().map(guest.rig.grip_point(CHEST, 0))
        with patch("pet.QCursor.pos", return_value=guest.mapToGlobal(chest.toPoint())):
            for _ in range(24):
                guest.last_time -= .035
                guest.tick()
        self.assertEqual(guest.mode, "hover")
        for button in guest.buttons:
            self.assertTrue(button.isVisible())
            self.assertTrue(area.contains(button.rect().translated(button.mapToGlobal(QPoint()))))
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            for _ in range(180):
                guest.last_time -= .035
                guest.tick()
                if guest.isHidden():
                    break
        self.assertTrue(guest.isHidden())
        self.assertNotIn(guest, self.host.leaving)

    def test_shared_bench_arrival_expiry_and_recall(self):
        """验证访客可以共坐板凳，并在停留结束或召回时正确离场。"""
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

    def test_remote_visitors_replace_local_visitors_and_can_exceed_the_target(self):
        """远端可先入场，让对应数量的单机访客走离。"""
        host = self.host.net
        self.host.set_desktop_pet_limit(3)
        self.host.set_local_visits(True)
        for _ in range(2):
            self.host.next_local_visit = 0.
            self.host.local_visit_tick()
        locals_at_capacity = list(self.host.local_guests)
        self.assertEqual(len(locals_at_capacity), 2)
        for guest in locals_at_capacity:
            self.finish_walk(guest)
            guest.root.setX(guest.display.availableGeometry().center().x())
            guest.timer.stop()
        visitors = [Roaming(str(i)) for i in range(9)]
        offer = dict(role="阿米娅", size=60, direction=1)
        for index, visitor in enumerate(visitors, 1):
            self.addCleanup(visitor.stop)
            visitor.local_networks = lambda: []
            visitor.start(QHostAddress.LocalHost, 0)
            host.announce(QHostAddress.LocalHost, visitor.udp.localPort())
            self.until(lambda: host.identity in visitor.peers)
            visitor.begin_visit(host.identity, offer)
            self.until(lambda: len(self.host.guests) == index and visitor.active)
            if index <= 2:
                self.assertEqual(sum(guest.exit_direction is not None for guest in locals_at_capacity), index)
        self.assertTrue(all(visitor.active for visitor in visitors))
        self.assertFalse(self.host.has_local_visitor_room())

    def test_one_way_discovery_unicast_and_reciprocal_visits(self):
        """验证单向广播发现可由单播补齐，并允许双方开始串门。"""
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
        """验证未开始访问的备用邀请不会创建访客窗体。"""
        self.discover_mesh()
        self.owner.net.pulse()
        self.until(lambda: any(d.net.invited for d in (self.host, self.third)))
        for d in self.desks:
            self.assertFalse(d.guests)
            self.assertIsNone(d.net.active)
        self.owner.set_enabled(False)
        self.until(lambda: all(not d.net.invited for d in (self.host, self.third)))

    def test_disconnect_disable_and_canceled_handoff(self):
        """验证断线、关闭穿屏和取消交接后正确清理出访状态。"""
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
