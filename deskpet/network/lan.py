"""Local IPv4 discovery and owner-controlled desktop pet visits."""
from dataclasses import dataclass
import json
import random
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QHostAddress, QNetworkInterface, QTcpServer, QTcpSocket, QUdpSocket

from deskpet.desktop.screen_edges import WALK_DIRECTION
from deskpet.network.file_identity import FileIdentity
from deskpet.animation.outfits import valid_outfit
from deskpet.animation.roster import ROSTER


DISCOVERY_PORT = 45932
PROTOCOL = "ark-desktop-pet/1"
TIMEOUT = 9.
MAX_FRAME = 1024
MAX_PENDING_VISITS = 8


def clean_name(value):
    """清除名称中的不可打印字符与多余空白，限制返回的显示名称长度。"""
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value if c.isprintable()).strip()[:32].strip()


def decode(data):
    """解码 UTF-8 发现或串门消息，无法解析为对象时返回空字典。"""
    try:
        value = json.loads(bytes(data).decode("utf-8"))
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def encode(value):
    """将局域网消息序列化为紧凑的 UTF-8 JSON 字节。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def node_id(value):
    """检查设备标识是否由 32 位小写十六进制字符组成。"""
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


@dataclass
class Peer:
    address: QHostAddress
    port: int
    seen: float
    accepts_invites: bool = False
    retry_after: float = 0.
    name: str = ""
    role: str = ""
    file_port: int = 0
    discovery_port: int = 0

    def read_profile(self, msg):
        """从发现消息中校验并更新设备名称、角色和文件端口。"""
        self.name = clean_name(msg.get("name"))
        role, port = msg.get("avatar"), msg.get("files4")
        self.role = role if isinstance(role, str) and role in ROSTER else ""
        self.file_port = port if type(port) is int and 0 < port <= 65535 else 0


class Link(QObject):
    """One framed TCP connection represents one cancellable visit."""
    packet = Signal(object, object)
    ended = Signal(object)

    def __init__(self, sock, parent):
        """接管 TCP 套接字，初始化一条串门连接的超时、访客和状态信号。"""
        super().__init__(parent)
        self.sock = sock
        sock.setParent(self)
        sock.setReadBufferSize(MAX_FRAME * 4)
        self.smooth_guest = False
        self.wait_for_handoff = False
        self.peer = ""
        self.profile = None
        self.offer = None
        self.standby = self.live = self.closed = False
        self.deadline = time.monotonic() + 5.
        sock.readyRead.connect(self.read)
        sock.disconnected.connect(self.close)
        sock.errorOccurred.connect(self.close)

    def send(self, kind, **values):
        """在未关闭的串门连接上发送一行带类型的 JSON 消息。"""
        if not self.closed:
            self.sock.write(encode(dict(type=kind, **values)) + b"\n")

    def read(self):
        """逐行验证收到的消息并发送给处理器，遇到无效或超长帧时关闭连接。"""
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
        """终止串门连接的套接字，只发送一次结束信号并回收对象。"""
        if not self.closed:
            self.closed = True
            self.sock.abort()
            self.ended.emit(self)
            self.deleteLater()


class Roaming(QObject):
    started = Signal(object)
    stopping = Signal()
    peersChanged = Signal()
    filePull = Signal(str, str)
    fileStatusRequested = Signal(str)
    deliveryFailed = Signal(str)
    courierReturning = Signal(int, float)
    awayChanged = Signal(bool)
    visitorArrived = Signal(object, dict)
    visitorLeft = Signal(object)
    visitorRenamed = Signal(object, str)

    def __init__(self, name, parent=None, *, identity_directory=None):
        """初始化局域网发现、串门路由、容量管理和文件设备身份配置。"""
        super().__init__(parent)
        self.name = name
        self.identity_directory = identity_directory
        self.role = "阿米娅"
        self.outfit = ""
        self.file_port = 0
        self.accept_delivery = lambda peer, batch: False
        self.identity = ""
        self.file_identity = None
        self.peers = {}
        self.incoming = set()
        self.inviting = {}  # Connections opened by us to welcome a visitor here.
        self.invited = {}   # Peers offering their own screens over a connected socket.
        self.active = self.pending = None
        self.return_direction = 0
        self.return_portal = 0
        self.return_pose = {}
        self.networks = []
        self.udp = QUdpSocket(self)
        self.server = QTcpServer(self)
        self.udp.readyRead.connect(self.discover)
        self.server.newConnection.connect(self.accept)
        self.timer = QTimer(self)
        self.timer.setInterval(1800)
        self.timer.timeout.connect(self.pulse)

    def start(self, address=QHostAddress.AnyIPv4, discovery_port=DISCOVERY_PORT):
        """准备本机身份，绑定发现和串门监听，并开始局域网广播。"""
        if self.identity:
            return
        identity = FileIdentity(self.identity_directory)
        flags = QUdpSocket.ShareAddress | QUdpSocket.ReuseAddressHint
        if not self.server.listen(address, 0):
            raise OSError(self.server.errorString())
        if not self.udp.bind(address, discovery_port, flags):
            self.server.close()
            raise OSError(self.udp.errorString())
        self.file_identity = identity
        self.identity = identity.id
        self.started.emit(address)
        self.pulse()
        self.timer.start()

    def stop(self):
        """停止发现和监听，结束现有的串门连接并清空发现状态。"""
        self.stopping.emit()
        self.identity = ""
        self.file_identity = None
        self.file_port = 0
        self.timer.stop()
        self.server.close()
        self.udp.close()
        self.recall()
        for link in (*self.incoming, *self.inviting.values(), *self.invited.values()):
            link.close()
        self.peers.clear()
        self.peersChanged.emit()

    def local_networks(self):
        """枚举活跃 IPv4 网络接口的本地子网和广播地址。"""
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
        """判断指定地址是否属于当前可用的局域网。"""
        ipv4 = QHostAddress(address.toIPv4Address())
        return ipv4.isLoopback() or any(ipv4.isInSubnet(n.ip(), n.prefixLength()) for n in self.networks)

    def discover(self):
        """消费局域网发现数据报，验证来源并更新设备或投递提示。"""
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
                current = Peer(address, port, time.monotonic(), msg.get("invites") is True, retry_after,
                               discovery_port=datagram.senderPort())
                current.read_profile(msg)
                self.peers[peer] = current
                if not previous or (previous.name, previous.role, previous.file_port, previous.address) != (
                        current.name, current.role, current.file_port, current.address):
                    self.peersChanged.emit()
                if "pull" in msg or "fileStatus" in msg or "cancel" in msg:
                    if current.file_port and msg.get("dst") == self.identity:
                        if node_id(msg.get("pull")):
                            self.filePull.emit(peer, msg["pull"])
                        elif msg.get("fileStatus") is True:
                            self.fileStatusRequested.emit(peer)
                    continue
                if not msg.get("reply"):
                    self.announce(address, datagram.senderPort(), reply=True)

    def profile(self):
        """返回本机随发现消息发布的名称、角色和文件服务端口。"""
        return dict(name=self.name, avatar=self.role, files4=self.file_port)

    def pending_visitor_peers(self):
        """Return peers with a validated offer awaiting their entry animation."""
        return {link.peer for link in self.incoming if link.offer and not link.live}

    def has_handshake_room(self):
        """Bound unfinished handshakes independently of active visits."""
        return sum(not link.live for link in self.incoming) < MAX_PENDING_VISITS

    def announce(self, address, port, reply=False, **extra):
        """向指定地址发送一条发现广播或带设备信息的单播回复。"""
        beacon = encode(dict(app=PROTOCOL, id=self.identity, port=self.server.serverPort(),
                             invites=True, reply=reply, **self.profile(), **extra))
        self.udp.writeDatagram(beacon, address, port)

    def pulse(self):
        """定期发送发现广播，并清理过期设备与超时的串门连接。"""
        now = time.monotonic()
        self.networks = self.local_networks()
        for network in self.networks:
            if not network.broadcast().isNull():
                self.announce(network.broadcast(), self.udp.localPort())
        stale = [key for key, peer in self.peers.items() if now-peer.seen >= TIMEOUT]
        for key in stale:
            del self.peers[key]
        if stale:
            self.peersChanged.emit()
        # An enabled host can offer its screen on a connection it initiates.
        # The guest can then travel even if only this direction is reachable.
        if len(self.inviting) < 8:
            for key, peer in self.peers.items():
                if peer.accepts_invites and key not in self.inviting and now >= peer.retry_after:
                    peer.retry_after = now + 12.
                    link = self.watch(QTcpSocket())
                    link.peer = key
                    self.inviting[key] = link
                    # Release the closure after the handshake. Otherwise deleting
                    # the socket can drop the last reference to its own parent.
                    link.sock.connected.connect(
                        lambda conn=link: conn.send("invite", app=PROTOCOL, src=self.identity,
                                                   dst=conn.peer, **self.profile()),
                        Qt.SingleShotConnection)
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
        """包装 TCP 套接字，并将收到的消息和结束事件接入串门控制器。"""
        link = Link(sock, self)
        link.packet.connect(self.receive)
        link.ended.connect(self.ended)
        return link

    def accept(self):
        """接收新连接，只为允许的局域网来源建立入站串门链路。"""
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            if not self.identity or not self.has_handshake_room() or not self.local(sock.peerAddress()):
                sock.abort()
                sock.deleteLater()
                continue
            link = self.watch(sock)
            self.incoming.add(link)
            link.read()

    def rename(self, name):
        """更新本机的公开名称并向相关设备同步。"""
        self.name = name
        if self.active:
            self.active.send("name", name=name)
        self.refresh_profile()

    def refresh_profile(self):
        """重发本机角色及文件传输资料，刷新对端的设备记录。"""
        if self.identity:
            for peer in self.peers.values():
                self.announce(peer.address, peer.discovery_port, reply=True)
            for link in self.file_links():
                if link.profile.file_port:
                    link.send("profile", **self.profile())

    def file_links(self):
        """返回存有有效设备资料的活动或备用串门连接。"""
        return [link for link in (*self.inviting.values(), *self.invited.values(), *self.incoming, self.active)
                if link and link.peer and link.profile and (link.live or link.standby)]

    def file_devices(self):
        """合并发现与串门连接提供的文件服务路由，返回资料完整的设备。"""
        routes = {link.peer: link.profile for link in self.file_links()}
        routes.update(self.peers)
        return {key: peer for key, peer in routes.items() if peer.file_port and peer.name and peer.role}

    def request_file_pull(self, peer_id, batch):
        """请求指定对端为一个批次发起反向文件连接。"""
        for link in self.file_links():
            if link.peer == peer_id:
                link.send("file-pull", batch=batch)
                return
        peer = self.peers.get(peer_id)
        if peer and peer.discovery_port:
            self.announce(peer.address, peer.discovery_port, reply=True, dst=peer_id, pull=batch)

    def request_file_status(self, peer_id):
        """通知对端通过认证连接查询文件传输的状态。"""
        # Routing hint only. Batch IDs and cancellation decisions stay inside TLS.
        for link in self.file_links():
            if link.peer == peer_id:
                link.send("file-status")
                return
        peer = self.peers.get(peer_id)
        if peer and peer.discovery_port:
            self.announce(peer.address, peer.discovery_port, reply=True, dst=peer_id, fileStatus=True)

    def set_link_profile(self, link, msg):
        """从消息更新串门连接上的设备资料，并通知设备列表刷新。"""
        if not link.profile:
            link.profile = Peer(link.sock.peerAddress(), 0, time.monotonic())
        link.profile.read_profile(msg)
        self.peersChanged.emit()

    def wall(self, direction, role, size, **pose):
        """在局域网已启用且本机角色未出访时，处理碰墙触发的串门机会。"""
        if self.identity and self.active is None:
            self.travel(direction, role, size, **pose)

    def travel(self, direction, role, size, **pose):
        """按四分之一概率选择可达的串门目标，在出访中也可选择返回本机。"""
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
        """返回从发现或邀请连接可到达的设备标识集合。"""
        return self.peers.keys() | self.invited.keys()

    def begin_visit(self, target, offer):
        """使用已有邀请连接或新建 TCP 连接，向指定设备提交串门信息。"""
        link = self.invited.pop(target, None)
        connected = link is not None
        if not connected:
            link = self.watch(QTcpSocket())
        self.pending = link
        link.peer = target
        link.offer = offer
        link.deadline = time.monotonic() + 5.

        def request():
            """在连接就绪后发送带本机身份、目标和角色姿态的串门请求。"""
            wire_offer = offer | self.direction_fields(offer["direction"])
            if self.outfit and valid_outfit(offer["role"], self.outfit):
                wire_offer["outfit"] = self.outfit
            link.send("visit", app=PROTOCOL, src=self.identity, dst=target, name=self.name, **wire_offer)

        if connected:
            request()
        else:
            peer = self.peers[target]
            link.sock.connected.connect(request, Qt.SingleShotConnection)
            link.sock.connectToHost(peer.address, peer.port)

    def guest_wall(self, link, direction, **pose):
        """将到访桌宠碰墙时的移动方向与姿态报告给其主人。"""
        if link in self.incoming and link.live:
            link.send("wall", **self.direction_fields(direction), **pose)

    def receive(self, link, msg):
        """验证串门协议消息，推进邀请、交接、离开或文件投递事件。"""
        kind = msg["type"]
        if kind in ("file-pull", "file-status", "file-cancel", "profile") and link.profile and (link.live or link.standby):
            if kind == "profile":
                self.set_link_profile(link, msg)
            elif kind == "file-pull" and link.profile.file_port and node_id(msg.get("batch")):
                self.filePull.emit(link.peer, msg["batch"])
            elif kind == "file-status" and link.profile.file_port:
                self.fileStatusRequested.emit(link.peer)
            return
        if link.standby and kind == "ping" and not link.live:
            if link in (self.invited.get(link.peer), self.inviting.get(link.peer)):
                link.deadline = time.monotonic() + TIMEOUT
            return
        if link.live:
            link.deadline = time.monotonic() + TIMEOUT
            if kind == "ping":
                return
        if (kind == "courier-return" and link is self.active and link.live and link.offer.get("delivery")
                and msg.get("delivery") == link.offer["delivery"] and self.direction(msg)):
            if not self.return_portal:
                self.return_portal = msg["direction"]
                self.courierReturning.emit(self.return_portal, self.pose(msg).get("phase", 0.))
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
            self.set_link_profile(link, msg)
            link.send("invited", id=self.identity, **self.profile())
            if self.pending and not self.pending.standby and self.pending.peer == src:
                offer = self.pending.offer
                previous, self.pending = self.pending, None
                previous.close()
                self.begin_visit(src, offer)
            return
        if self.inviting.get(link.peer) is link:
            if kind == "invited" and not link.standby and msg.get("id") == link.peer:
                link.standby = True
                self.set_link_profile(link, msg)
                link.deadline = time.monotonic() + TIMEOUT
                return
            if kind != "visit" or not link.standby or msg.get("src") != link.peer or not self.has_handshake_room():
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
            # A delivery keeps its return route even if the guest puts the parcel down.
            if link.offer.get("delivery"):
                return
            pose = self.pose(msg)
            link.smooth_guest = "phase" in pose
            self.travel(self.visit_direction(msg), link.offer["role"], link.offer["size"], **pose)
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
                    or msg["size"] not in (60, 80, 100) or not self.direction(msg)
                    or ("delivery" in msg and (not node_id(msg["delivery"]) or not self.accept_delivery(src, msg["delivery"])))):
                link.close()
                return
            link.peer = src
            link.offer = {k: msg[k] for k in ("role", "size")}
            if msg.get("outfit") and valid_outfit(msg["role"], msg["outfit"]):
                link.offer["outfit"] = msg["outfit"]
            link.offer["direction"] = msg["direction"] if "delivery" in msg else self.visit_direction(msg)
            if node_id(msg.get("delivery")):
                link.offer["delivery"] = msg["delivery"]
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
        """从串门消息读取范围有效的步态相位和离墙距离。"""
        result = {}
        for key, maximum in (("phase", 1), ("distance", 240)):
            value = msg.get(key)
            if type(value) in (float, int) and 0 <= value <= maximum:
                result[key] = value
        surface = msg.get("surface")
        if type(surface) is int and surface in WALK_DIRECTION:
            result["surface"] = surface
        return result

    @staticmethod
    def direction(msg):
        """检查消息是否提供了有效的向左或向右方向。"""
        return type(msg.get("direction")) is int and msg["direction"] in (-1, 1)

    @staticmethod
    def visit_direction(msg):
        return msg["direction"] * (2 if msg.get("vertical") is True else 1)

    @staticmethod
    def direction_fields(direction):
        """Keep a horizontal fallback for peers that predate vertical visits."""
        if abs(direction) == 1:
            return {"direction": direction}
        return {"direction": direction // 2, "vertical": True}

    def recall(self, direction=0):
        """按指定返回方向结束尚未出发或已经建立的本机出访。"""
        self.return_direction = direction
        if self.pending:
            self.pending.close()
        if self.active:
            self.active.close()
        self.return_direction = 0

    def ended(self, link):
        """清除已关闭连接的路由和访问状态，并通知出访或访客界面。"""
        for routes in (self.inviting, self.invited):
            if routes.get(link.peer) is link:
                del routes[link.peer]
        if self.pending is link:
            self.pending = None
            if link.offer and link.offer.get("delivery"):
                self.deliveryFailed.emit(link.offer["delivery"])
            if self.active and self.active.smooth_guest:
                self.active.send("stay")
        if self.active is link:
            self.active = None
            if self.pending:
                self.pending.close()
            self.awayChanged.emit(False)
            self.return_portal = 0
        if link in self.incoming:
            self.incoming.remove(link)
            if link.live:
                self.visitorLeft.emit(link)
        if link.profile:
            self.peersChanged.emit()
