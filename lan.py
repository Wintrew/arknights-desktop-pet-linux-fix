"""Local IPv4 discovery and owner-controlled desktop pet visits."""
from dataclasses import dataclass
import json
import random
import time
import uuid

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QHostAddress, QNetworkInterface, QTcpServer, QTcpSocket, QUdpSocket

from roster import ROSTER


DISCOVERY_PORT = 45932
PROTOCOL = "ark-desktop-pet/1"
TIMEOUT = 9.
MAX_FRAME = 1024


def clean_name(value):
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value if c.isprintable()).strip()[:32].strip()


def decode(data):
    try:
        value = json.loads(bytes(data).decode("utf-8"))
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def node_id(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


@dataclass
class Peer:
    address: QHostAddress
    port: int
    seen: float
    accepts_invites: bool = False
    retry_after: float = 0.


class Link(QObject):
    """One framed TCP connection represents one cancellable visit."""
    packet = Signal(object, object)
    ended = Signal(object)

    def __init__(self, sock, parent):
        super().__init__(parent)
        self.sock = sock
        sock.setParent(self)
        sock.setReadBufferSize(MAX_FRAME * 4)
        self.smooth_guest = False
        self.wait_for_handoff = False
        self.peer = ""
        self.offer = None
        self.standby = self.live = self.closed = False
        self.deadline = time.monotonic() + 5.
        sock.readyRead.connect(self.read)
        sock.disconnected.connect(self.close)
        sock.errorOccurred.connect(self.close)

    def send(self, kind, **values):
        if not self.closed:
            self.sock.write(encode(dict(type=kind, **values)) + b"\n")

    def read(self):
        while not self.closed and self.sock.canReadLine():
            line = self.sock.readLine(MAX_FRAME + 1)
            msg = decode(line) if line.endsWith(b"\n") else {}
            if not isinstance(msg.get("type"), str):
                self.close()
                return
            self.packet.emit(self, msg)
        if not self.closed and self.sock.bytesAvailable() >= MAX_FRAME:
            self.close()

    def close(self, *_):
        if not self.closed:
            self.closed = True
            self.sock.abort()
            self.ended.emit(self)
            self.deleteLater()


class Roaming(QObject):
    awayChanged = Signal(bool)
    visitorArrived = Signal(object, dict)
    visitorLeft = Signal(object)
    visitorRenamed = Signal(object, str)

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name = name
        self.identity = ""
        self.peers = {}
        self.incoming = set()
        self.inviting = {}  # Connections opened by us to welcome a visitor here.
        self.invited = {}   # Peers offering their own screens over a connected socket.
        self.active = self.pending = None
        self.return_direction = 0
        self.return_pose = {}
        self.departing = set()
        self.networks = []
        self.udp = QUdpSocket(self)
        self.server = QTcpServer(self)
        self.udp.readyRead.connect(self.discover)
        self.server.newConnection.connect(self.accept)
        self.timer = QTimer(self)
        self.timer.setInterval(1800)
        self.timer.timeout.connect(self.pulse)

    def start(self, address=QHostAddress.AnyIPv4, discovery_port=DISCOVERY_PORT):
        if self.identity:
            return
        flags = QUdpSocket.ShareAddress | QUdpSocket.ReuseAddressHint
        if not self.server.listen(address, 0):
            raise OSError(self.server.errorString())
        if not self.udp.bind(address, discovery_port, flags):
            self.server.close()
            raise OSError(self.udp.errorString())
        self.identity = uuid.uuid4().hex
        self.pulse()
        self.timer.start()

    def stop(self):
        self.identity = ""
        self.timer.stop()
        self.server.close()
        self.udp.close()
        self.recall()
        for link in (*self.incoming, *self.inviting.values(), *self.invited.values()):
            link.close()
        self.peers.clear()

    def local_networks(self):
        entries = []
        for interface in QNetworkInterface.allInterfaces():
            flags = interface.flags()
            if not flags & QNetworkInterface.IsUp:
                continue
            for entry in interface.addressEntries():
                ip, prefix = entry.ip(), entry.prefixLength()
                if ip.protocol() != QAbstractSocket.IPv4Protocol or ip.isLoopback() or not 0 < prefix <= 32:
                    continue
                # Some adapters expose a subnet but omit its broadcast address.
                if entry.broadcast().isNull() and flags & QNetworkInterface.CanBroadcast and prefix < 31:
                    entry.setBroadcast(QHostAddress(ip.toIPv4Address() | ((1 << (32-prefix))-1)))
                entries.append(entry)
        return entries

    def local(self, address):
        ipv4 = QHostAddress(address.toIPv4Address())
        return ipv4.isLoopback() or any(ipv4.isInSubnet(n.ip(), n.prefixLength()) for n in self.networks)

    def discover(self):
        while self.udp.hasPendingDatagrams():
            datagram = self.udp.receiveDatagram(MAX_FRAME)
            msg = decode(datagram.data())
            address = datagram.senderAddress()
            peer, port = msg.get("id"), msg.get("port")
            if (self.identity and msg.get("app") == PROTOCOL and node_id(peer) and peer != self.identity
                    and type(port) is int and 0 < port <= 65535 and self.local(address)
                    and (peer in self.peers or len(self.peers) < 256)):
                previous = self.peers.get(peer)
                retry_after = previous.retry_after if previous and previous.address == address else 0.
                self.peers[peer] = Peer(address, port, time.monotonic(), msg.get("invites") is True, retry_after)
                if not msg.get("reply"):
                    self.announce(address, datagram.senderPort(), reply=True)

    def announce(self, address, port, reply=False):
        beacon = encode(dict(app=PROTOCOL, id=self.identity, port=self.server.serverPort(),
                             invites=True, reply=reply))
        self.udp.writeDatagram(beacon, address, port)

    def pulse(self):
        now = time.monotonic()
        self.networks = self.local_networks()
        for network in self.networks:
            if not network.broadcast().isNull():
                self.announce(network.broadcast(), self.udp.localPort())
        self.peers = {key: peer for key, peer in self.peers.items() if now-peer.seen < TIMEOUT}
        # An enabled host can offer its screen on a connection it initiates.
        # The guest can then travel even if only this direction is reachable.
        if len(self.inviting) < 8:
            for key, peer in self.peers.items():
                if peer.accepts_invites and key not in self.inviting and now >= peer.retry_after:
                    peer.retry_after = now + 12.
                    link = self.watch(QTcpSocket())
                    link.peer = key
                    self.inviting[key] = link
                    link.sock.connected.connect(lambda conn=link: conn.send("invite", app=PROTOCOL,
                                                src=self.identity, dst=conn.peer))
                    link.sock.connectToHost(peer.address, peer.port)
                    break
        for link in (*self.incoming, *self.inviting.values(), *self.invited.values(), self.pending, self.active):
            if link is None:
                continue
            if now >= link.deadline:
                link.close()
            elif link.live or link.standby:
                link.send("ping")

    def watch(self, sock):
        link = Link(sock, self)
        link.packet.connect(self.receive)
        link.ended.connect(self.ended)
        return link

    def accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            if not self.identity or len(self.incoming) >= 8 or not self.local(sock.peerAddress()):
                sock.abort()
                sock.deleteLater()
                continue
            link = self.watch(sock)
            self.incoming.add(link)
            link.read()

    def rename(self, name):
        self.name = name
        if self.active:
            self.active.send("name", name=name)

    def wall(self, direction, role, size, **pose):
        if self.identity and self.active is None:
            self.travel(direction, role, size, **pose)

    def travel(self, direction, role, size, **pose):
        if self.pending or random.random() >= .25:
            return
        choices = list(self.destinations() - ({self.active.peer} if self.active else set()))
        if self.active:
            choices.append(self.identity)
        if not choices:
            return
        target = random.choice(choices)
        if target == self.identity:
            self.return_pose = pose
            self.recall(direction)
            self.return_pose = {}
            return
        self.begin_visit(target, dict(role=role, size=size, direction=direction, **pose))

    def destinations(self):
        return self.peers.keys() | self.invited.keys()

    def begin_visit(self, target, offer):
        link = self.invited.pop(target, None)
        connected = link is not None
        if not connected:
            link = self.watch(QTcpSocket())
        self.pending = link
        link.peer = target
        link.offer = offer
        link.deadline = time.monotonic() + 5.

        def request():
            link.send("visit", app=PROTOCOL, src=self.identity, dst=target, name=self.name, **offer)

        if connected:
            request()
        else:
            peer = self.peers[target]
            link.sock.connected.connect(request)
            link.sock.connectToHost(peer.address, peer.port)

    def guest_wall(self, link, direction, **pose):
        if link in self.incoming and link.live:
            link.send("wall", direction=direction, **pose)

    def receive(self, link, msg):
        kind = msg["type"]
        if link.standby and kind == "ping" and not link.live:
            if link in (self.invited.get(link.peer), self.inviting.get(link.peer)):
                link.deadline = time.monotonic() + TIMEOUT
            return
        if link.live:
            link.deadline = time.monotonic() + TIMEOUT
            if kind == "ping":
                return
        if kind == "invite" and link in self.incoming and not link.offer:
            src = msg.get("src")
            if (msg.get("app") != PROTOCOL or msg.get("dst") != self.identity or not node_id(src)
                    or src == self.identity or src in self.invited or len(self.invited) >= 8):
                link.close()
                return
            self.incoming.remove(link)
            self.invited[src] = link
            link.peer, link.standby = src, True
            link.deadline = time.monotonic() + TIMEOUT
            link.send("invited", id=self.identity)
            if self.pending and not self.pending.standby and self.pending.peer == src:
                offer = self.pending.offer
                self.pending.close()
                self.begin_visit(src, offer)
            return
        if self.inviting.get(link.peer) is link:
            if kind == "invited" and not link.standby and msg.get("id") == link.peer:
                link.standby = True
                link.deadline = time.monotonic() + TIMEOUT
                return
            if kind != "visit" or not link.standby or msg.get("src") != link.peer or len(self.incoming) >= 8:
                link.close()
                return
            del self.inviting[link.peer]
            self.incoming.add(link)
            if link.peer in self.peers:
                self.peers[link.peer].retry_after = 0.
            link.deadline = time.monotonic() + 5.
        if link is self.pending and kind == "ready" and msg.get("id") == link.peer:
            previous = self.active
            self.active, self.pending = link, None
            link.live = True
            link.deadline = time.monotonic() + TIMEOUT
            if previous:
                previous.close()
            self.awayChanged.emit(True)
            link.send("show", name=self.name, **self.pose(link.offer))
        elif link is self.active and kind == "wall" and self.direction(msg):
            pose = self.pose(msg)
            link.smooth_guest = "phase" in pose
            self.travel(msg["direction"], link.offer["role"], link.offer["size"], **pose)
            if self.pending and link.smooth_guest:
                link.send("transferring")
        elif link in self.incoming and link.live and kind in ("transferring", "stay"):
            link.wait_for_handoff = kind == "transferring"
        elif link in self.incoming and not link.offer and kind == "visit":
            name = clean_name(msg.get("name"))
            src = msg.get("src")
            if (msg.get("app") != PROTOCOL or msg.get("dst") != self.identity or not node_id(src)
                    or src == self.identity or not name or not isinstance(msg.get("role"), str)
                    or msg["role"] not in ROSTER or type(msg.get("size")) is not int
                    or msg["size"] not in (60, 80, 100) or not self.direction(msg)):
                link.close()
                return
            # Reserve the local pet's place so a recall can always complete.
            # Pending ready/show handshakes count as occupied visitor places.
            if len({other.peer for other in self.incoming if other.offer} | {src}) + len(self.departing) > 4:
                link.close()
                return
            link.peer = src
            link.offer = {k: msg[k] for k in ("role", "size", "direction")}
            link.offer.update(self.pose(msg))
            link.send("ready", id=self.identity)
        elif link in self.incoming and link.offer and not link.live and kind == "show" and clean_name(msg.get("name")):
            link.live = True
            link.deadline = time.monotonic() + TIMEOUT
            for other in tuple(self.incoming):
                if other is not link and other.peer == link.peer and other.live:
                    other.close()
            link.offer.update(self.pose(msg))
            self.visitorArrived.emit(link, dict(link.offer, name=clean_name(msg["name"])))
        elif link in self.incoming and link.live and kind == "name" and clean_name(msg.get("name")):
            self.visitorRenamed.emit(link, clean_name(msg["name"]))
        else:
            link.close()

    @staticmethod
    def pose(msg):
        result = {}
        for key, maximum in (("phase", 1), ("distance", 240)):
            value = msg.get(key)
            if type(value) in (float, int) and 0 <= value <= maximum:
                result[key] = value
        return result

    @staticmethod
    def direction(msg):
        return type(msg.get("direction")) is int and msg["direction"] in (-1, 1)

    def recall(self, direction=0):
        self.return_direction = direction
        if self.pending:
            self.pending.close()
        if self.active:
            self.active.close()
        self.return_direction = 0

    def ended(self, link):
        for routes in (self.inviting, self.invited):
            if routes.get(link.peer) is link:
                del routes[link.peer]
        if self.pending is link:
            self.pending = None
            if self.active and self.active.smooth_guest:
                self.active.send("stay")
        if self.active is link:
            self.active = None
            if self.pending:
                self.pending.close()
            self.awayChanged.emit(False)
        if link in self.incoming:
            self.incoming.remove(link)
            if link.live:
                self.visitorLeft.emit(link)
