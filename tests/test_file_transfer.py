import hashlib
import errno
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWidgets import QApplication

from deskpet.network import file_transfer as ft
from deskpet.network.file_identity import FileIdentity
from deskpet.network.lan import Roaming


class Network(QObject):
    filePull = Signal(str, str)
    fileStatusRequested = Signal(str)

    def __init__(self):
        super().__init__()
        self.file_identity = FileIdentity()
        self.identity = self.file_identity.id
        self.peers = {}

    def file_devices(self):
        return self.peers

    def local(self, address):
        return address.isLoopback()

    def request_file_pull(self, peer, key):
        self.other.filePull.emit(self.identity, key)

    def request_file_status(self, peer):
        self.other.fileStatusRequested.emit(self.identity)


class FileTransferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.shelf = self.folder / "shelf"
        self.left = Network()
        self.right = Network()
        self.left.other, self.right.other = self.right, self.left
        self.left_trust, self.right_trust = {self.right.identity}, {self.left.identity}
        self.tx = ft.FileTransfer(self.left, self.left_trust.__contains__)
        self.rx = ft.FileTransfer(self.right, self.right_trust.__contains__)
        self.addCleanup(self.tx.stop)
        self.addCleanup(self.rx.stop)
        for service, net in ((self.tx,self.right),(self.rx,self.left)):
            port = service.start(QHostAddress.LocalHost)
            net.peers[service.net.identity] = SimpleNamespace(address=QHostAddress("127.0.0.1"), file_port=port)
        self.sent, self.saved, self.offers, self.errors = [], [], [], []
        self.tx.finished.connect(lambda key, files: self.sent.append(key))
        self.rx.finished.connect(lambda key, files: self.saved.append(files))
        self.rx.offered.connect(lambda key, who, files: self.offers.append((key, who, files)))
        self.tx.failed.connect(lambda *args: self.errors.append(args))

    def until(self, condition, seconds=8):
        deadline = time.monotonic()+seconds
        while not condition():
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail(f"timeout; errors={self.errors}, offers={self.offers}")
            time.sleep(.002)

    def send(self, paths):
        key = self.tx.send(self.right.identity, paths)
        self.until(lambda: self.offers)
        self.assertEqual(self.offers[0][0], key)
        self.assertFalse(self.shelf.exists())
        self.rx.accept(key, self.shelf)
        return key

    def test_multi_file_same_name_existing_and_empty(self):
        inputs = []
        for i, value in enumerate((b"spark", b"")):
            directory = self.folder / str(i)
            directory.mkdir()
            p = directory / "节拍.txt"
            p.write_bytes(value)
            inputs.append(p)
        key = self.send(inputs)
        self.until(lambda: key in self.sent and self.saved)
        self.assertEqual([p.read_bytes() for p in self.saved[0]], [b"spark", b""])
        self.assertEqual(len(set(self.saved[0])), 2)
        self.assertFalse(self.errors)

    def test_progress_is_rate_limited_across_file_boundaries(self):
        inputs = []
        for i in range(64):
            path = self.folder / str(i)
            path.write_bytes(b"x")
            inputs.append(path)
        updates = {}
        for service in (self.tx, self.rx):
            updates[service] = []
            service.progress.connect(lambda key, done, total, events=updates[service]: events.append((done, total)))
        began = time.monotonic()
        key = self.send(inputs)
        self.until(lambda: key in self.sent and self.saved)
        elapsed = time.monotonic() - began
        for events in updates.values():
            self.assertEqual(events[0], (0, len(inputs)))
            self.assertEqual(events[-1], (len(inputs), len(inputs)))
            self.assertLessEqual(len(events), 2 + int(elapsed / .12))

    def test_size_limit_and_decline(self):
        p = self.folder / "limit"
        with p.open("wb") as f:
            f.truncate(ft.MAX_FILE_SIZE+1)
        with self.assertRaises(ValueError):
            self.tx.send(self.right.identity, [p])
        p.write_bytes(b"1")
        key = self.tx.send(self.right.identity, [p])
        self.until(lambda: self.offers)
        self.rx.reject(key)
        self.until(lambda: self.errors)
        self.assertFalse(self.shelf.exists())
        self.assertFalse(self.sent)

    def test_download_volume_without_hard_links_and_existing_destination(self):
        incoming = self.folder / "文件.txt"
        incoming.write_text("第二份", encoding="utf-8")
        self.shelf.mkdir()
        (self.shelf / incoming.name).write_text("第一份", encoding="utf-8")
        with patch("deskpet.network.file_transfer.os.link", side_effect=OSError(errno.ENOTSUP, "no hard links")):
            key = self.tx.send(self.right.identity, [incoming])
            self.until(lambda: self.offers)
            self.rx.accept(key, self.shelf)
            self.until(lambda: key in self.sent and self.saved)
        self.assertEqual((self.shelf / incoming.name).read_text(encoding="utf-8"), "第一份")
        self.assertEqual(self.saved[0][0].read_text(encoding="utf-8"), "第二份")
        self.assertNotEqual(self.saved[0][0].name, incoming.name)

    def test_selected_id_must_match_certificate_before_upload(self):
        p = self.folder / "note.txt"
        p.write_text("note", encoding="utf-8")
        hashing = threading.Event()
        resume = threading.Event()
        digest = ft._digest

        def delayed_digest(path, job):
            hashing.set()
            if not resume.wait(5):
                raise TimeoutError()
            return digest(path, job)

        with patch("deskpet.network.file_transfer._digest", side_effect=delayed_digest):
            key = self.tx.send(self.right.identity, [p])
            self.until(hashing.is_set)
            # Discovery still has the chosen ID and address, but this listener
            # now presents a different certificate.
            self.right.file_identity.public = FileIdentity().public
            resume.set()
            self.until(lambda: self.errors)
        self.assertEqual(self.errors[-1][0], key)
        self.assertFalse(self.errors[-1][2])
        self.assertFalse(self.offers)
        self.assertFalse(self.rx.jobs)

    def test_reconnect_requires_original_certificate_private_key(self):
        p = self.folder / "note.txt"
        p.write_text("note", encoding="utf-8")
        key = self.tx.send(self.right.identity, [p])
        self.until(lambda: self.offers)
        self.tx.jobs[key].socket.shutdown(socket.SHUT_RDWR)
        self.until(lambda: self.tx.jobs[key].state == "retrying")
        # Keep the original advertised certificate. A replacement endpoint
        # without its private key cannot resume this accepted batch.
        self.right.file_identity._chain = FileIdentity()._chain
        self.until(lambda: self.errors)
        self.assertFalse(self.errors[-1][2])
        self.assertFalse(self.saved or self.sent)
        self.assertEqual(len(self.offers), 1)

    def test_missing_grant_blocks_manifest_and_reverse_request(self):
        path = self.folder / "private.txt"
        path.write_bytes(b"local only")
        self.left_trust.clear()
        with self.assertRaises(ValueError):
            self.tx.send(self.right.identity, [path])
        self.left_trust.add(self.right.identity)
        self.right_trust.clear()
        self.rx.connect_back(self.left.identity, "0"*32)
        self.assertFalse(self.rx.jobs)
        with patch.object(self.tx, "_upload", wraps=self.tx._upload) as upload:
            key = self.tx.send(self.right.identity, [path])
            self.until(lambda: self.errors)
            upload.assert_not_called()
        self.assertEqual(self.errors[-1][0], key)
        self.assertFalse(self.errors[-1][2])
        self.assertFalse(self.offers or self.rx.jobs or self.shelf.exists())

    def test_reverse_connection(self):
        # The advertised incoming port is unreachable on just the receiver side.
        self.left.peers[self.right.identity].file_port = 1
        p = self.folder / "reverse"
        p.write_bytes(b"reverse connection")
        key = self.send([p])
        self.until(lambda: key in self.sent and self.saved)
        self.assertEqual(self.saved[0][0].read_bytes(), p.read_bytes())

    def test_reverse_connection_checks_recipient_client_certificate(self):
        self.left.peers[self.right.identity].file_port = 1
        self.right.file_identity._chain = FileIdentity()._chain
        p = self.folder / "reverse.txt"
        p.write_text("reverse", encoding="utf-8")
        with patch.object(self.tx, "_upload", wraps=self.tx._upload) as upload:
            key = self.tx.send(self.right.identity, [p])
            self.until(lambda: self.tx.jobs[key].tries > 0)
            upload.assert_not_called()
        self.assertFalse(self.saved or self.offers)

    def test_socket_break_resumes_exact_offset_and_lost_final_ack_is_idempotent(self):
        p = self.folder / "音乐.bin"
        p.write_bytes(os.urandom(ft.CHUNK*9+431))
        records = []
        lost_ack = threading.Event()
        real_send = ft._send
        original_recv = ft._recv
        def cut_ack(sock, msg):
            if msg.get("type") == "next":
                records.append(msg["offset"])
            if msg == {"type": "received"} and not lost_ack.is_set():
                lost_ack.set()
                raise ConnectionResetError("lose first receipt")
            return real_send(sock, msg)
        def cut_body(sock, maximum=ft.MAX_HEADER):
            msg = original_recv(sock, maximum)
            if msg.get("type") == "next" and records == [0]:
                data = p.read_bytes()[:ft.CHUNK+391]
                sock.sendall(data)
                sock.shutdown(socket.SHUT_WR)
                raise ConnectionResetError("interrupt body")
            return msg
        with patch("deskpet.network.file_transfer._send", side_effect=cut_ack), patch("deskpet.network.file_transfer._recv", side_effect=cut_body):
            key = self.send([p])
            self.until(lambda: key in self.sent and self.saved, 15)
        self.assertEqual(records, [0, ft.CHUNK+391])
        self.assertTrue(lost_ack.is_set())
        self.assertEqual(len(self.offers), 1)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual([f for f in self.shelf.iterdir() if f.is_file()], self.saved[0])
        self.assertEqual(hashlib.sha256(self.saved[0][0].read_bytes()).digest(), hashlib.sha256(p.read_bytes()).digest())

    def test_checksum_mismatch_never_publishes(self):
        good = self.folder / "complete"
        good.write_bytes(b"good")
        p = self.folder / "changed"
        p.write_bytes(b"12345")
        unrelated = self.shelf / ft.STAGING / "other-batch" / "0"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_bytes(b"partial")
        key = self.tx.send(self.right.identity, [good, p])
        self.until(lambda: self.offers)
        p.write_bytes(b"54321")
        self.rx.accept(key, self.shelf)
        self.until(lambda: self.errors)
        self.assertFalse(self.saved)
        self.assertFalse(self.sent)
        self.assertFalse((self.shelf/p.name).exists())
        self.assertFalse((self.shelf/good.name).exists())
        self.assertEqual(list((self.shelf/ft.STAGING).iterdir()), [unrelated.parent])
        self.assertEqual(unrelated.read_bytes(), b"partial")

    def test_hidden_files_keep_their_original_names_after_transfer(self):
        paths = [self.folder / name for name in (".env", ".gitignore", ".env.local")]
        for path in paths:
            path.write_bytes(path.name.encode())
        key = self.send(paths)
        self.until(lambda: key in self.sent and self.saved)
        self.assertEqual(self.saved[0], [self.shelf / p.name for p in paths])

    def test_cancel_during_confirmation_closes_both_jobs(self):
        p = self.folder / "cancel"
        p.write_text("test", encoding="utf-8")
        key = self.tx.send(self.right.identity, [p])
        self.until(lambda: self.offers)
        # Even a hint naming the actual sender only queries its authenticated
        # status. At this point neither party has cancelled this offer.
        self.right.fileStatusRequested.emit(self.left.identity)
        self.until(lambda: key not in self.rx._checking)
        self.assertIn(key, self.rx.jobs)
        self.tx.cancel(key)
        self.until(lambda: not self.tx.jobs and not self.rx.jobs)
        self.right.filePull.emit(self.left.identity, key)
        self.assertNotIn(key, self.rx.jobs)
        self.assertFalse(self.shelf.exists())
        self.assertFalse(self.sent)

    def test_status_check_without_verified_connection_preserves_offer(self):
        path = self.folder / "待确认.txt"
        path.touch()
        key = self.tx.send(self.right.identity, [path])
        self.until(lambda: self.offers)
        with patch("deskpet.network.file_transfer._secure_client", side_effect=ft.InvalidOffer("无法验证设备")) as handshake:
            self.right.fileStatusRequested.emit(self.left.identity)
            self.until(lambda: key not in self.rx._checking)
            handshake.assert_called_once()
        self.assertIn(key, self.rx.jobs)
        self.assertFalse(self.rx.jobs[key].decision.is_set())
        self.rx.reject(key)

    def test_reverse_cancel_checks_status_over_tls_before_closing_offer(self):
        self.left.peers[self.right.identity].file_port = 1
        p = self.folder / "reverse-cancel"
        p.touch()
        key = self.tx.send(self.right.identity, [p])
        self.until(lambda: self.offers)
        with patch.object(self.left, "request_file_status", wraps=self.left.request_file_status) as hint:
            self.tx.cancel(key)
            self.until(lambda: key not in self.rx.jobs)
            hint.assert_called_with(self.right.identity)
        self.assertFalse(self.shelf.exists())

    def test_cancel_after_consent_removes_receivers_staged_files(self):
        p = self.folder / "途中.bin"
        p.write_bytes(os.urandom(ft.CHUNK))
        staged, resume = threading.Event(), threading.Event()
        real_send = ft._send
        def pause_at_first_part(sock, msg):
            if msg.get("type") == "next":
                staged.set()
                resume.wait(8)
            real_send(sock, msg)
        with patch("deskpet.network.file_transfer._send", side_effect=pause_at_first_part):
            key = self.send([p])
            try:
                self.until(staged.is_set)
                self.tx.cancel(key)
                self.until(lambda: key not in self.rx.jobs)
            finally:
                resume.set()
            self.until(lambda: not any((self.shelf / ft.STAGING).iterdir()))
        self.assertFalse((self.shelf / p.name).exists())

    def test_status_hint_can_travel_over_udp_or_an_existing_visit_link(self):
        peers = [Roaming("甲"), Roaming("乙")]
        for peer in peers:
            peer.local_networks = lambda: []
            peer.start(QHostAddress.LocalHost, 0)
            peer.file_port = 12345
            self.addCleanup(peer.stop)
        sender, receiver = peers
        sender.announce(QHostAddress.LocalHost, receiver.udp.localPort())
        self.until(lambda: all(p.file_devices() for p in peers))
        observed = []
        receiver.fileStatusRequested.connect(observed.append)
        sender.request_file_status(receiver.identity)
        self.until(lambda: observed)
        sender.pulse()
        self.until(lambda: sender.file_links() and receiver.file_links())
        with patch.object(sender, "announce", side_effect=AssertionError("expected the open control socket")):
            sender.request_file_status(receiver.identity)
            self.until(lambda: len(observed) == 2)
        self.assertEqual(observed, [sender.identity, sender.identity])

    def test_new_batch_after_restart_uses_partial_only_after_consent(self):
        p = self.folder / "resume"
        data = os.urandom(ft.CHUNK*3)
        p.write_bytes(data)
        prefix = 123456
        real_recv = ft._recv
        def interrupt(sock, maximum=ft.MAX_HEADER):
            msg = real_recv(sock, maximum)
            if msg.get("type") == "next":
                sock.sendall(data[:prefix])
                sock.shutdown(socket.SHUT_WR)
                raise ConnectionResetError()
            return msg
        with patch("deskpet.network.file_transfer._recv", side_effect=interrupt):
            first = self.send([p])
            self.until(lambda: self.rx.jobs[first].state == "paused")
            self.rx.stop()
            self.tx.stop()
        for service, net in ((self.tx, self.right), (self.rx, self.left)):
            net.peers[service.net.identity].file_port = service.start(QHostAddress.LocalHost)
        self.offers.clear()
        offsets = []
        real_send = ft._send
        def observe(sock, msg):
            if msg.get("type") == "next":
                offsets.append(msg["offset"])
            return real_send(sock, msg)
        with patch("deskpet.network.file_transfer._send", side_effect=observe):
            second = self.tx.send(self.right.identity, [p])
            self.until(lambda: self.offers)
            self.assertNotEqual(first, second)
            self.assertFalse(offsets)
            self.rx.accept(second, self.shelf)
            self.until(lambda: second in self.sent and self.saved)
        self.assertEqual(offsets, [prefix])
        self.assertEqual(self.saved[0][0].read_bytes(), data)

    def test_names_are_cross_platform_and_never_paths(self):
        for unsafe in (".", "..", "../escape", "C:\\escape", "LPT2.txt", "NUL", "AUX .txt",
                       ".deskpet-partials", ".DESKPET-PARTIALS ", "inval\n"):
            self.assertNotEqual(ft.safe_name(unsafe), unsafe)
            with self.assertRaises(ValueError):
                ft._validate_manifest([[unsafe, 1, "0"*64]])
