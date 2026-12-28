"""Exercise only local sockets, including one mutually authenticated TLS pair."""
import concurrent.futures
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from deskpet.network.direct_channel import CONTROL_BURST, DirectChannel, MAX_TEXT, RECEIVE_TIMEOUT
from deskpet.network.file_identity import FileIdentity
from deskpet.network.file_transfer import CHUNK, MAX_FILE_SIZE, _recv, _send


def secure_pair():
    left, right = FileIdentity(), FileIdentity()
    a, b = socket.socketpair()
    with a, b, concurrent.futures.ThreadPoolExecutor(1) as pool:
        a.settimeout(5)
        b.settimeout(5)
        server = pool.submit(left.secure_socket, a, right.public, right.id, server=True)
        client = right.secure_socket(b, left.public, left.id, server=False)
        return server.result(), client


class Peer:
    def __init__(self, sock):
        self.events = []
        self.error = None
        self.channel = DirectChannel(sock, lambda kind, value: self.events.append((kind, value)))
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            self.channel.run()
        except (ValueError, OSError) as exc:
            self.error = exc

    def stop(self):
        self.channel.close()
        self.thread.join(3)
        if self.thread.is_alive():
            raise AssertionError("Channel failed to stop")

    def wait(self, kind, n=1):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            results = [v for k, v in self.events if k == kind]
            if len(results) >= n:
                return results[n-1]
            if not self.thread.is_alive():
                break
            time.sleep(.005)
        raise AssertionError((kind, self.events, self.error))


class DirectChannelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "收件"
        self.source = self.root / "节拍.txt"

    def peer(self, sock):
        peer = Peer(sock)
        self.addCleanup(peer.stop)
        return peer

    def raw(self):
        a, b = socket.socketpair()
        b.settimeout(3)
        self.addCleanup(b.close)
        return self.peer(a), b

    def test_tls_chat_and_bidirectional_files(self):
        a, b = secure_pair()
        left, right = self.peer(a), self.peer(b)
        left.channel.send_text("你好 🌸")
        self.assertEqual(right.wait("message"), "你好 🌸")
        self.assertEqual(left.wait("sent"), "你好 🌸")
        with self.assertRaises(ValueError):
            left.channel.send_text("0" * (MAX_TEXT + 1))
        self.source.write_bytes(b"x" * (CHUNK * 3 + 5))
        left.channel.send_file(self.source)
        self.assertEqual(right.wait("offer"), (self.source.name, CHUNK * 3 + 5))
        self.assertFalse(self.folder.exists())
        right.channel.send_text("收到")
        self.assertEqual(left.wait("message"), "收到")
        right.channel.answer(True, self.folder)
        path = Path(right.wait("received"))
        self.assertEqual(path, self.folder / self.source.name)
        self.assertEqual(path.read_bytes(), self.source.read_bytes())
        self.assertFalse(left.wait("busy", 2))
        self.assertFalse(right.wait("busy", 2))
        path.write_bytes(b"")
        right.channel.send_file(path)
        self.assertEqual(left.wait("offer"), (path.name, 0))
        left.channel.answer(True, self.root)
        saved = Path(left.wait("received"))
        self.assertEqual(saved.read_bytes(), b"")
        self.assertNotEqual(saved, self.source)
        self.assertEqual(self.source.stat().st_size, CHUNK * 3 + 5)
        self.assertFalse(right.wait("busy", 4))

    def test_reject_still_allows_chat(self):
        a, b = socket.socketpair()
        left, right = self.peer(a), self.peer(b)
        self.source.write_bytes(b"private")
        left.channel.send_file(self.source)
        right.wait("offer")
        right.channel.answer(False)
        self.assertFalse(left.wait("busy", 2))
        self.assertFalse(self.folder.exists())
        left.channel.send_text("ok")
        self.assertEqual(right.wait("message"), "ok")

    @patch("deskpet.network.direct_channel.time")
    def test_floods_stop_before_more_ui_events(self, clock):
        clock.monotonic.return_value = 0.
        for frame, budget, event in (
                (dict(type="text", text="x"), CONTROL_BURST, "message"),
                (dict(type="offer", name="empty.txt", size=0), CONTROL_BURST // 4, "offer")):
            with self.subTest(frame=frame):
                peer, raw = self.raw()
                for n in range(budget):
                    _send(raw, frame)
                    peer.wait(event, n + 1)
                    if event == "offer":
                        peer.channel.answer(False)
                        self.assertEqual(_recv(raw), {"type": "decline"})
                _send(raw, frame)
                peer.thread.join(2)
                self.assertIsInstance(peer.error, ValueError)
                self.assertIn("过于频繁", str(peer.error))
                self.assertEqual(sum(kind == event for kind, _ in peer.events), budget)

    @patch("deskpet.network.direct_channel.time")
    def test_unidirectional_file_outlasts_receive_timeout(self, clock):
        clock.monotonic.return_value = 0.
        a, b = socket.socketpair()
        left, right = self.peer(a), self.peer(b)
        emit = right.channel.emit

        def advance(kind, value):
            if kind == "progress":
                clock.monotonic.return_value += 26.
            emit(kind, value)

        right.channel.emit = advance
        self.source.write_bytes(b"x" * (6 * CHUNK))
        with patch("deskpet.network.direct_channel._send", wraps=_send) as send:
            left.channel.send_file(self.source)
            right.wait("offer")
            right.channel.answer(True, self.folder)
            saved = Path(right.wait("received"))
            self.assertFalse(left.wait("busy", 2))
            self.assertEqual(saved.read_bytes(), self.source.read_bytes())
            self.assertGreater(clock.monotonic.return_value, RECEIVE_TIMEOUT)
            pings = {call.args[0] for call in send.call_args_list if call.args[1]["type"] == "ping"}
            self.assertEqual(pings, {a, b})

    def test_invalid_offers_never_reach_ui(self):
        for name, size in (("../escape", 1), (r"..\bad", 1), ("C:evil", 1), ("NUL", 1),
                           ("x", True), ("x", MAX_FILE_SIZE + 1), ("x", -1)):
            with self.subTest(name=name, size=size):
                peer, raw = self.raw()
                _send(raw, dict(type="offer", name=name, size=size))
                peer.thread.join(2)
                self.assertIsInstance(peer.error, ValueError)
                self.assertFalse(peer.events)

    def test_unsolicited_data(self):
        peer, raw = self.raw()
        _send(raw, dict(type="offer", name="early", size=1))
        peer.wait("offer")
        _send(raw, dict(type="data", size=1))
        peer.thread.join(2)
        self.assertIsInstance(peer.error, ValueError)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_incomplete_invalid_and_oversized_chunks_are_cleaned(self):
        for mode in ("disconnected", "checksum", "too-large", "closed"):
            with self.subTest(mode=mode):
                peer, raw = self.raw()
                _send(raw, dict(type="offer", name="data.bin", size=4))
                peer.wait("offer")
                peer.channel.answer(True, self.folder)
                self.assertEqual(_recv(raw), {"type": "accept"})
                if mode == "too-large":
                    _send(raw, dict(type="data", size=5))
                else:
                    _send(raw, dict(type="data", size=4))
                    if mode == "checksum":
                        raw.sendall(b"test")
                        _send(raw, dict(type="end", sha256="0"*64))
                    elif mode == "closed":
                        raw.sendall(b"t")
                        peer.stop()
                    else:
                        raw.close()
                peer.thread.join(2)
                self.assertFalse(peer.thread.is_alive())
                self.assertEqual(list(self.folder.iterdir()), [])
                if mode in ("checksum", "too-large"):
                    self.assertIsInstance(peer.error, ValueError)


if __name__ == "__main__":
    unittest.main()
