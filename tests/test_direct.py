import concurrent.futures
import secrets
import socket
import threading
import unittest
from unittest.mock import Mock, patch

from deskpet.network import direct
from deskpet.network.file_identity import FileIdentity
from signaling.server import Directory


class InvitationTest(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_bytes(16)
        self.host = direct.ticket(self.secret, "host", "240e:1::1", "a"*32)
        self.guest = direct.ticket(self.secret, "guest", "240e:2::2", "b"*32)

    def test_invitation_round_trip(self):
        code = direct.encode_code(self.secret)
        self.assertEqual(len(code), 26)
        self.assertEqual(direct.decode_code(" "+code.lower()+"\n"), self.secret)
        self.assertNotIn(code, str(self.host))
        for bad in ("", code[:-1], code + "A", "A"*25 + "B", "0"*26):
            with self.assertRaises(ValueError):
                direct.decode_code(bad)

    def test_ticket_authentication_and_server_compatibility(self):
        rooms = Directory()
        self.assertEqual(rooms.meet(self.host), (200, {"peer": None}))
        self.assertEqual(rooms.meet(self.guest), (200, {"peer": self.host}))
        result = rooms.meet(self.host)[1]["peer"]
        self.assertEqual(direct.verify_peer(self.secret, self.host, result), self.guest)
        for change in ({"ip": "240e:3::3"}, {"side": "host"}, {"port": 45940}, {"id": "c"*32},
                       {"mac": "0"*64}, {"room": "f"*64}, {"file": "secret"}, {"ip": "::1"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                direct.verify_peer(self.secret, self.host, dict(result, **change))
        for ip in ("::1", "fd00::1", "ff02::1", "fe80::1%wlan", "2001:db8::1", "2002::1", "192.0.2.1"):
            self.assertFalse(direct.public_ipv6(ip))

    def test_lost_reply_reuses_same_ticket(self):
        service, stop, emit = Mock(), Mock(), Mock()
        stop.is_set.return_value = False
        service.meet.side_effect = [None, direct.Unreachable(), self.guest]
        result = direct.negotiate(service, self.host, self.secret, stop, emit)
        self.assertEqual(result, self.guest)
        emit.assert_any_call("code", direct.encode_code(self.secret))
        self.assertEqual(service.meet.call_count, 3)
        for call in service.meet.call_args_list:
            self.assertEqual(call.args, (self.host,))
        stop.is_set.return_value = True
        with self.assertRaises(ValueError):
            direct.negotiate(service, self.host, self.secret, stop, emit)
        self.assertEqual(service.meet.call_count, 3)

    def test_bad_certificate_identity_aborts_handshake(self):
        identity = FileIdentity()
        left, right = socket.socketpair()
        with left, right:
            direct._send(left, {"cert": identity.public})
            with self.assertRaises(ValueError):
                direct.authenticate(right, identity, "f"*32, server=True)

    @unittest.skipUnless(socket.has_ipv6, "requires an IPv6 loopback interface")
    def test_ipv6_and_mutual_tls_in_both_directions(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse), direct.peer_socket() as a, direct.peer_socket() as b:
                try:
                    a.bind(("::1", 0))
                    b.bind(("::1", 0))
                except OSError as error:
                    self.skipTest(str(error))
                left, right = FileIdentity(), FileIdentity()
                host = dict(side="host", ip="::1", id=left.id, port=a.getsockname()[1])
                guest = dict(side="guest", ip="::1", id=right.id, port=b.getsockname()[1])
                args = threading.Event(), Mock(), Mock()
                # A zero first phase forces the reverse path without modifying host firewall rules.
                phases = ((True, 0), (False, 4)) if reverse else ((True, 4), (False, 4))
                with patch.object(direct, "connection_phases", side_effect=lambda h: [
                        (inbound if h else not inbound, seconds) for inbound, seconds in phases]):
                    with concurrent.futures.ThreadPoolExecutor(2) as pool:
                        tx = pool.submit(direct.connect_peer, a, left, host, guest, *args)
                        rx = pool.submit(direct.connect_peer, b, right, guest, host, *args)
                        with tx.result(timeout=10) as sender, rx.result(timeout=10) as receiver:
                            self.assertEqual(sender.version(), "TLSv1.3")
                            self.assertEqual(sender.server_side, not reverse)
                            direct._send(sender, {"hello": "你好"})
                            self.assertEqual(direct._recv(receiver), {"hello": "你好"})
                            direct._send(receiver, {"reply": "ok"})
                            self.assertEqual(direct._recv(sender), {"reply": "ok"})
