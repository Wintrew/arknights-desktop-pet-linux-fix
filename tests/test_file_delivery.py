import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import PropertyMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWidgets import QApplication

from file_courier import FileCourier
from pet import Amiya
from roaming_ui import RoamingDesktop


class CourierDeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.desks = []
        output = patch.object(FileCourier, "directory", new_callable=PropertyMock, return_value=self.root / "inbox")
        output.start()
        self.addCleanup(output.stop)

    def desk(self, name):
        n = len(self.desks)
        settings = QSettings(str(self.root / f"{n}.ini"), QSettings.IniFormat)
        with patch("pet.QSettings", return_value=settings):
            pet = Amiya()
            desk = RoamingDesktop(pet)
        self.addCleanup(desk.close)
        self.desks.append(desk)
        pet.show()
        pet.timer.stop()
        desk.net.local_networks = lambda: []
        desk.net.rename(name)
        desk.net.start(QHostAddress.LocalHost, 0)
        for other in self.desks[:-1]:
            desk.net.announce(QHostAddress.LocalHost, other.net.udp.localPort())
        self.until(lambda: all(len(d.net.file_devices()) == n for d in self.desks))
        return desk

    def until(self, condition):
        expires = time.monotonic()+8
        while not condition():
            self.app.processEvents()
            self.assertLess(time.monotonic(), expires, "timed out waiting for delivery")
            time.sleep(.002)

    def drop(self, pet, paths):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        point = pet.body_region.boundingRect().center()
        enter = QDragEnterEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(pet, enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(point), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(pet, drop)
        self.assertTrue(drop.isAccepted())
        self.assertFalse(pet.file_drag_over)

    def finish_portal(self, pet):
        pet.timer.stop()
        for _ in range(400):
            if not pet.portal:
                return
            pet.advance_portal(.04)
        self.fail("portal walk did not finish")

    def test_verified_batch_goes_through_portal_then_returns_after_handoff(self):
        sender, receiver = self.desk("Sender"), self.desk("博士")
        one, two = self.root / "试验.bin", self.root / "空白.txt"
        one.write_bytes(os.urandom(512*1024))
        two.touch()
        self.drop(sender.home, [one, two])
        item, = sender.files.parcels
        self.assertTrue(sender.home.rig.carrying)
        self.assertFalse(sender.available_for_duet(sender.home))
        self.assertFalse(sender.home.dance_tick(.016, time.monotonic(), 700))
        self.assertIsNone(item.picker)
        self.assertEqual(item.shelf.summary, "试验.bin +1件")
        self.assertEqual(item.shelf.accessibleDescription(), "发送给 博士")
        item.shelf.clicked.emit()
        self.until(lambda: receiver.files.offers)
        self.assertIsNone(sender.net.active)
        self.assertFalse((self.root/"inbox").exists())
        self.assertEqual(item.shelf.progress, 0.)
        next(iter(receiver.files.offers.values())).accept()
        incoming, = receiver.files.parcels
        self.assertEqual(incoming.shelf.summary, "试验.bin +1件")
        self.assertFalse(incoming.shelf.paths)
        self.until(lambda: receiver.guests and receiver.files.parcels[0].state == "received")
        guest, = receiver.guests.values()
        delivered, = receiver.files.parcels
        self.assertIs(delivered.pet, guest)
        self.assertEqual(delivered.shelf.summary, "试验.bin +1件")
        self.assertEqual((sender.home.mode, guest.mode), ("portal-exit", "portal-enter"))
        self.assertEqual(item.shelf.progress, 1.)
        self.assertTrue(guest.rig.carrying)
        self.assertEqual(hashlib.sha256(delivered.paths[0].read_bytes()).digest(),
                         hashlib.sha256(one.read_bytes()).digest())
        self.assertEqual(delivered.paths[1].read_bytes(), b"")
        self.finish_portal(sender.home)
        self.finish_portal(guest)
        self.assertTrue(sender.home.isHidden())
        self.assertFalse(sender.home.rig.carrying)
        self.assertFalse(receiver.available_for_duet(guest))
        with patch.object(delivered.shelf, "start_drag") as drag:
            receiver.files.take_from_hand(guest)
            drag.assert_called_once()
        delivered.shelf.exported.emit()
        self.assertFalse(guest.rig.carrying)
        self.assertEqual(guest.mode, "portal-exit")
        self.finish_portal(guest)
        self.until(lambda: not receiver.guests and sender.home.mode == "portal-enter")
        self.finish_portal(sender.home)
        self.assertEqual(sender.home.mode, "walk")
        self.assertEqual(sender.files.parcels, [])
        self.assertTrue(one.is_file() and (self.root/"inbox"/one.name).is_file())

    def test_offline_shelf_and_live_device_choice(self):
        first = self.desk("本机")
        file = self.root / "sample.txt"
        file.write_text("hello", encoding="utf-8")
        self.drop(first.home, [file])
        item, = first.files.parcels
        self.assertEqual(item.shelf.summary, file.name)
        self.desk("同名")
        self.assertEqual(item.shelf.summary, file.name)
        self.assertEqual(item.shelf.accessibleDescription(), "发送给 同名")
        third = self.desk("同名")
        self.drop(first.home, [file])
        new = first.files.parcels[-1]
        self.until(lambda: new.picker)
        self.assertEqual(new.picker.devices.count(), 2)
        third.net.rename("改名")
        self.until(lambda: any(row[1] == "改名" for row in new.picker._devices))
        new.picker.reject()
        item.shelf.discarded.emit()
        self.assertTrue(first.home.rig.carrying)
        new.shelf.discarded.emit()
        self.assertFalse(first.home.rig.carrying)
        self.assertEqual(file.read_text(encoding="utf-8"), "hello")

    def test_decline_keeps_the_original_on_the_sender(self):
        sender, receiver = self.desk("发件"), self.desk("收件")
        path = self.root / "备忘.txt"
        path.write_text("draft", encoding="utf-8")
        self.drop(sender.home, [path])
        item, = sender.files.parcels
        item.shelf.clicked.emit()
        self.until(lambda: receiver.files.offers)
        next(iter(receiver.files.offers.values())).reject()
        self.until(lambda: item.state == "draft")
        self.assertEqual(item.paths, (path,))
        self.assertTrue(sender.home.rig.carrying)
        self.assertFalse(receiver.home.rig.carrying)
        self.assertFalse((self.root/"inbox").exists())
        self.assertIsNone(sender.net.active)

    def test_deferred_picker_never_sends_when_one_peer_remains(self):
        sender, receiver, _ = (self.desk(name) for name in ("本机", "甲", "乙"))
        path = self.root / "笔记.txt"
        path.write_text("笔记", encoding="utf-8")
        self.drop(sender.home, [path])
        item, = sender.files.parcels
        remaining = {receiver.net.identity: sender.net.file_devices()[receiver.net.identity]}
        with patch.object(sender.net, "file_devices", return_value=remaining):
            self.until(lambda: item.picker)
            self.assertEqual(item.picker.devices.count(), 1)
            self.assertEqual(item.state, "draft")
            self.assertFalse(sender.files.transport.jobs)
            item.picker.choose(item.picker.devices.item(0))
            self.until(lambda: receiver.files.offers)
        self.assertEqual(item.peer, receiver.net.identity)
