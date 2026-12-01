"""Exercise the desktop and visit protocol over isolated loopback sockets."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWidgets import QApplication

from pet import Amiya
from roaming_ui import RoamingDesktop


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
                desk = RoamingDesktop(home)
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
        screen = pet.screen().availableGeometry()
        pet.root.setX(screen.right()-60)
        pet.facing = 1
        with patch.object(pet, "update_hover"):
            pet.tick()

    def choose(self, desk):
        return patch("lan.random.choice", return_value=desk.net.identity)

    def visit(self):
        with self.choose(self.host), patch("lan.random.random", return_value=.249):
            self.walk_to_wall(self.owner.home)
            self.until(lambda: len(self.host.guests) == 1)
        return next(iter(self.host.guests.values()))

    def test_wall_rename_hop_and_tray_recall(self):
        self.discover_mesh()
        with patch("lan.random.random", return_value=.25):
            self.walk_to_wall(self.owner.home)
            self.assertIsNone(self.owner.net.pending)
        self.owner.home.switch_role("缪尔赛思")
        self.owner.home.set_character_size(80)
        self.owner.net.rename("博士")
        visitor = self.visit()
        self.assertTrue(self.owner.home.isHidden())
        self.assertTrue(self.host.home.isVisible() and visitor.isVisible())
        self.assertEqual((visitor.rig.name, visitor.size_percent, visitor.owner), ("缪尔赛思", 80, "博士"))
        self.assertFalse(visitor.name_rect.isEmpty())
        with patch("roaming_ui.QInputDialog.getText", return_value=("小兔", True)):
            self.owner.edit_name()
        self.until(lambda: visitor.owner == "小兔")
        with self.choose(self.third), patch("lan.random.random", return_value=.1):
            self.walk_to_wall(visitor)
            self.until(lambda: self.third.guests and not self.host.guests)
        self.owner.tray_actions()
        recall = next(a for a in self.owner.tray_menu.actions() if a.text() == "召回我的桌宠")
        self.assertTrue(recall.isEnabled())
        recall.trigger()
        self.until(lambda: self.owner.home.isVisible() and not self.third.guests)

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
        with patch("lan.random.random", return_value=0.):
            with self.choose(windows):
                self.walk_to_wall(mac.home)
                self.until(lambda: len(windows.guests) == 1)
            with self.choose(mac):
                self.walk_to_wall(windows.home)
                self.until(lambda: len(mac.guests) == 1)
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
        self.until(lambda: self.owner.home.isVisible() and not self.host.guests)
        self.visit()
        self.host.set_enabled(False)
        self.until(lambda: self.owner.home.isVisible() and not self.host.guests)
        with self.choose(self.third), patch("lan.random.random", return_value=0.):
            self.walk_to_wall(self.owner.home)
            self.assertIsNotNone(self.owner.net.pending)
            self.owner.cancel_departure()
        self.app.processEvents()
        self.assertTrue(self.owner.home.isVisible())
        self.assertIsNone(self.owner.net.pending)
        self.assertFalse(self.third.guests)
