"""A user-local, notification-only connection to RHINE's desktop band."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


HOME = Path.home() / ".rhine-rehearsal"
MAX_MESSAGE = 64 * 1024


def endpoint():
    home = Path.home().as_posix().encode("utf-8")
    return "rhine-pet-v1-" + hashlib.sha256(home).hexdigest()[:16]


def decode(raw):
    try:
        message = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if (not isinstance(message, dict) or message.get("v") != 1
            or message.get("type") not in ("hello", "mix.changed", "playback.sync")
            or not isinstance(message.get("job", ""), str)):
        return None
    return message


class RehearsalServer(QObject):
    statusChanged = Signal()
    mixChanged = Signal(dict)
    playbackSync = Signal(dict)

    def __init__(self, settings, parent=None, *, name=None):
        super().__init__(parent)
        self.settings = settings
        self.name = name or endpoint()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self.client = None
        self.enabled = self.settings.value("rehearsal/enabled", True, type=bool)
        self.auto_band = self.settings.value("rehearsal/autoBand", False, type=bool)

    @property
    def follow_playback(self):
        return self.enabled and self.auto_band and self.settings.value("rehearsal/band", True, type=bool)

    def _advertise(self, closing=False):
        # Only the instance owning the live endpoint may update discovery files.
        if self.name != endpoint() or not self.server.isListening():
            return
        enabled = not closing and self.enabled and self.settings.value("rehearsal/band", True, type=bool)
        for name, present in (("band-ready", enabled), ("auto-band", enabled and self.auto_band)):
            path = HOME / name
            try:
                if present:
                    HOME.mkdir(exist_ok=True, mode=0o700)
                    with tempfile.NamedTemporaryFile("wb", dir=HOME, delete=False) as output:
                        output.write(b"1\n")
                    try:
                        os.replace(output.name, path)
                    finally:
                        Path(output.name).unlink(missing_ok=True)
                else:
                    path.unlink(missing_ok=True)
            except OSError as error:
                print(f"无法更新乐队状态：{error}", file=sys.stderr)

    def set_auto_band(self, value):
        self.auto_band = bool(value)
        self.settings.setValue("rehearsal/autoBand", self.auto_band)
        self.band_settings_changed()

    def band_settings_changed(self):
        self._advertise()
        self._send_settings("band.settings")
        self.statusChanged.emit()

    @property
    def connection_status(self):
        if not self.enabled:
            return "已关闭"
        if not self.server.isListening():
            return "未连接 · " + self.server.errorString()
        return "已连接 RHINE" if self.client else "等待 RHINE 连接"

    def start(self):
        if not self.enabled or self.server.isListening():
            return
        if not self.server.listen(self.name) and sys.platform != "win32":
            probe = QLocalSocket()
            probe.connectToServer(self.name)
            if not probe.waitForConnected(120) and probe.error() == QLocalSocket.ConnectionRefusedError:
                QLocalServer.removeServer(self.name)
                self.server.listen(self.name)
            probe.abort()
        self._advertise()
        self.statusChanged.emit()

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.settings.setValue("rehearsal/enabled", enabled)
        if enabled:
            self.start()
        else:
            self.close()
        self.statusChanged.emit()

    def _accept(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.setReadBufferSize(MAX_MESSAGE+1)
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(lambda s=socket: self._disconnected(s))
            QTimer.singleShot(5000, socket, lambda s=socket: s.abort() if s != self.client else None)
            self._read(socket)

    def _disconnected(self, socket):
        if self.client == socket:
            self.client = None
            self.mixChanged.emit({"enabled": False})
            self.statusChanged.emit()
        socket.deleteLater()

    def _read(self, socket):
        while socket.canReadLine():
            msg = decode(bytes(socket.readLine()))
            if not msg or not self.server.isListening():
                socket.abort()
                return
            if msg["type"] == "hello":
                if msg.get("bandOnly") is not True or (msg.get("automatic") and self.client and self.client != socket):
                    socket.abort()
                    return
                if self.client and self.client != socket:
                    self.client.abort()
                self.client = socket
                self._send_settings("hello")
                self.statusChanged.emit()
            elif socket != self.client:
                socket.abort()
                return
            elif msg["type"] == "mix.changed":
                if not msg.get("automatic") or self.follow_playback or not msg.get("enabled"):
                    self.mixChanged.emit(msg)
            elif isinstance(msg.get("active"), list):
                self.playbackSync.emit(msg)
        if socket.bytesAvailable() >= MAX_MESSAGE:
            socket.abort()

    def _send_settings(self, kind):
        if self.client:
            data = dict(v=1, type=kind, bandOnly=True, autoBand=self.follow_playback)
            self.client.write((json.dumps(data)+"\n").encode("utf-8"))

    def close(self):
        self._advertise(closing=True)
        self.server.close()
        if self.client:
            self.client.abort()
