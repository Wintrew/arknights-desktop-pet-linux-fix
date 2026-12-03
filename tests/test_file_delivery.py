import hashlib
import math
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import PropertyMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QMouseEvent
from PySide6.QtNetwork import QHostAddress
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from file_courier import FileCourier
from file_identity import FileIdentity
from file_trust import TrustedSenders, TRUST_LIFETIME
from pet import Amiya
from rig import LEG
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
            desk = RoamingDesktop(pet, identity_directory=self.root / f"identity-{n}")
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

    def test_inverted_muelsyse_drops_the_packet_then_walks_back_for_it(self):
        desk = self.desk("本机")
        pet = desk.home
        pet.switch_role("缪尔赛思")
        pet.set_window_seating_enabled(False)
        area = pet.display.availableGeometry()
        pet.root.setX(area.center().x())
        pet.redraw()
        source = self.root / "note.txt"
        source.write_bytes(b"keep the real file")
        self.drop(pet, [source])

        position = pet.basis().map(pet.rig.grip_point(LEG, 0)) + pet.origin
        point = position + QPointF(pet.pos())
        press = QMouseEvent(QMouseEvent.MouseButtonPress, position, point,
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(pet, press)
        self.assertEqual((pet.grip, pet.mode), (LEG, "held"))
        cursor = area.topLeft() + (area.center()-area.topLeft())/2
        with patch("pet.QCursor.pos", return_value=cursor):
            pet.angle = pet.turn_sign*math.pi
            pet.grip_offset = QPointF()
            pet.last_cursor = QPointF(cursor)
            for _ in range(14):
                pet.last_time -= .03
                pet.tick()
        packet = desk.files.fallen_packets[pet]
        self.assertTrue(packet.isVisible())
        self.assertFalse(pet.rig.carrying)
        self.assertTrue(all(pet.rig.palm(side).y() < -.60*pet.rig.standing_height for side in (0, 1)))
        self.assertEqual(desk.files.parcels[0].paths, (source,))
        for _ in range(30):
            packet.advance(.04)
        self.assertTrue(packet.on_floor)
        desk.files.position()
        self.assertTrue(desk.files.parcels[0].shelf.isVisible())

        release = QMouseEvent(QMouseEvent.MouseButtonRelease, position, QPointF(cursor),
                              Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(pet, release)
        self.assertEqual(pet.mode, "fall")
        pet.root.setX(packet.anchor.x()-120)
        previous_distance = abs(packet.anchor.x()-pet.root.x())
        seen = set()
        for _ in range(220):
            pet.last_time -= .035
            pet.tick()
            seen.add(pet.mode)
            if pet.rig.carrying:
                break
        self.assertTrue({"fall", "land", "walk"} <= seen)
        self.assertTrue(pet.rig.carrying)
        self.assertLess(abs(packet.anchor.x()-pet.root.x()), previous_distance)
        self.assertNotIn(pet, desk.files.fallen_packets)
        self.assertEqual(source.read_bytes(), b"keep the real file")

    def test_filename_click_cancels_pending_consent_or_active_transfer_from_either_end(self):
        sender, receiver = self.desk("发送方"), self.desk("接收方")
        source = self.root / "sample.bin"
        source.write_bytes(os.urandom(512*1024))
        self.drop(sender.home, [source])
        item, = sender.files.parcels
        for confirmed, receiver_cancels in ((False, False), (True, False), (True, True)):
            paused, release = threading.Event(), threading.Event()
            transfer = sender.files.transport
            report = transfer._publish_progress
            def pause_upload(job, done, total):
                report(job, done, total)
                if done and not paused.is_set():
                    paused.set()
                    release.wait(8)
            with patch.object(transfer, "_publish_progress", side_effect=pause_upload):
                self.assertEqual(item.shelf.send_hint.text(), "点击发送")
                QTest.mouseClick(item.shelf, Qt.LeftButton)
                self.until(lambda: receiver.files.offers)
                self.assertEqual(item.shelf.send_hint.text(), "点击取消发送")
                key = item.job
                try:
                    if confirmed:
                        next(iter(receiver.files.offers.values())).accept()
                        self.until(paused.is_set)
                    if receiver_cancels:
                        incoming, = receiver.files.parcels
                        self.assertEqual(incoming.shelf.send_hint.text(), "点击取消接收")
                        self.assertIn("点击取消接收", incoming.shelf.accessibleDescription())
                        QTest.mouseClick(incoming.shelf, Qt.LeftButton)
                        self.assertFalse(receiver.files.parcels)
                    else:
                        QTest.mouseClick(item.shelf, Qt.LeftButton)
                finally:
                    release.set()
            self.until(lambda: item.state == "draft")
            self.until(lambda: not receiver.files.offers and key not in receiver.files.jobs)
            self.assertNotIn(key, transfer.jobs)
            self.assertEqual(item.paths, (source,))
            self.assertFalse(receiver.files.parcels)
            self.assertTrue(source.is_file())

    def test_paused_filename_cancels_and_sender_context_action_resumes_only_when_online(self):
        sender, receiver = self.desk("发送方"), self.desk("接收方")
        path = self.root / "resume.bin"
        path.write_bytes(b"resume me")
        self.drop(sender.home, [path])
        parcel, = sender.files.parcels
        for choice in ("cancel-send", "cancel-receive", "resume"):
            QTest.mouseClick(parcel.shelf, Qt.LeftButton)
            self.until(lambda: receiver.files.offers)
            key = parcel.job
            sender.files.transport.jobs[key].tries = 3
            with patch.object(receiver.files.transport, "_receive_parts", side_effect=ConnectionError("断线")):
                next(iter(receiver.files.offers.values())).accept()
                incoming, = receiver.files.parcels
                self.until(lambda: parcel.state == "retry" and incoming.state == "waiting")

            self.assertEqual(incoming.shelf.send_hint.text(), "点击取消接收")
            self.assertFalse(incoming.shelf.resume_action.isVisible())
            self.assertEqual(parcel.shelf.send_hint.text(), "点击取消发送")
            with patch.object(sender.net, "file_devices", return_value={}):
                sender.files.devices_changed()
                self.assertFalse(parcel.shelf.resume_action.isVisible())
                self.assertFalse(parcel.shelf.resume_action.isEnabled())
            sender.files.devices_changed()
            self.assertTrue(parcel.shelf.resume_action.isVisible())
            self.assertIn("右键可继续发送", parcel.shelf.accessibleDescription())
            if choice == "resume":
                parcel.shelf.resume_action.trigger()
                self.assertFalse(parcel.shelf.resume_action.isVisible())
                self.until(lambda: incoming.state == "received")
                self.assertEqual(incoming.paths[0].read_bytes(), path.read_bytes())
            else:
                target = parcel if choice == "cancel-send" else incoming
                QTest.mouseClick(target.shelf, Qt.LeftButton)
                self.until(lambda: parcel.state == "draft" and not receiver.files.parcels)
                self.assertNotIn(key, sender.files.transport.jobs)
                self.assertNotIn(key, receiver.files.transport.jobs)

    def test_drag_takes_draft_and_cancel_restores_hand_and_shelf(self):
        from PySide6.QtGui import QDrag
        desk = self.desk("本机")
        path = self.root / "资料"
        path.write_bytes(b"notes")
        self.drop(desk.home, [path])
        item, = desk.files.parcels
        self.assertFalse(item.shelf.send_hint.text())
        for result in (Qt.IgnoreAction, Qt.CopyAction):
            def native_drag(*args):
                self.assertTrue(item.shelf.dragging)
                self.assertFalse(desk.home.rig.carrying)
                return result
            with patch.object(QDrag, "exec", native_drag):
                desk.files.take_from_hand(desk.home)
            self.assertEqual(item in desk.files.parcels, result == Qt.IgnoreAction)
            self.assertEqual(desk.home.rig.carrying, result == Qt.IgnoreAction)
        self.assertEqual(path.read_bytes(), b"notes")

    def test_save_batch_retries_remaining_files_without_overwriting_downloads(self):
        desk = self.desk("本机")
        dest = self.root / "Downloads"
        dest.mkdir()
        other = dest / "文件.txt"
        other.write_bytes(b"keep")
        one, two = self.root / other.name, self.root / ".env"
        one.write_bytes(b"one")
        two.write_bytes(b"two")
        self.drop(desk.home, [one, two])
        item, = desk.files.parcels
        two.unlink()
        with patch.object(FileCourier, "downloads", new_callable=PropertyMock, return_value=dest):
            item.shelf.save_action.trigger()
            self.until(lambda: not item.saving)
            self.assertIn(item, desk.files.parcels)
            self.assertEqual(item.saved[one].read_bytes(), b"one")
            two.write_bytes(b"two")
            item.shelf.save_action.trigger()
            self.until(lambda: item not in desk.files.parcels)
            self.assertEqual(sorted(p.name for p in dest.iterdir()), [".env", "文件 (1).txt", "文件.txt"])
            self.assertEqual(other.read_bytes(), b"keep")
            self.assertEqual((dest / ".env").read_bytes(), two.read_bytes())
            self.assertTrue(one.exists())
            self.assertFalse(desk.home.rig.carrying)

            self.drop(desk.home, [other])
            local, = desk.files.parcels
            from file_hand import packet_rect
            from PySide6.QtGui import QContextMenuEvent
            from PySide6.QtWidgets import QMenu

            hand = desk.home.basis().mapRect(packet_rect(desk.home)).center() + desk.home.origin
            class PickSave(QMenu):
                def exec(menu, pos):
                    self.assertEqual(menu.actions(), [local.shelf.save_action])
                    menu.actions()[0].trigger()
            event = QContextMenuEvent(QContextMenuEvent.Mouse, hand.toPoint(), desk.home.mapToGlobal(hand.toPoint()))
            with patch("pet.QMenu", PickSave):
                desk.home.contextMenuEvent(event)
            self.until(lambda: not desk.files.parcels)
            self.assertEqual(len(list(dest.iterdir())), 3)

            incoming = desk.files.new_parcel(desk.home, [dest / ".env"])
            incoming.state = "received"
            desk.files.refresh(incoming)
            incoming.shelf.save_action.trigger()
            self.assertFalse(desk.files.parcels)
            self.assertEqual(len(list(dest.iterdir())), 3)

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
        self.assertEqual(item.shelf.accessibleDescription(), "发送给 博士。点击发送")
        item.shelf.clicked.emit()
        self.until(lambda: receiver.files.offers)
        self.assertIsNone(sender.net.active)
        self.assertFalse((self.root/"inbox").exists())
        self.assertEqual(item.shelf.progress, 0.)
        next(iter(receiver.files.offers.values())).accept()
        incoming, = receiver.files.parcels
        self.assertIsNotNone(incoming.landing_screen)
        door_x = incoming.landing_screen.availableGeometry().center().x()
        receiver.home.hide()  # The resident may already be visiting another computer.
        receiver.files.position()
        self.assertTrue(incoming.shelf.isVisible())
        self.assertTrue(incoming.shelf.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertLessEqual(abs(incoming.shelf.geometry().center().x() - door_x), 1)
        self.assertFalse(receiver.home.rig.carrying)
        self.assertEqual(incoming.shelf.summary, "试验.bin +1件")
        self.assertFalse(incoming.shelf.paths)
        self.until(lambda: receiver.guests and receiver.files.parcels[0].state == "received")
        guest, = receiver.guests.values()
        delivered, = receiver.files.parcels
        self.assertIs(delivered.pet, guest)
        self.assertIsNone(delivered.landing_screen)
        self.assertEqual(guest.portal.x, door_x)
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
        self.assertEqual(item.shelf.accessibleDescription(), "发送给 同名。点击发送")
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

    def test_opt_in_autoaccepts_only_authenticated_sender_until_revoked(self):
        sender, receiver, other = self.desk("博士"), self.desk("收件"), self.desk("博士")
        fingerprint = sender.net.identity
        self.assertEqual(FileIdentity(sender.net.identity_directory).id, fingerprint)
        other_id = other.net.identity
        self.assertNotEqual(other_id, fingerprint)
        clock = self.enterContext(patch("file_trust.time", return_value=1_800_000_000.))

        def send(source, number):
            path = self.root / f"{number}.txt"
            path.write_bytes(b"notes")
            return source.files.transport.send(receiver.net.identity, [path])

        def prompt(job):
            self.until(lambda: job in receiver.files.offers)
            return receiver.files.offers[job]

        def saved(job):
            self.until(lambda: job in receiver.files.jobs and receiver.files.jobs[job].state == "received")

        job = send(sender, 1)
        prompt(job).accept()
        saved(job)
        self.assertIsNone(receiver.files.trust.get(fingerprint))

        job = send(sender, 2)
        prompt(job).trust_button.click()
        saved(job)
        reopened = TrustedSenders(QSettings(receiver.settings.fileName(), QSettings.IniFormat))
        self.assertEqual(reopened.get(fingerprint), ("博士", clock.return_value))
        sender.net.rename("新名字")
        self.until(lambda: receiver.net.file_devices()[fingerprint].name == "新名字")
        clock.return_value += TRUST_LIFETIME - 2
        saved(send(sender, 3))
        self.assertFalse(receiver.files.offers)
        self.assertEqual(reopened.get(fingerprint), ("博士", clock.return_value))
        prompt(send(other, 4)).reject()
        self.assertIsNone(reopened.get(other_id))

        receiver.tray_actions()
        manage = next(a for a in receiver.tray_settings.actions() if "信任列表" in a.text())
        manage.trigger()
        dialog = receiver.files.trust_dialog
        self.assertEqual(dialog.devices.count(), 1)
        dialog.devices.setCurrentRow(0)
        dialog.revoke.click()
        self.assertEqual(dialog.devices.count(), 0)
        self.assertIsNone(reopened.get(fingerprint))
        prompt(send(sender, 5)).reject()

        job = send(sender, 6)
        prompt(job).trust_button.click()
        saved(job)
        dialog.refresh()
        self.assertEqual(dialog.devices.count(), 1)
        clock.return_value += TRUST_LIFETIME
        self.until(lambda: dialog.devices.count() == 0)
        prompt(send(sender, 7)).reject()

    def test_successful_outgoing_transfer_renews_trust(self):
        sender, receiver = self.desk("甲"), self.desk("乙")
        clock = self.enterContext(patch("file_trust.time", return_value=1_800_000_000.))
        sender.files.trust.grant(receiver.net.identity, "乙")
        path = self.root / "发送.txt"
        path.write_bytes(b"test")
        clock.return_value += TRUST_LIFETIME - 1
        self.drop(sender.home, [path])
        item, = sender.files.parcels
        item.shelf.clicked.emit()
        self.until(lambda: receiver.files.offers)
        next(iter(receiver.files.offers.values())).reject()
        self.until(lambda: item.state == "draft")
        self.assertEqual(sender.files.trust.get(receiver.net.identity)[1], 1_800_000_000.)
        item.shelf.clicked.emit()
        self.until(lambda: receiver.files.offers)
        next(iter(receiver.files.offers.values())).accept()
        self.until(lambda: sender.files.trust.get(receiver.net.identity)[1] == clock.return_value)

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
