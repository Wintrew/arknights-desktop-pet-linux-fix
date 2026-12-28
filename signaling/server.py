"""Two-party HTTPS rendezvous. Run independently of the desktop app and web stack."""
import argparse
import asyncio
from collections import OrderedDict
from http import HTTPStatus
from ipaddress import IPv6Address, IPv6Network
import json
import re
import ssl
import time


TTL = 300
MAX_ROOMS = 512
MAX_REQUESTS = 90  # Per source address, per minute.
MAX_SOURCES = 2048
MAX_HEADERS = 4096
MAX_BODY = 512
FIELDS = {"room", "side", "ip", "port", "id", "mac"}
UNICAST = IPv6Network("2000::/3")
# Keep consistent across Python versions, including 3.12's older address tables.
SPECIAL = tuple(map(IPv6Network, ("2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20")))


def valid_endpoint(data):
    """Only fixed-size identifiers and public, native IPv6 connection details."""
    if (not isinstance(data, dict) or data.keys() != FIELDS
            or data["side"] not in ("host", "guest")
            or type(data["port"]) is not int or not 1024 <= data["port"] <= 65535
            or not isinstance(data["ip"], str) or "%" in data["ip"] or "." in data["ip"]):
        return False
    for name, size in (("room", 64), ("mac", 64), ("id", 32)):
        value = data[name]
        if not isinstance(value, str) or len(value) != size or not re.fullmatch("[0-9a-f]+", value):
            return False
    try:
        ip = IPv6Address(data["ip"])
    except ValueError:
        return False
    return ip in UNICAST and ip.is_global and not any(ip in prefix for prefix in SPECIAL)


class Directory:
    """All state lives on one event loop. Polls never extend an invitation's lifetime."""

    def __init__(self):
        self.rooms = OrderedDict()
        self.requests = OrderedDict()
        self.active = 0

    def expire(self):
        now = time.monotonic()
        for table in (self.rooms, self.requests):
            while table and next(iter(table.values()))[0] <= now:
                table.popitem(last=False)

    def allow(self, source):
        self.expire()
        if source not in self.requests:
            if len(self.requests) >= MAX_SOURCES:
                return False
            self.requests[source] = [time.monotonic() + 60, 0]
        self.requests[source][1] += 1
        return self.requests[source][1] <= MAX_REQUESTS

    def meet(self, data):
        if not valid_endpoint(data):
            return 400, {}
        self.expire()
        room, side = data["room"], data["side"]
        if room not in self.rooms:
            if side != "host":
                return 404, {}
            if len(self.rooms) >= MAX_ROOMS:
                return 503, {}
            self.rooms[room] = (time.monotonic() + TTL, {})
        entries = self.rooms[room][1]
        peer = entries.get("host" if side == "guest" else "guest")
        if (side in entries and entries[side] != data) or (peer and peer["id"] == data["id"]):
            return 409, {}
        entries[side] = data
        return 200, {"peer": peer}


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


async def request(reader, directory):
    block = await reader.readuntil(b"\r\n\r\n")
    if len(block) > MAX_HEADERS:
        return 431, {}
    line, *lines = block[:-4].split(b"\r\n")
    headers = {}
    for field in lines:
        name, separator, value = field.partition(b":")
        name = name.lower()
        if (not separator or name in headers or not re.fullmatch(rb"[a-z0-9-]+", name)
                or not re.fullmatch(rb"[\x20-\x7e]*", value)):
            return 400, {}
        headers[name] = value.strip().lower()
    if not headers.get(b"host") or any(k in headers for k in (b"transfer-encoding", b"content-encoding", b"expect")):
        return 400, {}
    size = headers.get(b"content-length")
    if line == b"GET /health HTTP/1.1":
        return (200, {"ok": True}) if size in (None, b"0") else (400, {})
    if line != b"POST /v1/meet HTTP/1.1":
        return 404, {}
    if not re.fullmatch(rb"application/json(?:; *charset=utf-8)?", headers.get(b"content-type", b"")):
        return 415, {}
    if size is None or not re.fullmatch(b"[1-9][0-9]{0,8}", size):
        return 400, {}
    if int(size) > MAX_BODY:
        return 413, {}
    body = await reader.readexactly(int(size))
    return directory.meet(json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields))


async def handle(reader, writer, directory):
    directory.active += 1
    try:
        source = writer.get_extra_info("peername")[0]
        if directory.active > 128 or not directory.allow(source):
            status, result = 429, {}
        else:
            try:
                async with asyncio.timeout(5):
                    status, result = await request(reader, directory)
            except asyncio.LimitOverrunError:
                status, result = 431, {}
            except (ValueError, RecursionError, asyncio.IncompleteReadError):
                status, result = 400, {}
            except TimeoutError:
                status, result = 408, {}
        body = json.dumps(result, separators=(",", ":")).encode("ascii")
        response = (f"HTTP/1.1 {status} {HTTPStatus(status).phrase}\r\n"
                    f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                    "Connection: close\r\nCache-Control: no-store\r\n\r\n")
        writer.write(response.encode("ascii") + body)
        await asyncio.wait_for(writer.drain(), timeout=2)
    except OSError:
        pass
    finally:
        directory.active -= 1
        writer.close()


async def serve(args):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(args.cert, args.key)
    directory = Directory()
    server = await asyncio.start_server(
        lambda r, w: handle(r, w, directory), args.bind, args.port, ssl=context,
        limit=MAX_HEADERS, ssl_handshake_timeout=5, ssl_shutdown_timeout=2,
    )
    async with server:
        while True:
            await asyncio.sleep(5)
            directory.expire()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=45940)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    try:
        asyncio.run(serve(parser.parse_args()))
    except KeyboardInterrupt:
        pass
