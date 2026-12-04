"""Request mutual file trust on a dedicated, certificate-pinned TLS exchange."""
from dataclasses import dataclass
import socket
import time
import uuid

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QHostAddress

from deskpet.network.file_transfer import _close, _recv, _reply_and_close, _secure_client, _send, _thread
from deskpet.network.lan import clean_name, node_id


@dataclass
class Request:
    peer: str
    name: str
    nonce: str
    sock: socket.socket
    deciding: bool = False


class DevicePairing(QObject):
    invitation = Signal(object)
    dismissed = Signal(object)
    status = Signal(str)
    changed = Signal()

    def __init__(self, transport, trust):
        super().__init__(transport)
        self.transport, self.net, self.trust = transport, transport.net, trust
        self.incoming = self.outgoing = None
        self.next_prompt = 0.
        self.cooldown = {}
        transport.pair_received = self.receive

    def request(self, peer):
        route = self.net.file_devices().get(peer)
        if (self.outgoing or not self.transport.listener or not route or peer == self.net.identity
                or self.trust.get(peer) or (self.incoming and self.incoming.peer == peer)):
            return
        identity = self.net.file_identity
        local_name = self.net.name
        addr = QHostAddress(route.address.toIPv4Address()).toString(), route.file_port
        req = Request(peer, route.name, uuid.uuid4().hex, socket.socket())
        self.outgoing = req
        self.status.emit(f"等待 {req.name} 确认 · {req.peer}")
        def exchange():
            outcome = "连接失败或申请超时。可以请对方从设置里向本机发起申请。"
            ok = False
            try:
                with req.sock as raw:
                    raw.settimeout(5)
                    raw.connect(addr)
                    with _secure_client(raw, identity, peer, pairing=True) as tls:
                        envelope = dict(src=identity.id, dst=peer, nonce=req.nonce)
                        expected = dict(src=peer, dst=identity.id, nonce=req.nonce)
                        _send(tls, dict(type="pair-request", name=local_name, **envelope))
                        tls.settimeout(65)
                        result = _recv(tls, 1024)
                        if result == dict(type="pair-approve", name=req.name, **expected):
                            _send(tls, dict(type="pair-ack", **envelope))
                            ok = _recv(tls, 1024) == dict(type="paired", **expected)
                        elif result == dict(type="pair-decline", **expected):
                            outcome = "对方未同意，或暂时无法处理申请。"
            except (OSError, ValueError):
                pass
            def finish():
                if self.outgoing is req:
                    self.outgoing = None
                    if ok and self.net.identity == identity.id:
                        self.trust.grant(peer, req.name)
                        self.changed.emit()
                        self.status.emit("已与 " + req.name + " 建立文件传输信任。")
                    else:
                        self.status.emit(outcome)
            self.transport._post(finish)
        _thread(exchange)

    def receive(self, tls, peer, message):
        remote = self.net.file_devices().get(peer)
        nonce = message.get("nonce")
        name = clean_name(message.get("name"))
        if (not remote or not name or message.get("type") != "pair-request" or not node_id(nonce)
                or message.get("dst") != self.net.identity or message.get("src") != peer):
            _close(tls)
            return
        now = time.monotonic()
        self.cooldown = {p: t for p, t in self.cooldown.items() if t > now}
        if self.incoming or now < self.next_prompt or peer in self.cooldown:
            _thread(_reply_and_close, tls, dict(type="pair-decline", src=self.net.identity, dst=peer, nonce=nonce))
            return
        self.next_prompt = now + 3
        self.cooldown[peer] = now + 30
        req = self.incoming = Request(peer, name, nonce, tls)
        QTimer.singleShot(60000, self, lambda: self.answer(req, False))
        self.invitation.emit(req)

    def answer(self, req, allowed):
        if self.incoming is not req or req.deciding:
            return
        req.deciding = True
        local, local_name = self.net.identity, self.net.name
        reply = dict(src=local, dst=req.peer, nonce=req.nonce)
        self.dismissed.emit(req)
        if not allowed:
            self.incoming = None
            _thread(_reply_and_close, req.sock, dict(type="pair-decline", **reply))
            return

        def confirm():
            ok = False
            try:
                req.sock.settimeout(5)
                _send(req.sock, dict(type="pair-approve", name=local_name, **reply))
                ack = _recv(req.sock, 1024)
                ok = ack == dict(type="pair-ack", src=req.peer, dst=local, nonce=req.nonce)
            except (OSError, ValueError):
                pass
            def finish():
                if self.incoming is not req:
                    return
                self.incoming = None
                if ok and local == self.net.identity:
                    self.trust.grant(req.peer, req.name)
                    self.changed.emit()
                    _thread(_reply_and_close, req.sock, dict(type="paired", **reply))
                else:
                    _close(req.sock)
            self.transport._post(finish)
        _thread(confirm)

    def cancel(self, peer=None):
        if self.outgoing and (peer is None or self.outgoing.peer == peer):
            req, self.outgoing = self.outgoing, None
            _close(req.sock)
            self.status.emit("申请已取消。")
        if self.incoming and (peer is None or self.incoming.peer == peer):
            req, self.incoming = self.incoming, None
            _close(req.sock)
            self.dismissed.emit(req)
