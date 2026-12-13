import hashlib
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import PropertyMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDrag, QDragEnterEvent, QDropEvent, QMouseEvent
from PySide6.QtNetwork import QHostAddress
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.network.file_courier import FileCourier
from deskpet.network.file_identity import FileIdentity
from deskpet.network.file_trust import TrustedDevices, TRUST_LIFETIME
from pet import Amiya
from deskpet.animation.rig import CHEST, LEG
from deskpet.animation.wheelchair import uses_wheelchair
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.animation.roster import ROSTER


class CourierDeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建端到端文件投递测试使用的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        """为传输和信任测试准备独立的配置、目录与鼠标状态。"""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.desks = []
        output = patch.object(FileCourier, "directory", new_callable=PropertyMock, return_value=self.root / "inbox")
        output.start()
        self.addCleanup(output.stop)

    def desk(self, name, paired=True):
        """创建启用本地测试网络的桌宠，可预先为两端配置互信。"""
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
        if paired:
            for other in self.desks[:-1]:
                desk.files.trust.grant(other.net.identity, other.net.name)
                other.files.trust.grant(desk.net.identity, name)
                other.files.devices_changed()
            desk.files.devices_changed()
        return desk

    def until(self, condition):
        """处理 Qt 事件直到文件投递条件成立或测试超时。"""
        expires = time.monotonic()+8
        while not condition():
            self.app.processEvents()
            self.assertLess(time.monotonic(), expires, "timed out waiting for delivery")
            time.sleep(.002)

    def drop(self, pet, paths):
        """将指定路径封装为拖放事件，投递给目标角色。"""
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
        """手动推进角色的传送门帧直至出入场结束。"""
        pet.timer.stop()
        for _ in range(400):
            if not pet.portal:
                return
            pet.advance_portal(.04)
        self.fail("portal walk did not finish")

    def test_all_inverted_roles_drop_the_packet_then_walk_back_for_it(self):
        """倒提后放掉文件再拾取。轮椅角色只能整体移动，并保留手里的文件。"""
        desk = self.desk("本机")
        source = self.root / "note.txt"
        source.write_bytes(b"keep the real file")
        for role in ROSTER:
            with self.subTest(role=role):
                self.check_pickup(desk, role, source)
                desk.files.parcels[0].shelf.exported.emit()
        self.assertEqual(source.read_bytes(), b"keep the real file")

    def test_inverted_muelsyse_drops_her_own_clipboard_without_any_files(self):
        """验证缪尔赛思在未持文件时倒提也会掉落剪贴板。"""
        desk = self.desk("本机")
        self.check_pickup(desk, "缪尔赛思")
        pet = desk.home
        before = pet.rig.walk_phase()
        origin = pet.root.x()
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            for _ in range(6):
                pet.last_time -= .025
                pet.tick()
        self.assertGreater((pet.rig.walk_phase()-before) % 1., .05)
        self.assertGreater(abs(pet.root.x()-origin), 1.)

    def check_pickup(self, desk, role, source=None):
        """模拟角色的倒提、掉落及拾取，检查物件着地和掌心约束。"""
        pet = desk.home
        pet.switch_role(role)
        pet.set_window_seating_enabled(False)
        area = pet.display.availableGeometry()
        pet.root.setX(area.center().x())
        pet.redraw()
        if source:
            self.drop(pet, [source])

        position = pet.basis().map(pet.rig.grip_point(LEG, 0)) + pet.origin
        point = position + QPointF(pet.pos())
        press = QMouseEvent(QMouseEvent.MouseButtonPress, position, point,
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(pet, press)
        if uses_wheelchair(pet.rig):
            self.assertEqual((pet.grip, pet.mode), (CHEST, "held"))
            up = point + QPointF(0, -90)
            with patch("pet.QCursor.pos", return_value=up.toPoint()):
                for _ in range(10):
                    pet.last_time -= .03
                    pet.tick()
            self.assertEqual(pet.angle, 0.)
            QApplication.sendEvent(pet, QMouseEvent(QMouseEvent.MouseButtonRelease, position, up,
                                                   Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
            for _ in range(80):
                pet.last_time -= .03
                pet.tick()
                if pet.mode == "walk":
                    break
            self.assertEqual(pet.mode, "walk")
            self.assertTrue(pet.rig.carrying)
            self.assertNotIn(pet, desk.files.fallen_packets)
            return
        self.assertEqual((pet.grip, pet.mode), (LEG, "held"))
        cursor = (point+QPointF(0, -24)).toPoint()
        with patch("pet.QCursor.pos", return_value=cursor):
            pet.last_time -= .03
            pet.tick()
            self.assertIn(pet, desk.files.fallen_packets)
        cursor = area.topLeft() + (area.center()-area.topLeft())/2
        with patch("pet.QCursor.pos", return_value=cursor):
            for _ in range(50):
                pet.last_time -= .03
                pet.tick()
        packet = desk.files.fallen_packets[pet]
        self.assertEqual(packet.clipboard, source is None)
        self.assertEqual(pet.rig.clipboard_dropped, role == "缪尔赛思")
        self.assertTrue(desk.files.position_timer.isActive())
        self.assertTrue(packet.isVisible())
        self.assertFalse(pet.rig.carrying)
        if role == "缪尔赛思":
            self.assertTrue(all(pet.rig.palm(side).y() < -.60*pet.rig.standing_height for side in (0, 1)))
        if source:
            self.assertEqual(desk.files.parcels[0].paths, (source,))
        else:
            self.assertEqual(desk.files.parcels, [])
            self.assertFalse(packet.image.isNull())
        for _ in range(30):
            packet.advance(.04)
        self.assertTrue(packet.on_floor)
        desk.files.position()
        if source:
            self.assertTrue(desk.files.parcels[0].shelf.isVisible())

        release = QMouseEvent(QMouseEvent.MouseButtonRelease, position, QPointF(cursor),
                              Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(pet, release)
        self.assertEqual(pet.mode, "fall")
        pet.root.setX(packet.anchor.x()-120)
        previous_distance = abs(packet.anchor.x()-pet.root.x())
        floor_anchor = QPointF(packet.anchor)
        floor_grip = packet.grip_position()
        reached = attached = lifted = False
        seen = set()
        for _ in range(220):
            pet.last_time -= .035
            pet.tick()
            seen.add(pet.mode)
            if pet not in desk.files.fallen_packets:
                break
            if packet.attachment is None:
                reached |= packet.reach_time > 0.
                self.assertEqual(packet.anchor, floor_anchor)
                continue
            palm = pet.root + pet.basis().map(pet.rig.palm(packet.side))
            self.assertLess((packet.grip_position()-palm).manhattanLength(), .01)
            if not attached:
                self.assertLess((packet.grip_position()-floor_grip).manhattanLength(), .51)
            attached = True
            lifted |= packet.anchor.y() < floor_anchor.y()-2.
        self.assertTrue({"fall", "land", "walk"} <= seen)
        self.assertTrue(reached and attached and lifted)
        self.assertEqual(pet.rig.carrying, source is not None)
        self.assertFalse(pet.rig.clipboard_dropped)
        self.assertEqual(desk.files.position_timer.isActive(), source is not None)
        self.assertLess(abs(packet.anchor.x()-pet.root.x()), previous_distance)
        self.assertNotIn(pet, desk.files.fallen_packets)

    def test_file_finishes_sending_on_the_floor_then_leaves_after_pickup(self):
        """验证已掉落的文件可以传完，且角色拾回物件后才出发送件。"""
        sender, receiver = self.desk("甲"), self.desk("乙")
        pet = sender.home
        pet.switch_role("塔露拉（友方）")
        pet.set_window_seating_enabled(False)
        path = self.root / "传送中.bin"
        path.write_bytes(os.urandom(512 * 1024))
        self.drop(pet, [path])
        item, = sender.files.parcels
        item.shelf.clicked.emit()
        self.assertEqual(item.state, "sending")
        position = pet.basis().map(pet.rig.grip_point(LEG, 1)) + pet.origin
        point = position + QPointF(pet.pos())
        QApplication.sendEvent(pet, QMouseEvent(QMouseEvent.MouseButtonPress, position, point,
                                                Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual((pet.mode, pet.grip), ("held", LEG))
        QApplication.sendEvent(pet, QMouseEvent(QMouseEvent.MouseButtonRelease, position, point + QPointF(80, -90),
                                                Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        packet = sender.files.fallen_packets[pet]
        self.until(lambda: item.state == "dispatch" and packet.on_floor)
        self.assertIsNone(sender.net.pending)
        self.assertIsNone(sender.net.active)
        received, = receiver.files.parcels
        self.assertEqual(received.paths[0].read_bytes(), path.read_bytes())
        for _ in range(300):
            pet.last_time -= .035
            pet.tick()
            if pet.rig.carrying:
                break
        self.assertTrue(pet.rig.carrying)
        self.until(lambda: receiver.guests)
        self.assertEqual(pet.mode, "portal-exit")

    def test_filename_click_cancels_active_transfer_from_either_end(self):
        """验证发送方和接收方都能通过点击文件名取消正在执行的批次。"""
        sender, receiver = self.desk("发送方"), self.desk("接收方")
        source = self.root / "sample.bin"
        source.write_bytes(os.urandom(512*1024))
        self.drop(sender.home, [source])
        item, = sender.files.parcels
        for receiver_cancels in (False, True):
            paused, release = threading.Event(), threading.Event()
            transfer = sender.files.transport
            report = transfer._publish_progress
            def pause_upload(job, done, total):
                """记录第一次实际发送进度，并暂停工作线程以检查两端的取消操作。"""
                report(job, done, total)
                if done and not paused.is_set():
                    paused.set()
                    release.wait(8)
            with patch.object(transfer, "_publish_progress", side_effect=pause_upload):
                self.assertEqual(item.shelf.send_hint.text(), "点击发送")
                QTest.mouseClick(item.shelf, Qt.LeftButton)
                self.until(paused.is_set)
                self.assertEqual(item.shelf.send_hint.text(), "点击取消发送")
                key = item.job
                try:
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
            self.until(lambda: key not in receiver.files.jobs)
            self.assertNotIn(key, transfer.jobs)
            self.assertEqual(item.paths, (source,))
            self.assertFalse(receiver.files.parcels)
            self.assertTrue(source.is_file())

    def test_revocation_in_settings_stops_an_active_batch(self):
        """验证从设置撤回互信会取消进行中的传输并阻止接收文件发布。"""
        sender, receiver = self.desk("甲"), self.desk("乙")
        path = self.root / "active.bin"
        path.write_bytes(os.urandom(512 * 1024))
        self.drop(sender.home, [path])
        parcel, = sender.files.parcels
        paused, release = threading.Event(), threading.Event()
        original = receiver.files.transport._receive_parts

        def pause(job, sock, stage):
            """让接收线程在开始写入前等待撤回互信的操作。"""
            paused.set()
            release.wait(8)
            original(job, sock, stage)

        with patch.object(receiver.files.transport, "_receive_parts", side_effect=pause):
            try:
                parcel.shelf.clicked.emit()
                self.until(paused.is_set)
                dialog = receiver.home.show_settings(network=True).trust
                dialog.devices.setCurrentRow(0)
                dialog.revoke.click()
                self.assertFalse(receiver.files.transport.jobs)
            finally:
                release.set()
            self.until(lambda: parcel.state == "draft")
        self.assertFalse((self.root / "inbox" / path.name).exists())

    def test_paused_filename_cancels_and_sender_context_action_resumes_only_when_online(self):
        """验证暂停批次可点击取消，续传菜单只在目标在线时可用。"""
        sender, receiver = self.desk("发送方"), self.desk("接收方")
        path = self.root / "resume.bin"
        path.write_bytes(b"resume me")
        self.drop(sender.home, [path])
        parcel, = sender.files.parcels
        for choice in ("cancel-send", "cancel-receive", "resume"):
            with patch.object(receiver.files.transport, "_receive_parts", side_effect=ConnectionError("断线")):
                QTest.mouseClick(parcel.shelf, Qt.LeftButton)
                key = parcel.job
                sender.files.transport.jobs[key].tries = 3
                self.until(lambda: receiver.files.parcels)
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
        """验证成功拖出会取走文件，取消拖出会恢复浮条和持物状态。"""
        desk = self.desk("本机")
        path = self.root / "资料"
        path.write_bytes(b"notes")
        self.drop(desk.home, [path])
        item, = desk.files.parcels
        self.assertFalse(item.shelf.send_hint.text())
        for result in (Qt.IgnoreAction, Qt.CopyAction):
            def native_drag(*args):
                """检查系统拖放期间角色已隐藏手持文件，并返回本轮模拟结果。"""
                self.assertTrue(item.shelf.dragging)
                self.assertFalse(desk.home.rig.carrying)
                return result
            with patch.object(QDrag, "exec", native_drag):
                desk.files.take_from_hand(desk.home)
            self.assertEqual(item in desk.files.parcels, result == Qt.IgnoreAction)
            self.assertEqual(desk.home.rig.carrying, result == Qt.IgnoreAction)
        self.assertEqual(path.read_bytes(), b"notes")

    def test_native_drag_can_take_the_packet_during_pickup(self):
        """验证拾取动作进行时可以拖走地上的文件，原来的跟手动作会终止。"""
        desk = self.desk("本机")
        pet = desk.home
        path = self.root / "资料"
        path.write_bytes(b"notes")
        self.drop(pet, [path])
        item, = desk.files.parcels
        desk.files.drop_from_hand(pet)
        packet = desk.files.fallen_packets[pet]
        for _ in range(30):
            packet.advance(.04)
        self.assertTrue(packet.on_floor)
        desk.files.position()
        self.assertTrue(item.shelf.isVisible())
        area = pet.display.availableGeometry()
        pet.root.setX(packet.grip_position().x()-40.)
        for _ in range(40):
            desk.files.recover_packet(pet, .035, area)
            if packet.attachment:
                break
        self.assertIsNotNone(packet.attachment)
        grip = packet.grip_position()

        def native_drag(*args):
            """在文件拖出期间断言拾取约束已解除，再返回复制成功。"""
            self.assertTrue(item.shelf.dragging)
            self.assertTrue(desk.files.recover_packet(pet, .035, area))
            self.assertEqual(packet.reach_time, 0.)
            self.assertIsNone(packet.attachment)
            self.assertEqual(packet.grip_position(), grip)
            return Qt.CopyAction

        with patch.object(QDrag, "exec", native_drag):
            item.shelf.start_drag()
        self.assertFalse(desk.files.parcels)
        self.assertNotIn(pet, desk.files.fallen_packets)
        self.assertFalse(pet.rig.carrying)
        self.assertEqual(path.read_bytes(), b"notes")

    def test_save_batch_retries_remaining_files_without_overwriting_downloads(self):
        """验证重新保存失败的批次会续做剩余文件，且同名下载内容保留。"""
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
            from deskpet.network.file_hand import packet_rect
            from PySide6.QtGui import QContextMenuEvent
            from PySide6.QtWidgets import QMenu

            hand = desk.home.basis().mapRect(packet_rect(desk.home)).center() + desk.home.origin
            class PickSave(QMenu):
                def exec(menu, pos):
                    """确认手持文件的右键菜单提供保存入口并模拟选择它。"""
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
        """验证文件校验完成后开启传送门，交付后角色自动返回。"""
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
        self.until(lambda: receiver.files.parcels)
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

    def send_until_portal_opens(self, *, full_receiver=False):
        """发起一批文件传输，并等待发送方开始通行传送门。"""
        sender, receiver = self.desk("发件"), self.desk("收件")
        if full_receiver:
            receiver.set_desktop_pet_limit(3)
            receiver.set_local_visits(True)
            for _ in range(2):
                receiver.next_local_visit = 0.
                receiver.local_visit_tick()
            self.assertEqual(len(receiver.local_guests), 2)
            for guest in receiver.local_guests:
                guest.timer.stop()
                guest.root.setX(guest.display.availableGeometry().center().x())
        path = self.root / "信.txt"
        path.write_bytes(b"delivery")
        self.drop(sender.home, [path])
        sender.files.parcels[0].shelf.clicked.emit()
        self.until(lambda: receiver.guests and receiver.files.parcels[0].state == "received")
        return sender, receiver, next(iter(receiver.guests.values()))

    def test_file_delivery_can_temporarily_exceed_desktop_pet_limit(self):
        """验证满员时仍接收文件和送件角色，并安排一位单机访客走离。"""
        _, receiver, courier = self.send_until_portal_opens(full_receiver=True)
        self.assertEqual(courier.mode, "portal-enter")
        self.assertEqual(len(receiver.local_guests), 2)
        self.assertEqual(sum(guest.exit_direction is not None for guest in receiver.local_guests), 1)
        self.assertIs(receiver.files.parcels[0].pet, courier)
        self.assertEqual(receiver.files.parcels[0].paths[0].read_bytes(), b"delivery")

    def test_unclaimed_files_remain_available_when_courier_returns(self):
        """验证送件角色返回以后尚未领走的文件仍可从接收浮条取出。"""
        sender, receiver, guest = self.send_until_portal_opens()
        sender.courier_wait.setInterval(20)
        self.finish_portal(sender.home)
        self.finish_portal(guest)
        self.until(lambda: not receiver.guests and sender.home.mode == "portal-enter")
        self.assertEqual(guest.mode, "portal-exit")
        self.finish_portal(guest)
        self.finish_portal(sender.home)
        self.assertTrue(sender.home.isVisible() and receiver.home.isVisible())
        self.assertEqual(sender.home.mode, "walk")
        delivered, = receiver.files.parcels
        receiver.files.position()
        self.assertIsNotNone(delivered.landing_screen)
        self.assertTrue(delivered.shelf.isVisible())
        self.assertEqual(delivered.shelf.paths[0].read_bytes(), b"delivery")
        delivered.shelf.exported.emit()
        self.assertFalse(receiver.files.parcels)

    def test_sending_preempts_a_wall_visit_still_in_its_handshake(self):
        """验证发送文件会取消还在握手的普通碰墙出访。"""
        sender, receiver = self.desk("发件"), self.desk("收件")
        path = self.root / "文件.txt"
        path.write_bytes(b"wall handshake")
        with patch("deskpet.network.lan.random.random", return_value=0.):
            sender.home.wallHit.emit(1)
        self.assertIsNotNone(sender.net.pending)
        self.drop(sender.home, [path])
        item, = sender.files.parcels
        item.shelf.clicked.emit()
        self.assertIsNone(sender.net.pending)
        def hit_wall_while_dragging(*_):
            """在文件拖放的回调里模拟碰墙，制造尚未生效的普通串门。"""
            self.assertFalse(sender.home.rig.carrying)
            sender.home.wallHit.emit(1)
            self.assertIsNone(sender.net.pending)
            return Qt.IgnoreAction
        with patch.object(QDrag, "exec", hit_wall_while_dragging), patch("deskpet.network.lan.random.random", return_value=0.):
            item.shelf.start_drag()
        self.until(lambda: item.state == "dispatch" and receiver.guests)
        link, = receiver.guests
        self.assertEqual(link.offer.get("delivery"), item.job)
        sender.courier_wait.setInterval(20)
        self.finish_portal(sender.home)
        self.finish_portal(receiver.guests[link])
        self.until(lambda: not receiver.guests and sender.net.active is None)
        self.finish_portal(sender.home)
        self.assertTrue(sender.home.isVisible())
        self.assertEqual(receiver.files.parcels[0].paths[0].read_bytes(), path.read_bytes())

    def test_a_wall_notification_cannot_hop_a_courier_to_another_host(self):
        """验证送件角色碰墙时不能中途转访第三台设备。"""
        sender, receiver, guest = self.send_until_portal_opens()
        third = self.desk("邻居", paired=False)
        self.finish_portal(sender.home)
        self.finish_portal(guest)
        messages = []
        sender.net.active.packet.connect(lambda link, message: messages.append(message["type"]))
        with patch("deskpet.network.lan.random.random", return_value=0.), patch("deskpet.network.lan.random.choice", return_value=third.net.identity):
            receiver.net.guest_wall(guest.visit_link, 1, phase=.5)
            self.until(lambda: "wall" in messages)
        self.assertIsNone(sender.net.pending)
        self.assertEqual(sender.net.active.peer, receiver.net.identity)
        self.assertTrue(sender.courier_wait.isActive())
        sender.courier_wait.setInterval(20)
        self.until(lambda: sender.net.active is None and not receiver.guests)
        self.finish_portal(sender.home)
        self.assertTrue(sender.home.isVisible())

    def test_disconnect_during_departure_does_not_hide_pet_after_return(self):
        """验证出发阶段断线后，返回的桌宠仍会继续显示。"""
        sender, receiver, guest = self.send_until_portal_opens()
        self.assertEqual(sender.home.mode, "portal-exit")
        guest.visit_link.close()
        self.until(lambda: sender.net.active is None)
        self.finish_portal(sender.home)
        self.assertTrue(sender.home.isVisible())
        self.assertEqual(sender.home.mode, "walk")
        self.assertFalse(sender.files.parcels)
        self.assertTrue(receiver.files.parcels[0].paths[0].is_file())

    def test_offline_shelf_and_live_device_choice(self):
        """验证离线时文件保留在浮条中，在线待选设备会实时刷新。"""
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

    def test_missing_remote_grant_keeps_the_original_on_the_sender(self):
        """验证远端没有授权时，发送方仍保留原文件与可继续操作的浮条。"""
        sender, receiver = self.desk("发件"), self.desk("收件")
        receiver.files.trust.revoke(sender.net.identity)
        path = self.root / "备忘.txt"
        path.write_text("draft", encoding="utf-8")
        self.drop(sender.home, [path])
        item, = sender.files.parcels
        item.shelf.clicked.emit()
        self.until(lambda: item.state == "draft")
        self.assertEqual(item.paths, (path,))
        self.assertTrue(sender.home.rig.carrying)
        self.assertFalse(receiver.home.rig.carrying)
        self.assertFalse((self.root/"inbox").exists())
        self.assertIsNone(sender.net.active)

    def test_opt_in_autoaccepts_only_authenticated_sender_until_revoked(self):
        """验证有效互信自动接受已认证设备的文件，撤销后拒绝后续传输。"""
        clock = self.enterContext(patch("deskpet.network.file_trust.time", return_value=1_800_000_000.))
        sender, receiver, other = (self.desk(name, paired=False) for name in ("博士", "收件", "博士"))
        source = self.root / "note.txt"
        source.write_bytes(b"notes")
        receiver.settings.setValue("lan/trustedSenders/" + sender.net.identity, '["博士",1800000000]')
        self.assertFalse(receiver.files.trust.entries())

        def request(desk, peer):
            """为指定桌面发起互信申请，并等待对端显示邀请。"""
            dialog = desk.home.show_settings(network=True).trust
            dialog.refresh()
            matched = [dialog.online.item(i) for i in range(dialog.online.count())
                       if dialog.online.item(i).data(Qt.UserRole) == peer.net.identity]
            dialog.online.setCurrentItem(matched[0])
            dialog.add.click()
            self.until(lambda: peer.files.invitation is not None)
            return peer.files.invitation

        invitation = request(sender, receiver)
        sender.home.settings_dialog.close()
        pending = sender.home.show_settings(network=True).trust
        self.assertIn("等待对方确认", pending.result.text())
        self.assertFalse(pending.add.isEnabled())
        self.assertFalse(sender.files.trust.entries() or receiver.files.trust.entries())
        self.assertEqual(receiver.files.pairing.incoming.peer, sender.net.identity)
        invitation.allow.click()
        self.until(lambda: sender.files.trust.get(receiver.net.identity))
        sender.home.settings_dialog.close()
        dialog = sender.home.show_settings(network=True).trust
        self.assertNotIn(receiver.net.identity, [dialog.online.item(i).data(Qt.UserRole) for i in range(dialog.online.count())])
        sender.files.pairing.request(receiver.net.identity)
        self.assertIsNone(sender.files.pairing.outgoing)
        controls = receiver.home.show_settings(network=True).trust
        self.assertIsNone(receiver.files.trust.get(other.net.identity))
        reopened = TrustedDevices(QSettings(receiver.settings.fileName(), QSettings.IniFormat), lambda: receiver.net.identity)
        replaced_local = TrustedDevices(receiver.settings, lambda: "a" * 32)
        self.assertFalse(replaced_local.get(sender.net.identity))
        sender.net.rename("改名")
        clock.return_value += TRUST_LIFETIME - 1
        self.drop(sender.home, [source])
        parcel, = sender.files.parcels
        parcel.shelf.clicked.emit()
        self.until(lambda: receiver.files.parcels and receiver.files.parcels[0].state == "received")
        self.until(lambda: sender.files.trust.get(receiver.net.identity)[1] == clock.return_value)
        self.assertEqual(reopened.get(sender.net.identity), ("博士", clock.return_value))
        controls.devices.setCurrentRow(0)
        controls.revoke.click()
        self.assertIsNone(reopened.get(sender.net.identity))
        self.assertFalse(receiver.files.trusted_devices())
        self.until(lambda: sender.files.pairing.outgoing is None)
        request(receiver, sender).allow.click()
        self.until(lambda: receiver.files.trust.get(sender.net.identity))
        clock.return_value += TRUST_LIFETIME
        self.assertFalse(receiver.files.trusted_devices())
        self.assertFalse(sender.files.trusted_devices())

    def test_reject_or_disconnect_during_request_never_grants_file_access(self):
        """验证拒绝或断开未完成的申请都不会留下设备授权。"""
        sender, receiver = (self.desk(name, paired=False) for name in ("电脑 A", "电脑 B"))
        sender.files.pairing.request(receiver.net.identity)
        self.until(lambda: receiver.files.invitation)
        receiver.files.invitation.reject()
        self.until(lambda: sender.files.pairing.outgoing is None)
        self.assertFalse(sender.files.trust.entries() or receiver.files.trust.entries())

        receiver.files.pairing.request(sender.net.identity)
        self.until(lambda: sender.files.invitation)
        receiver.files.stop_network()
        sender.files.invitation.allow.click()
        self.until(lambda: sender.files.pairing.incoming is None)
        self.assertFalse(sender.files.trust.entries() or receiver.files.trust.entries())

    def test_wrong_server_certificate_cannot_generate_a_trust_prompt(self):
        """验证服务端证书不匹配时互信握手失败，不会弹出邀请。"""
        sender, receiver = (self.desk(name, paired=False) for name in ("同名", "同名"))
        receiver.net.file_identity.public = FileIdentity().public
        sender.files.pairing.request(receiver.net.identity)
        self.until(lambda: sender.files.pairing.outgoing is None)
        self.assertIsNone(receiver.files.invitation)
        self.assertFalse(sender.files.trust.entries() or receiver.files.trust.entries())

    def test_deferred_picker_never_sends_when_one_peer_remains(self):
        """验证等待显示的设备选择器在候选剩一台时不会自动发送。"""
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
            self.until(lambda: receiver.files.parcels and receiver.files.parcels[0].state == "received")
        self.assertEqual(item.peer, receiver.net.identity)
        received, = receiver.files.parcels[0].paths
        self.assertEqual(received.read_bytes(), path.read_bytes())
