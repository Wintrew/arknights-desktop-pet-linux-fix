import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from signaling import server


HOST = dict(room="a" * 64, side="host", id="1" * 32, mac="b" * 64, ip="240e:1::1", port=45941)
GUEST = dict(HOST, side="guest", id="2" * 32, mac="c" * 64, ip="240e:2::2")


class DirectoryTest(unittest.TestCase):
    def setUp(self):
        self.directory = server.Directory()

    def test_exchange_and_immutable_slots(self):
        meet = self.directory.meet
        self.assertEqual(meet(GUEST), (404, {}))
        self.assertEqual(meet(HOST), (200, {"peer": None}))
        self.assertEqual(meet(dict(GUEST, id=HOST["id"])), (409, {}))
        self.assertEqual(meet(GUEST), (200, {"peer": HOST}))
        self.assertEqual(meet(dict(HOST, port=45942)), (409, {}))
        self.assertEqual(meet(dict(GUEST, mac="d" * 64)), (409, {}))
        self.assertEqual(meet(HOST), (200, {"peer": GUEST}))
        self.assertEqual(meet(GUEST), (200, {"peer": HOST}))

    def test_absolute_expiry_and_capacity(self):
        other = dict(HOST, room="e" * 64)
        with patch.object(server, "MAX_ROOMS", 1), patch.object(server.time, "monotonic") as clock:
            clock.return_value = 0
            self.assertEqual(self.directory.meet(HOST)[0], 200)
            clock.return_value = 299
            self.assertEqual(self.directory.meet(other)[0], 503)
            self.assertEqual(self.directory.meet(HOST)[0], 200)
            self.assertEqual(self.directory.meet(GUEST)[0], 200)
            clock.return_value = 300
            self.assertEqual(self.directory.meet(GUEST), (404, {}))
            self.assertEqual(self.directory.meet(other)[0], 200)

    def test_source_limits_and_expiry(self):
        with patch.object(server, "MAX_REQUESTS", 2), patch.object(server, "MAX_SOURCES", 2), \
                patch.object(server.time, "monotonic") as clock:
            clock.return_value = 0
            allow = self.directory.allow
            self.assertTrue(allow("a"))
            self.assertTrue(allow("a"))
            self.assertFalse(allow("a"))
            self.assertTrue(allow("b"))
            self.assertFalse(allow("c"))
            clock.return_value = 60
            self.assertTrue(allow("c"))
            self.assertTrue(allow("a"))

    def test_strict_public_ipv6_and_fields(self):
        for ip in ("::1", "::", "fe80::1", "fd00::1", "ff02::1", "2001:db8::1", "3fff::1",
                   "::ffff:192.0.2.1", "192.168.1.1", "2001::1", "2002:c000:0201::1",
                   "64:ff9b::a00:1", "240e::1%wifi", None, []):
            with self.subTest(ip=ip):
                self.assertEqual(self.directory.meet(dict(HOST, ip=ip)), (400, {}))
        for change in ({"extra": "filename"}, {"side": []}, {"mac": "A" * 64},
                       {"room": "a" * 63}, {"id": False}, {"port": 1023}, {"port": 65536},
                       {"port": True}, {"port": 45941.0}):
            with self.subTest(change=change):
                self.assertEqual(self.directory.meet(dict(HOST, **change)), (400, {}))
        self.assertFalse(self.directory.rooms)


class RequestTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = server.Directory()

    async def reply(self, request):
        reader = asyncio.StreamReader(limit=server.MAX_HEADERS)
        reader.feed_data(request)
        reader.feed_eof()
        writer = Mock(drain=AsyncMock())
        writer.get_extra_info.return_value = ("127.0.0.1", 1234)
        await server.handle(reader, writer, self.directory)
        writer.close.assert_called_once()
        raw = writer.write.call_args.args[0]
        headers, body = raw.split(b"\r\n\r\n")
        self.assertIn(b"Connection: close", headers)
        self.assertIn(b"Cache-Control: no-store", headers)
        self.assertIn(b"Content-Length: %d" % len(body), headers)
        return int(headers.split()[1]), json.loads(body)

    @staticmethod
    def post(body, extra=b""):
        return (b"POST /v1/meet HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
                + extra + b"Content-Length: %d\r\n\r\n" % len(body) + body)

    async def test_only_health_and_meet(self):
        self.assertEqual(await self.reply(b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n"),
                         (200, {"ok": True}))
        self.assertEqual(await self.reply(self.post(json.dumps(HOST).encode())), (200, {"peer": None}))
        self.assertEqual(await self.reply(self.post(json.dumps(GUEST).encode())), (200, {"peer": HOST}))
        self.assertEqual(await self.reply(b"GET /v1/meet HTTP/1.1\r\nHost: localhost\r\n\r\n"), (404, {}))
        self.assertEqual(await self.reply(self.post(b"{}").replace(b"/v1/meet", b"/upload")), (404, {}))

    async def test_malformed_requests_and_limits(self):
        body = json.dumps(HOST).encode()
        for request, status in (
            (self.post(body, b"transfer-encoding: chunked\r\n"), 400),
            (self.post(body, b"content-length: 0\r\n"), 400),
            (self.post(body).replace(b"application/json", b"text/plain"), 415),
            (self.post(body, b"X-Large: " + b"x" * server.MAX_HEADERS + b"\r\n"), 431),
            (self.post(b"{" + b'"side":"guest",' + body[1:]), 400),
            (self.post(body)[:-2], 400),
            (self.post(b"x" * (server.MAX_BODY + 1)), 413),
            (self.post(b"\xff"), 400),
            (self.post(b"[]"), 400),
        ):
            with self.subTest(status=status):
                self.assertEqual(await self.reply(request), (status, {}))
        self.assertFalse(self.directory.rooms)
