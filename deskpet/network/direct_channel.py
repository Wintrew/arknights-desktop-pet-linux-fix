"""One authenticated peer socket for chat and explicitly accepted files."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import queue
import select
import socket
import stat
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import BinaryIO

from deskpet.network.file_transfer import (
    CHUNK, MAX_FILE_SIZE, UPLOAD_BYTES_PER_SECOND, _exact, _recv, _send, publish_file, safe_name,
)

MAX_TEXT = 4096
PING_INTERVAL = 25.
RECEIVE_TIMEOUT = 90.
CONTROL_BURST = 24
CONTROL_RATE = 8


@dataclass
class _File:
    state: str
    name: str
    size: int
    stream: BinaryIO | None = None
    part: Path | None = None
    done: int = 0
    next_update: float = 0.
    digest: object = field(default_factory=hashlib.sha256)

    def cleanup(self):
        try:
            if self.stream:
                self.stream.close()
        finally:
            if self.part:
                self.part.unlink(missing_ok=True)

    def publish(self):
        self.stream.close()
        target = self.part.parent / self.name
        suffix = 0
        while True:
            try:
                publish_file(self.part, target)
                return target
            except FileExistsError:
                suffix += 1
                target = self.part.parent / f"{Path(self.name).stem} ({suffix}){Path(self.name).suffix}"


def _check_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise ValueError(f"请输入 1 至 {MAX_TEXT} 个字符")
    text.encode("utf-8")  # Reject malformed surrogate pairs before dispatching to Qt.


class DirectChannel:
    """Only run() performs TLS and disk I/O. The UI queues short commands."""

    def __init__(self, sock, emit):
        self.sock = sock
        self.emit = emit
        self._commands = queue.Queue(32)
        self._stop = threading.Event()
        self._file = None
        self._budget = CONTROL_BURST
        self._refilled_at = time.monotonic()

    def _queue(self, kind, value):
        if self._stop.is_set():
            raise ValueError("直连已断开")
        try:
            self._commands.put_nowait((kind, value))
        except queue.Full:
            raise ValueError("还有消息等待发送，请稍后再试") from None

    def send_text(self, text):
        _check_text(text)
        self._queue("text", text)

    def send_file(self, path):
        if not path:
            raise ValueError("请选择文件")
        if self._file is not None:
            raise ValueError("请等待当前文件传输结束")
        self._queue("file", Path(path))

    def answer(self, accept, directory=""):
        offer = self._file
        if not offer or offer.state != "offer":
            raise ValueError("当前没有待接收的文件")
        if accept and not directory:
            raise ValueError("请选择接收目录")
        self._queue("answer", (offer, Path(directory) if accept else None))

    def close(self):
        self._stop.set()
        try:
            # Do not perform TLS shutdown while run() may be reading a frame.
            socket.socket.shutdown(self.sock, socket.SHUT_RDWR)
        except OSError:
            pass
        # On Windows shutdown alone does not wake a timed recv's select().
        self.sock.close()

    def run(self):
        """Poll commands between file chunks so text works during a transfer."""
        next_chunk = 0.
        last_rx = time.monotonic()
        next_ping = last_rx + PING_INTERVAL
        try:
            self.sock.settimeout(20.)
            while not self._stop.is_set():
                try:
                    kind, value = self._commands.get_nowait()
                except queue.Empty:
                    pass
                else:
                    self._command(kind, value)
                now = time.monotonic()
                if now - last_rx > RECEIVE_TIMEOUT:
                    raise TimeoutError("对方已长时间没有响应")
                # A long upload still needs traffic in the reverse direction.
                # Keep this schedule independent of file activity on either end.
                if now >= next_ping:
                    _send(self.sock, {"type": "ping"})
                    next_ping = now + PING_INTERVAL
                delay = .05 if self._commands.empty() else 0.
                item = self._file
                if item and item.state == "sending":
                    if now >= next_chunk:
                        size = self._upload_chunk(item)
                        next_chunk = now + size / UPLOAD_BYTES_PER_SECOND
                    delay = min(delay, max(0., next_chunk - now))
                if getattr(self.sock, "pending", lambda: 0)() or select.select([self.sock], [], [], delay)[0]:
                    self._incoming(_recv(self.sock, 32 * 1024))
                    last_rx = time.monotonic()
        except (OSError, ValueError):
            if not self._stop.is_set():
                raise
        finally:
            self._stop.set()
            self.sock.close()
            if self._file:
                self._finish("文件传输已中断")

    def _begin(self, item):
        self._file = item
        self.emit("busy", True)

    def _finish(self, status):
        item, self._file = self._file, None
        item.cleanup()
        self.emit("status", status)
        self.emit("busy", False)

    def _command(self, kind, value):
        if kind == "text":
            _send(self.sock, {"type": "text", "text": value})
            self.emit("sent", value)
        elif kind == "file":
            if self._file:
                self.emit("status", "请等待当前文件传输结束")
                return
            try:
                info = value.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_SIZE:
                    raise ValueError("只能发送不超过 1 GB 的普通文件")
                name = safe_name(value.name)
                stream = value.open("rb")
            except (OSError, ValueError) as exc:
                self.emit("status", f"无法发送文件：{exc}")
                return
            self._begin(_File("waiting", name, info.st_size, stream))
            _send(self.sock, {"type": "offer", "name": name, "size": info.st_size})
            self.emit("status", f"等待对方接收 {name}")
        else:
            item, directory = value
            if self._file is not item or item.state != "offer":
                return  # Never apply a delayed answer to another offer.
            if directory is None:
                _send(self.sock, {"type": "decline"})
                self._finish("已拒绝文件")
                return
            try:
                directory = directory.absolute()
                directory.mkdir(parents=True, exist_ok=True)
                item.stream = tempfile.NamedTemporaryFile(dir=directory, prefix=".deskpet-", suffix=".part", delete=False)
                item.part = Path(item.stream.name)
            except OSError as exc:
                _send(self.sock, {"type": "decline"})
                self._finish(f"无法保存文件：{exc}")
                return
            item.state = "receiving"
            _send(self.sock, {"type": "accept"})
            self.emit("status", f"正在接收 {item.name}")

    def _progress(self, item, block):
        item.digest.update(block)
        item.done += len(block)
        now = time.monotonic()
        if item.done == item.size or now >= item.next_update:
            self.emit("progress", (item.done, item.size))
            item.next_update = now + .12

    def _upload_chunk(self, item):
        if item.done == item.size:
            if os.fstat(item.stream.fileno()).st_size != item.size:
                raise ValueError("发送期间文件大小发生变化")
            _send(self.sock, {"type": "end", "sha256": item.digest.hexdigest()})
            item.state = "receipt"
            return 0
        block = item.stream.read(min(CHUNK, item.size - item.done))
        if not block:
            raise ValueError("发送期间文件大小发生变化")
        _send(self.sock, {"type": "data", "size": len(block)})
        self.sock.sendall(block)
        self._progress(item, block)
        return len(block)

    def _incoming(self, msg):
        kind, size = msg.get("type"), msg.get("size")
        item = self._file
        # Cap unsolicited events before queueing anything for Qt. File chunks
        # have their own progress throttle and don't draw from this budget.
        if kind in ("text", "offer", "ping"):
            now = time.monotonic()
            self._budget = min(CONTROL_BURST, self._budget + (now - self._refilled_at) * CONTROL_RATE)
            self._refilled_at = now
            self._budget -= 4 if kind == "offer" else 1
            if self._budget < 0:
                raise ValueError("对方发来消息或文件邀请过于频繁，已断开直连")
        if kind == "ping":
            return
        if kind == "text":
            _check_text(msg.get("text"))
            self.emit("message", msg["text"])
        elif kind == "offer":
            name = msg.get("name")
            if (not isinstance(name, str) or not name or name != safe_name(name)
                    or type(size) is not int or not 0 <= size <= MAX_FILE_SIZE):
                raise ValueError("文件名或大小无效")
            if item:  # Simultaneous offers are both declined.
                _send(self.sock, {"type": "decline"})
                return
            self._begin(_File("offer", name, size))
            self.emit("offer", (name, size))
        elif not item:
            raise ValueError("未收到文件邀请")
        elif kind == "decline" and item.state == "waiting":
            self._finish("对方已拒绝文件")
        elif kind == "accept" and item.state == "waiting":
            item.state = "sending"
            self.emit("status", f"正在发送 {item.name}")
        elif kind == "data" and item.state == "receiving":
            if type(size) is not int or not 0 < size <= min(CHUNK, item.size - item.done):
                raise ValueError("文件分块长度无效")
            block = _exact(self.sock, size)
            item.stream.write(block)
            self._progress(item, block)
        elif kind == "end" and item.state == "receiving":
            if item.done != item.size or msg.get("sha256") != item.digest.hexdigest():
                raise ValueError("文件长度或 SHA-256 校验失败")
            target = item.publish()
            self.emit("received", str(target))
            self._finish(f"已保存 {target.name}")
            _send(self.sock, {"type": "received"})
        elif kind == "received" and item.state == "receipt":
            self._finish(f"对方已接收 {item.name}")
        else:
            raise ValueError("直连文件传输状态无效")
