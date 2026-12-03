"""Consent-based, resumable file delivery between discovered desktop pets."""
from __future__ import annotations

import hashlib
import errno
import json
import os
from pathlib import Path
import re
import random
import select
import shutil
import socket
import ssl
import stat
import struct
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field

from PySide6.QtCore import QFile, QLockFile, QObject, QTimer, Signal, Slot
from PySide6.QtNetwork import QHostAddress

MAX_FILE_SIZE = 1_000_000_000
MAX_FILES = 1024
CHUNK = 128 * 1024
UPLOAD_BYTES_PER_SECOND = 4 * 1024 * 1024
MAX_HEADER = 1024 * 1024
VERSION = "ark-pet/files/4"
STAGING = ".deskpet-partials"
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{p}{i}" for p in ("COM", "LPT") for i in "123456789¹²³"
}


class InvalidOffer(ValueError):
    pass


class ChecksumMismatch(InvalidOffer):
    pass


class Stopped(Exception):
    pass


def safe_name(name):
    name = unicodedata.normalize("NFC", name)
    name = "".join("_" if c in '<>:"/\\|?*' or not c.isprintable() else c for c in name).lstrip(" ")
    if name.partition(".")[0].rstrip(" ").upper() in RESERVED:
        name = "_" + name
    name = name.encode("utf-8")[:200].decode("utf-8", "ignore").rstrip(" .")
    if name.casefold() == STAGING:
        return "_" + name
    return name or "文件"


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _send(sock, value):
    body = _encoded(value)
    if len(body) > MAX_HEADER:
        raise InvalidOffer("文件清单过长")
    sock.sendall(struct.pack("!I", len(body)) + body)


def _exact(sock, count):
    result = bytearray()
    while len(result) < count:
        part = sock.recv(count - len(result))
        if not part:
            raise ConnectionError("对方已断开连接")
        result.extend(part)
    return bytes(result)


def _recv(sock, maximum=MAX_HEADER):
    length, = struct.unpack("!I", _exact(sock, 4))
    if not 0 < length <= maximum:
        raise InvalidOffer("文件传输消息长度无效")
    try:
        msg = json.loads(_exact(sock, length))
    except (ValueError, RecursionError) as exc:
        raise InvalidOffer("文件传输消息格式无效") from exc
    if not isinstance(msg, dict):
        raise InvalidOffer("文件传输消息格式无效")
    if msg.get("type") == "refuse":
        if msg.get("reason") == "checksum":
            raise ChecksumMismatch("SHA-256 校验失败，请重新投递")
        raise InvalidOffer("对方已拒绝或取消本次文件传输")
    return msg


def _check_cancel(job):
    if job.cancelled.is_set():
        raise Stopped()


def _digest(path, job):
    digest = hashlib.sha256()
    with path.open("rb") as src:
        while True:
            _check_cancel(job)
            block = src.read(CHUNK)
            if not block:
                return digest.hexdigest()
            digest.update(block)


def _validate_manifest(files):
    if not isinstance(files, list) or not 0 < len(files) <= MAX_FILES:
        raise InvalidOffer("文件清单无效")
    for entry in files:
        if not isinstance(entry, list) or len(entry) != 3:
            raise InvalidOffer("文件条目无效")
        name, size, sha = entry
        if (not isinstance(name, str) or not name or safe_name(name) != name
                or type(size) is not int or not 0 <= size <= MAX_FILE_SIZE
                or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha)):
            raise InvalidOffer("文件名、大小或 SHA-256 无效")
    return files


def _close(sock):
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()


def _thread(call, *args):
    threading.Thread(target=call, args=args, daemon=True).start()


def _secure_client(sock, identity, peer, *, pairing=False):
    _send(sock, dict(version=VERSION, src=identity.id, dst=peer, cert=identity.public, purpose="pair" if pairing else "files"))
    reply = _recv(sock, 4096)
    if reply.get("type") == "untrusted":
        raise InvalidOffer("请先在双方的设置中互相信任电脑")
    public = reply.get("cert")
    try:
        return identity.secure_socket(sock, public, peer, server=False)
    except (ValueError, ssl.SSLError) as exc:
        raise InvalidOffer("对方未通过所选设备的身份验证") from exc


def _reply_and_close(sock, message):
    try:
        _send(sock, message)
    except OSError:
        pass
    finally:
        _close(sock)


def publish_file(source, target):
    """Publish a staged local file without replacing an existing destination."""
    try:
        os.link(source, target)
    except OSError as exc:
        if exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EACCES):
            raise
        # For downloads on volumes without hard links, QFile.rename also
        # refuses existing destinations (including on Windows).
        file = QFile(str(source))
        if not file.rename(str(target)):
            if os.path.lexists(target):
                raise FileExistsError(str(target)) from exc
            raise OSError(file.errorString()) from exc


@dataclass
class Job:
    key: str
    peer: str
    outgoing: bool
    paths: tuple = ()
    manifest: list = field(default_factory=list)
    directory: Path | None = None
    decision: threading.Event = field(default_factory=threading.Event)
    cancelled: threading.Event = field(default_factory=threading.Event)
    socket: socket.socket | None = None
    state: str = "new"
    tries: int = 0
    stage: Path | None = None
    published: list = field(default_factory=list)
    committed: bool = False
    committing: bool = False
    discard_parts: bool = False
    commit_guard: threading.Lock = field(default_factory=threading.Lock)
    notified: bool = False


class FileTransfer(QObject):
    offered = Signal(str, str, object)
    started = Signal(str, str, bool)
    progress = Signal(str, object, object)
    finished = Signal(str, object)
    failed = Signal(str, str, bool)
    _dispatch = Signal(object)

    def __init__(self, net, authorized, parent=None):
        super().__init__(parent)
        self.net = net
        self.authorized = authorized
        self.pair_received = None
        self.jobs = {}
        self.listener = None
        self._dispatch.connect(self._main)
        net.filePull.connect(self.connect_back)
        net.fileStatusRequested.connect(self._check_pending)
        self._cancelled_batches = set()
        self._checking = set()
        self._guard = threading.BoundedSemaphore(16)
        self._pacing_lock = threading.Lock()
        self._next_upload = 0.
        self._reverse = set()
        self._handshakes = set()
        self._lock = threading.Lock()

    @Slot(object)
    def _main(self, fn):
        fn()

    def _post(self, fn):
        try:
            self._dispatch.emit(fn)
        except RuntimeError:
            pass  # QApplication already disposed the service.

    def start(self, address=QHostAddress.AnyIPv4):
        if self.listener is None:
            address = QHostAddress(address).toString()
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.bind((address, 0))
                listener.listen(16)
                listener.settimeout(.5)
            except OSError:
                listener.close()
                raise
            self.listener = listener
            _thread(self._listen, listener, self.net.file_identity)
        return self.listener.getsockname()[1]

    def stop(self):
        listener, self.listener = self.listener, None
        _close(listener)
        with self._lock:
            for sock in tuple(self._handshakes):
                _close(sock)
        for job in list(self.jobs.values()):
            job.cancelled.set()
            job.decision.set()
            _close(job.socket)
            if job.state not in ("done", "cancelled"):
                self.failed.emit(job.key, "局域网穿屏已关闭", False)
        self.jobs.clear()
        self._reverse.clear()
        self._cancelled_batches.clear()
        self._checking.clear()

    def _listen(self, listener, identity):
        while self.listener is listener:
            try:
                sock, addr = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            if not self._guard.acquire(blocking=False):
                sock.close()
                continue
            with self._lock:
                self._handshakes.add(sock)
            _thread(self._hello, listener, sock, addr[0], identity)

    def _hello(self, listener, sock, address, identity):
        try:
            sock.settimeout(5.)
            greeting = _recv(sock, 4096)
            src = greeting.get("src")
            if (greeting.get("version") != VERSION or greeting.get("dst") != identity.id
                    or not isinstance(src, str) or not re.fullmatch("[0-9a-f]{32}", src)):
                raise InvalidOffer("文件连接无效")
            self._post(lambda: self._authenticate(listener, sock, address, identity, src, greeting.get("cert"),
                                                  greeting.get("purpose") == "pair"))
        except (OSError, ValueError):
            _close(sock)
            self._release_handshake(sock)

    def _authenticate(self, listener, sock, address, identity, src, cert, pairing):
        # Check current discovery on its owning Qt thread, before TLS work or
        # creating a batch. Keep the pending handshake slot until admission.
        peer = self.net.file_devices().get(src) if self.listener is listener else None
        remote = QHostAddress(address)
        if not peer or not self.net.local(remote) or peer.address.toIPv4Address() != remote.toIPv4Address():
            _close(sock)
            self._release_handshake(sock)
            return
        if not pairing and not self.authorized(src):
            def deny():
                try:
                    _reply_and_close(sock, {"type": "untrusted"})
                finally:
                    self._release_handshake(sock)
            _thread(deny)
            return
        _thread(self._secure_incoming, listener, sock, address, identity, src, cert, pairing)

    def _secure_incoming(self, listener, sock, address, identity, src, cert, pairing):
        channel = None
        try:
            _send(sock, {"cert": identity.public})
            channel = identity.secure_socket(sock, cert, src, server=True)
            msg = _recv(channel, 2048)
            if msg.get("src") != src:
                raise InvalidOffer("设备身份不匹配")
            def admit():
                # Do not shutdown TCP when handing the duplicate to the job.
                sock.close()
                self._release_handshake(sock)
                if pairing:
                    if self.listener is listener and self.pair_received is not None:
                        self.pair_received(channel, src, msg)
                    else:
                        _close(channel)
                else:
                    self._incoming(listener, channel, address, msg)
            self._post(admit)
        except (OSError, ValueError):
            _close(channel)
            _close(sock)
            self._release_handshake(sock)

    def _release_handshake(self, sock):
        with self._lock:
            self._handshakes.discard(sock)
        self._guard.release()

    def _incoming(self, listener, sock, address, msg):
        key, src = msg.get("job"), msg.get("src")
        devices = self.net.file_devices() if self.listener is listener else {}
        peer = devices.get(src) if isinstance(src, str) else None
        remote = QHostAddress(address)
        if (not peer or not self.authorized(src) or peer.address.toIPv4Address() != remote.toIPv4Address()
                or not self.net.local(remote) or msg.get("version") != VERSION
                or msg.get("dst") != self.net.identity or not isinstance(key, str)
                or not re.fullmatch("[0-9a-f]{32}", key)):
            _close(sock)
            return
        job = self.jobs.get(key)
        pair = (src, key)
        # Only _secure_incoming can reach this point, after verifying the
        # caller's certificate and reading the request inside that TLS stream.
        if msg.get("type") in ("cancel", "check-cancel"):
            if msg["type"] == "cancel" and job and job.peer == src:
                self._cancel(job, "对方已取消传输")
            _thread(_reply_and_close, sock, {"type": "cancel-status", "cancelled": pair in self._cancelled_batches})
            return
        if pair in self._cancelled_batches:
            _thread(_reply_and_close, sock, {"type": "refuse"})
            return
        if msg.get("type") == "push":
            if job is None:
                if self._receive_slots_full():
                    _close(sock)
                    return
                job = self.jobs[key] = Job(key, src, False)
            if job.peer != src or job.outgoing or job.socket is not None or job.cancelled.is_set():
                _close(sock)
                return
        elif msg.get("type") == "pull":
            if not job or job.peer != src or not job.outgoing or job.state != "reverse":
                _close(sock)
                return
        else:
            _close(sock)
            return
        job.socket, job.state = sock, "connected"
        _thread(self._run, job, sock, None, self.net.file_identity)

    def _is_current(self, job):
        return self.listener is not None and self.jobs.get(job.key) is job and not job.cancelled.is_set()

    def _receive_slots_full(self):
        return sum(not job.outgoing and not job.committed for job in self.jobs.values()) >= 16

    def send(self, peer_id, paths):
        if not self.listener or peer_id not in self.net.file_devices():
            raise ValueError("这台设备已离线")
        if not self.authorized(peer_id):
            raise ValueError("请先在设置中信任对方电脑")
        paths = tuple(Path(path).absolute() for path in paths)
        if not 0 < len(paths) <= MAX_FILES:
            raise ValueError(f"每批可以发送 1 至 {MAX_FILES} 个文件")
        for path in paths:
            try:
                info = path.stat()
            except OSError as exc:
                raise ValueError(f"无法读取 {path.name}") from exc
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_SIZE:
                raise ValueError(f"只能发送普通文件，每个文件最大 1 GB（{path.name}）")
        key = uuid.uuid4().hex
        job = self.jobs[key] = Job(key, peer_id, True, paths, state="preparing")
        self.started.emit(key, peer_id, True)
        _thread(self._prepare, job)
        return key

    def _prepare(self, job):
        try:
            entries = [[safe_name(p.name), p.stat().st_size, _digest(p, job)] for p in job.paths]
            _validate_manifest(entries)
        except Stopped:
            return
        except (ValueError, OSError) as exc:
            self._post(lambda msg=str(exc): self._fail(job, msg, False))
            return
        def prepared():
            if self._is_current(job):
                job.manifest = entries
                self._connect(job)
        self._post(prepared)

    def _connect(self, job):
        if not self._is_current(job):
            return
        peer = self.net.file_devices().get(job.peer)
        if peer is None:
            self._disconnected(job, "设备已离线")
            return
        if not self.authorized(job.peer):
            self.cancel(job.key)
            return
        self._dial(job, peer, "push")

    def _dial(self, job, peer, kind):
        # Capture discovery state on the Qt thread. The worker owns all socket I/O.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        job.socket, job.state = sock, "connecting"
        address = (QHostAddress(peer.address.toIPv4Address()).toString(), peer.file_port)
        hello = dict(type=kind, version=VERSION, src=self.net.identity, dst=job.peer, job=job.key)
        _thread(self._run, job, sock, (address, hello), self.net.file_identity)

    @Slot(str, str)
    def connect_back(self, peer_id, key):
        peer = self.net.file_devices().get(peer_id)
        if (not self.listener or not peer or not self.authorized(peer_id) or not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key)
                or (peer_id, key) in self._cancelled_batches or key in self._reverse or len(self._reverse) >= 8):
            return
        job = self.jobs.get(key)
        if job is None:
            if self._receive_slots_full():
                return
            job = self.jobs[key] = Job(key, peer_id, False)
        if job.peer != peer_id or job.outgoing or job.socket or job.cancelled.is_set():
            return
        self._reverse.add(key)
        self._dial(job, peer, "pull")

    def _run(self, job, sock, dial, identity):
        connect_failed = False
        fatal = False
        reason = ""
        channel = sock
        try:
            if dial:
                address, hello = dial
                sock.settimeout(3.)
                sock.connect(address)
                sock.settimeout(5.)
                # Send only public routing credentials before mutual TLS. The
                # job ID, filenames, resume offsets and data all stay inside it.
                channel = _secure_client(sock, identity, job.peer)
                _send(channel, hello)
                if _recv(channel, 1024) != {"type": "hello", "src": job.peer}:
                    raise InvalidOffer("设备身份不匹配")
            else:
                _send(channel, {"type": "hello", "src": identity.id})
            channel.settimeout(180.)
            _check_cancel(job)
            if job.outgoing:
                self._upload(job, channel)
            else:
                self._download(job, channel)
        except Stopped:
            pass
        except InvalidOffer as exc:
            fatal, reason = True, str(exc)
            if isinstance(channel, ssl.SSLSocket):
                try:
                    _send(channel, {"type": "refuse", "reason": "checksum" if isinstance(exc, ChecksumMismatch) else "declined"})
                except OSError:
                    pass
        except (OSError, ValueError) as exc:
            connect_failed = dial is not None and channel is sock
            reason = str(exc) or "连接中断"
        finally:
            if channel is not sock:
                _close(channel)
            _close(sock)
            self._post(lambda: self._ended(job, sock, reason, fatal, connect_failed))

    def _ended(self, job, sock, reason, fatal, connect_failed):
        if self.jobs.get(job.key) is not job or job.socket is not sock:
            return
        job.socket = None
        self._reverse.discard(job.key)
        if job.cancelled.is_set():
            return
        if job.committed:
            job.state = "done"
            if not job.notified:
                job.notified = True
                self.finished.emit(job.key, list(job.published))
            # Keep the receive receipt available for a lost acknowledgement.
            if job.outgoing:
                self.jobs.pop(job.key, None)
            else:
                QTimer.singleShot(3600_000, self, lambda: self._forget(job))
        elif fatal:
            self._fail(job, reason, False)
        elif connect_failed and job.outgoing:
            job.state = "reverse"
            self.net.request_file_pull(job.peer, job.key)
            QTimer.singleShot(3500, self, lambda: self._reverse_timeout(job))
        elif job.outgoing:
            self._disconnected(job, reason)
        elif job.manifest:
            self._fail(job, reason or "连接中断，等待发送方重连", True)
        else:
            self.jobs.pop(job.key, None)

    def _forget(self, job):
        if self.jobs.get(job.key) is job and not job.socket and job.state == "done":
            self.jobs.pop(job.key)

    def _reverse_timeout(self, job):
        if self._is_current(job) and job.state == "reverse":
            self._disconnected(job, "无法连接到对方设备")

    def _disconnected(self, job, reason):
        job.tries += 1
        if job.tries > 3:
            self._fail(job, reason or "连接中断", True)
        else:
            job.state = "retrying"
            delay = round(1500 * 2**(job.tries-1) * random.uniform(.8, 1.2))
            QTimer.singleShot(delay, self, lambda: self._connect(job) if job.state == "retrying" else None)

    def _fail(self, job, reason, retryable):
        if self._is_current(job):
            job.state = "paused" if retryable else "cancelled"
            if not retryable:
                job.cancelled.set()
                self.jobs.pop(job.key, None)
            self.failed.emit(job.key, reason or "传输中断", retryable)

    def retry(self, key):
        job = self.jobs.get(key)
        if job and job.outgoing and job.state == "paused":
            job.tries = 0
            self._connect(job)

    def cancel(self, key):
        job = self.jobs.get(key)
        if job and self._cancel(job, "已取消传输"):
            self._control(job, "cancel")

    @Slot(str)
    def _check_pending(self, peer):
        # An unverified hint can only request a rate-limited status check.
        if not self.authorized(peer):
            return
        for job in tuple(self.jobs.values()):
            if job.peer == peer and not job.committed and job.key not in self._checking:
                self._checking.add(job.key)
                self._control(job, "check-cancel")

    def _control(self, job, kind):
        listener = self.listener
        remote = self.net.file_devices().get(job.peer)
        if not listener or not remote:
            self._checking.discard(job.key)
            return
        address = (QHostAddress(remote.address.toIPv4Address()).toString(), remote.file_port)
        identity = self.net.file_identity

        def complete(cancelled):
            if self.listener is not listener:
                return
            if kind == "check-cancel":
                QTimer.singleShot(1500, self, lambda: self._checking.discard(job.key))
                if cancelled and self.jobs.get(job.key) is job:
                    self._cancel(job, "对方已取消传输")
            elif not cancelled:
                # The other machine may be able to connect in the opposite direction.
                def hint():
                    if self.listener is listener and (job.peer, job.key) in self._cancelled_batches:
                        self.net.request_file_status(job.peer)
                hint()
                QTimer.singleShot(2500, self, hint)
                QTimer.singleShot(6000, self, hint)

        def exchange():
            cancelled = False
            try:
                with socket.create_connection(address, timeout=3.) as sock:
                    with _secure_client(sock, identity, job.peer) as channel:
                        _send(channel, dict(type=kind, version=VERSION, src=identity.id, dst=job.peer, job=job.key))
                        cancelled = _recv(channel, 1024) == {"type": "cancel-status", "cancelled": True}
            except (OSError, ValueError):
                pass
            self._post(lambda: complete(cancelled))
        _thread(exchange)

    def _cancel(self, job, reason):
        with job.commit_guard:
            if job.committed or job.committing:
                return False
            job.discard_parts = True
            job.cancelled.set()
        job.decision.set()
        _close(job.socket)
        if job.stage and job.socket is None:
            _thread(self._discard_stage, job.stage)
        self.jobs.pop(job.key, None)
        self._reverse.discard(job.key)
        pair = (job.peer, job.key)
        self._cancelled_batches.add(pair)
        QTimer.singleShot(3600_000, self, lambda: self._cancelled_batches.discard(pair))
        self.failed.emit(job.key, reason, False)
        return True

    @staticmethod
    def _discard_stage(stage):
        lock = QLockFile(str(stage) + ".lock")
        lock.setStaleLockTime(0)
        if lock.tryLock(0):
            try:
                shutil.rmtree(stage, ignore_errors=True)
            finally:
                lock.unlock()

    def accept(self, key, directory):
        job = self.jobs.get(key)
        if job and not job.outgoing and not job.decision.is_set() and self.authorized(job.peer):
            job.directory = Path(directory).absolute()
            job.decision.set()
            self.started.emit(key, job.peer, False)

    def reject(self, key):
        job = self.jobs.get(key)
        if job and not job.outgoing and not job.decision.is_set():
            if job.socket is None:
                self.cancel(key)
            else:
                job.decision.set()

    def _publish_progress(self, job, done, total):
        self._post(lambda: self.progress.emit(job.key, done, total) if self._is_current(job) else None)

    def _upload(self, job, sock):
        _send(sock, {"type": "offer", "files": job.manifest})
        total = sum(f[1] for f in job.manifest)
        done = 0
        last_update = 0.
        for index, (path, entry) in enumerate(zip(job.paths, job.manifest)):
            msg = _recv(sock, 1024)
            if index == 0 and msg == {"type": "received"}:
                job.committed = True
                return
            size = entry[1]
            offset = msg.get("offset")
            if (msg.get("type") != "next" or msg.get("index") != index or type(offset) is not int
                    or not 0 <= offset <= size):
                raise InvalidOffer("无效的续传位置")
            self._publish_progress(job, done + offset, total)
            with path.open("rb") as src:
                if os.fstat(src.fileno()).st_size != size:
                    raise InvalidOffer("文件大小已变化，请重新投递")
                src.seek(offset)
                while offset < size:
                    _check_cancel(job)
                    block = src.read(min(CHUNK, size-offset))
                    if not block:
                        raise InvalidOffer("源文件已变化，请重新投递")
                    # Reserve from one sender-wide budget, including resumed and
                    # reverse connections. Do not accrue credit while idle.
                    with self._pacing_lock:
                        now = time.monotonic()
                        slot = max(now, self._next_upload)
                        self._next_upload = slot + len(block)/UPLOAD_BYTES_PER_SECOND
                    if job.cancelled.wait(max(0., slot-time.monotonic())):
                        raise Stopped()
                    sock.sendall(block)
                    offset += len(block)
                    now = time.monotonic()
                    if now-last_update > .12:
                        self._publish_progress(job, done+offset, total)
                        last_update = now
            done += size
        if _recv(sock, 1024) != {"type": "received"}:
            raise InvalidOffer("缺少接收方的校验回执")
        job.committed = True
        self._publish_progress(job, total, total)

    def _download(self, job, sock):
        offer = _recv(sock)
        if offer.get("type") != "offer":
            raise InvalidOffer("缺少文件清单")
        manifest = _validate_manifest(offer.get("files"))
        if job.manifest and job.manifest != manifest:
            raise InvalidOffer("重连的文件清单已发生变化")
        if job.committed:
            _send(sock, {"type": "received"})
            return
        first = not job.manifest
        job.manifest = manifest
        if first:
            self._post(lambda: self.offered.emit(job.key, job.peer, [(n,s) for n,s,_ in manifest])
                       if self._is_current(job) else None)
        elif job.decision.is_set() and job.directory:
            self._post(lambda: self.started.emit(job.key, job.peer, False) if self._is_current(job) else None)
        deadline = time.monotonic() + 150.
        while not job.decision.wait(.20):
            _check_cancel(job)
            if time.monotonic() >= deadline:
                raise InvalidOffer("接收确认已超时")
            if select.select([sock], [], [], 0)[0]:
                if not sock.recv(1):
                    raise ConnectionError("发送方已断开")
                raise InvalidOffer("对方提前发送了文件内容")
        _check_cancel(job)
        if not job.directory:
            raise InvalidOffer("已拒绝接收")
        self._receive_files(job, sock)
        _send(sock, {"type": "received"})

    def _receive_files(self, job, sock):
        directory = job.directory
        directory.mkdir(parents=True, exist_ok=True)
        base = directory / STAGING
        if base.is_symlink():
            raise InvalidOffer("文件架暂存目录无效")
        base.mkdir(mode=0o700, exist_ok=True)
        stage = base / hashlib.sha256(_encoded([job.peer, job.manifest])).hexdigest()
        if stage.is_symlink():
            raise InvalidOffer("暂存位置无效")
        stage.mkdir(mode=0o700, exist_ok=True)
        job.stage = stage
        lock = QLockFile(str(stage) + ".lock")
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise InvalidOffer("相同的文件正在接收中")
        try:
            self._receive_parts(job, sock, stage)
            with job.commit_guard:
                _check_cancel(job)
                job.committing = True
            for index, (name, _, _) in enumerate(job.manifest):
                if index < len(job.published):
                    continue
                source = stage / str(index)
                target = directory / name
                suffix = 1
                while True:
                    try:
                        publish_file(source, target)
                        break
                    except FileExistsError:
                        # Recover a publication interrupted between linking and
                        # recording its name. Distinct existing files stay intact.
                        if not target.is_symlink() and source.samefile(target):
                            break
                        target = directory / f"{Path(name).stem} ({suffix}){Path(name).suffix}"
                        suffix += 1
                job.published.append(target)
            job.committed = True
            shutil.rmtree(stage, ignore_errors=True)
        except InvalidOffer:
            # The batch cannot be resumed. Remove only its private staging
            # directory while we still own its lock, never published files.
            job.discard_parts = True
            raise
        finally:
            job.committing = False
            if job.discard_parts:
                shutil.rmtree(stage, ignore_errors=True)
            lock.unlock()

    def _receive_parts(self, job, sock, stage):
        done = 0
        total = sum(n for _,n,_ in job.manifest)
        last_update = 0.
        for index, (_, size, expected) in enumerate(job.manifest):
            if index < len(job.published):
                # A previous publish may have committed these before another
                # file hit a disk error on a volume without hard links.
                if _digest(job.published[index], job) != expected:
                    raise ChecksumMismatch("文件架中的已发布文件已变化")
                _send(sock, {"type": "next", "index": index, "offset": size})
                done += size
                continue
            part = stage / str(index)
            if part.is_symlink() or (part.exists() and not part.is_file()):
                raise InvalidOffer("暂存文件无效")
            with part.open("ab") as dst:
                offset = dst.tell()
                if offset > size:
                    dst.truncate(0)
                    offset = 0
                _send(sock, {"type": "next", "index": index, "offset": offset})
                self._publish_progress(job, done+offset, total)
                while offset < size:
                    _check_cancel(job)
                    block = sock.recv(min(CHUNK, size-offset))
                    if not block:
                        raise ConnectionError("连接中断，已保留接收进度")
                    dst.write(block)
                    offset += len(block)
                    now = time.monotonic()
                    if now-last_update > .12:
                        self._publish_progress(job, done+offset, total)
                        last_update = now
            if _digest(part, job) != expected:
                raise ChecksumMismatch("SHA-256 校验失败，请重新投递")
            done += size
        self._publish_progress(job, done, total)
