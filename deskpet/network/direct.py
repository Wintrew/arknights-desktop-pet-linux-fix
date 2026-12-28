"""Two-party IPv6 sessions. HTTPS exchanges endpoint tickets only."""
import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
from pathlib import Path
import re
import secrets
import socket
import ssl
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QNetworkInterface

from deskpet import ROOT
from deskpet.network.direct_channel import DirectChannel
from deskpet.network.file_identity import FileIdentity
from deskpet.network.file_transfer import _recv, _send


PEER_PORT = 45941
INVITE_SECONDS = 300
PROFILE = "deskpet-signaling.json"
UNICAST = ipaddress.IPv6Network("2000::/3")
SPECIAL = tuple(map(ipaddress.IPv6Network, ("2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20")))


def public_ipv6(address):
    """Accept only native public IPv6 addresses, without a scope or transition prefix."""
    if not isinstance(address, str) or "%" in address or "." in address:
        return False
    try:
        ip = ipaddress.IPv6Address(address)
    except ValueError:
        return False
    return ip in UNICAST and ip.is_global and not any(ip in block for block in SPECIAL)


def local_ipv6():
    """Ask the OS for the source route without sending a datagram. A VPN may select a link-local IP."""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as probe:
            probe.connect(("2400:3200::1", 443))
            selected = probe.getsockname()[0]
            if public_ipv6(selected):
                return selected
    except OSError:
        pass
    for interface in QNetworkInterface.allInterfaces():
        if not interface.flags() & QNetworkInterface.IsRunning:
            continue
        for entry in interface.addressEntries():
            address = entry.ip().toString()
            if public_ipv6(address) and not entry.preferredLifetime().hasExpired():
                return address
    raise ValueError("没有可用的公网 IPv6 地址。请检查当前网络和 VPN 设置。")


def encode_code(secret):
    return base64.b32encode(secret).decode("ascii").rstrip("=")


def decode_code(text):
    code = "".join(text.split()).upper()
    if re.fullmatch("[A-Z2-7]{26}", code):
        secret = base64.b32decode(code + "======")
        if encode_code(secret) == code:
            return secret
    raise ValueError("请粘贴完整的 26 位邀请码。")


def ticket(secret, side, address, identity, port=PEER_PORT):
    """Bind the ephemeral certificate and endpoint to the invitation, kept off the server."""
    room = hashlib.sha256(b"deskpet/meet/v1/" + secret).hexdigest()
    data = dict(room=room, side=side, ip=address, port=port, id=identity)
    body = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii")
    data["mac"] = hmac.digest(secret, body, "sha256").hex()
    return data


def verify_peer(secret, local, peer):
    if isinstance(peer, dict) and peer.keys() == local.keys():
        side = "guest" if local["side"] == "host" else "host"
        if (peer["side"] == side and peer["room"] == local["room"]
                and type(peer["port"]) is int and peer["port"] == PEER_PORT
                and public_ipv6(peer["ip"]) and peer["id"] != local["id"]
                and isinstance(peer["id"], str) and re.fullmatch("[0-9a-f]{32}", peer["id"])
                and isinstance(peer["mac"], str) and re.fullmatch("[0-9a-f]{64}", peer["mac"])):
            expected = ticket(secret, side, peer["ip"], peer["id"])
            if hmac.compare_digest(expected["mac"], peer["mac"]):
                return peer
    raise ValueError("邀请信息验证失败，已停止直连。请重新创建邀请。")


class Unreachable(ValueError):
    """An interrupted HTTPS exchange can be retried with the same ticket."""


class Signaling:
    """Use only the certificate supplied with this installation, with hostname checks enabled."""

    def __init__(self, profile=None):
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else ROOT / "build" / "ipv6-test"
        path = profile or base / PROFILE
        try:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
            self.host = str(ipaddress.IPv4Address(config["host"]))
            self.port = config["port"]
            if type(self.port) is not int or not 1024 <= self.port <= 65535:
                raise ValueError()
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.context.minimum_version = ssl.TLSVersion.TLSv1_3
            self.context.load_verify_locations(cadata=config["certificate"])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"缺少有效的协商配置。请检查 {path}。") from exc

    def meet(self, local):
        connection = http.client.HTTPSConnection(self.host, self.port, timeout=6, context=self.context)
        try:
            connection.request("POST", "/v1/meet", json.dumps(local), {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                reasons = {404: "邀请不存在或已过期。", 409: "邀请已被使用，请重新创建。",
                           429: "请求过于频繁，请稍后重试。", 503: "协商服务繁忙，请稍后重试。"}
                raise ValueError(reasons.get(response.status, f"协商失败（HTTP {response.status}）。"))
            raw = response.read(1025)
            if len(raw) <= 1024:
                data = json.loads(raw)
                if isinstance(data, dict) and data.keys() == {"peer"}:
                    return data["peer"]
            raise ValueError("协商服务返回了无效的连接信息。")
        except ssl.SSLCertVerificationError as exc:
            raise ValueError("协商服务器证书校验失败。请检查本机时间和协商配置。") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise Unreachable(f"无法连接协商服务器，请检查网络和 TCP {self.port} 端口。") from exc
        finally:
            connection.close()


def negotiate(service, local, secret, stop, emit):
    deadline = time.monotonic() + INVITE_SECONDS
    announced = False
    failures = 0
    while not stop.is_set() and time.monotonic() < deadline:
        try:
            peer = service.meet(local)
        except Unreachable:
            if failures >= 2:
                raise
            failures += 1
            emit("status", f"未收到协商回复，正在重试（{failures}/2）…")
            stop.wait(failures)
            continue
        if stop.is_set():
            break
        if peer is not None:
            return verify_peer(secret, local, peer)
        if (not announced or failures) and local["side"] == "host":
            emit("code", encode_code(secret))
            announced = True
        failures = 0
        stop.wait(2)
    raise ValueError("邀请已过期，请重新创建。")


def authenticate(raw, identity, peer_id, *, server):
    """The invitation authenticates the peer's certificate ID before either end exchanges data."""
    raw.settimeout(5)
    _send(raw, {"cert": identity.public})
    remote = _recv(raw, 4096)
    channel = identity.secure_socket(raw, remote.get("cert"), peer_id, server=server)
    try:
        # Confirm both TLS endpoints finished verifying the other's client/server certificate.
        _send(channel, {"ready": "deskpet/direct/1"})
        if _recv(channel, 128) != {"ready": "deskpet/direct/1"}:
            raise ValueError("对方不支持当前版本的直连协议。")
        return channel
    except Exception:
        channel.close()
        raise


def peer_socket():
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    return sock


def connection_phases(host):
    # Let the guest finish dialing before trying the reverse direction.
    # Its longer receive window also covers the host's next HTTPS poll.
    return ((True, 8), (False, 8)) if host else ((False, 6), (True, 14))


def connect_peer(listener, identity, local, peer, stop, emit, track):
    """The guest dials first. Reverse roles if only the guest can receive inbound TCP."""
    host = local["side"] == "host"
    target = peer["ip"], peer["port"]
    listener.listen(4)
    listener.settimeout(.25)
    for inbound, seconds in connection_phases(host):
        if inbound != host:
            emit("status", "正在尝试反向建立 IPv6 直连…")
        deadline = time.monotonic() + seconds
        while not stop.is_set() and time.monotonic() < deadline:
            if inbound:
                try:
                    sock, remote = listener.accept()
                except TimeoutError:
                    continue
                if ipaddress.IPv6Address(remote[0]) != ipaddress.IPv6Address(target[0]):
                    sock.close()
                    continue
            else:
                sock = peer_socket()
                track(sock)
                try:
                    sock.settimeout(2.5)
                    sock.bind((local["ip"], 0))
                    sock.connect(target)
                except OSError:
                    sock.close()
                    stop.wait(.3)
                    continue
            with sock:
                track(sock)
                if stop.is_set():
                    break
                try:
                    return authenticate(sock, identity, peer["id"], server=inbound)
                except OSError:
                    # A filtered path may accept TCP but never deliver a TLS reply.
                    stop.wait(.3)
                except ValueError as exc:
                    raise ValueError("对方未完成身份验证。请重新创建邀请。") from exc
    raise ValueError("IPv6 直连失败。请检查 VPN 和两端的网络，至少一方需要允许 TCP 45941 入站。")


class DirectSession(QObject):
    """One invitation, with one worker owning negotiation, handshake and TLS I/O."""
    notice = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stopped = threading.Event()
        self._worker = None
        self._listener = None
        self._pending = None
        self._channel = None

    def create(self):
        self._start("host", secrets.token_bytes(16))

    def join(self, code):
        self._start("guest", decode_code(code))

    def _start(self, side, secret):
        if self._worker or self._stopped.is_set():
            raise ValueError("请重新打开直连会话。")
        self._worker = threading.Thread(target=self._run, args=(side, secret), daemon=True)
        self._worker.start()

    def _emit(self, kind, value):
        if not self._stopped.is_set():
            try:
                self.notice.emit(kind, value)
            except RuntimeError:  # The dialog closed as the worker was finishing.
                self.stop()

    def _track(self, sock):
        self._pending = sock
        if self._stopped.is_set():
            sock.close()

    def _run(self, side, secret):
        reason = "对方已断开连接。"
        try:
            service = Signaling()
            identity = FileIdentity()  # A new identity per invitation. Do not expose the LAN ID.
            local = ticket(secret, side, local_ipv6(), identity.id)
            with peer_socket() as listener:
                self._listener = listener
                if self._stopped.is_set():
                    return
                if sys.platform != "win32":
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    listener.bind((local["ip"], local["port"]))
                except OSError as exc:
                    raise ValueError(f"本机无法使用 IPv6 TCP {PEER_PORT}，请检查地址或端口占用。") from exc
                peer = negotiate(service, local, secret, self._stopped, self._emit)
                self._emit("status", "已完成协商，正在建立 IPv6 直连…")
                secure = connect_peer(listener, identity, local, peer, self._stopped, self._emit, self._track)
            self._listener = self._pending = None
            with secure:
                self._channel = DirectChannel(secure, self._emit)
                if not self._stopped.is_set():
                    self._emit("connected", peer["id"])
                    self._channel.run()
        except ValueError as exc:
            reason = str(exc)
        except (ConnectionError, ssl.SSLEOFError):
            pass
        except OSError as exc:
            reason = f"直连已中断。{exc}"
        finally:
            self._channel = self._listener = self._pending = None
            self._emit("closed", reason)

    def _active(self):
        channel = self._channel
        if not channel or self._stopped.is_set():
            raise ValueError("请先建立直连。")
        return channel

    def send_text(self, text):
        self._active().send_text(text)

    def send_file(self, path):
        self._active().send_file(path)

    def answer(self, accept, directory=""):
        self._active().answer(accept, directory)

    def stop(self):
        self._stopped.set()
        listener, pending, channel = self._listener, self._pending, self._channel
        if listener is not None:
            listener.close()
        if pending is not None:
            try:
                pending.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            pending.close()
        if channel is not None:
            channel.close()
