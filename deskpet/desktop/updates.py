"""Check the GitHub release metadata and open release notes on request."""
import json
import os
from pathlib import Path
import re
import sys

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from deskpet import ROOT


PROJECT = "tangjiewei0336/arknights-desktop-pet"
REPOSITORY_URL = f"https://github.com/{PROJECT}"
RELEASES_URL = f"{REPOSITORY_URL}/releases"
LATEST_RELEASE_API = f"https://api.github.com/repos/{PROJECT}/releases/latest"
CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000
_VERSION = re.compile(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})(-[A-Za-z0-9.-]+)?(?:\+[A-Za-z0-9.-]+)?")


def launcher_managed():
    """Windows launcher installs already check the signed catalog on startup."""
    if sys.platform != "win32":
        return False
    if os.environ.get("DESKPET_LAUNCHER") == "1":
        return True
    if not getattr(sys, "frozen", False):
        return False
    # Launcher 1.0.1 and Windows login shortcuts don't pass the marker.
    folder = Path(sys.executable).parent
    release = folder.parent
    return (folder.name == "ArknightsDesktopPet" and release.name.startswith("pet-")
            and release.parent.name == "apps" and (release.parent.parent / ".deskpet-library").is_file())


def version_key(tag):
    """Compare numeric versions, with a final release above the same preview."""
    match = _VERSION.fullmatch(tag) if isinstance(tag, str) else None
    if match is not None:
        return (*map(int, match.group(1, 2, 3)), match.group(4) is None)
    return None


class ReleaseChecker(QObject):
    changed = Signal()
    new_release = Signal(str)

    def __init__(self, settings, parent):
        super().__init__(parent)
        self.settings = settings
        try:
            self.version = (ROOT / "packaging" / "VERSION").read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            self.version = ""
        self._installed = version_key(self.version)
        self.release_tag = None
        self.managed = launcher_managed()
        self.status = "由启动器自动检查更新" if self.managed else "尚未检查更新"
        self._running = False
        self._reply = None
        self._notify = False
        self._network = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.check(notify=True))

    @property
    def automatic(self):
        return not self.managed and self.settings.value("updates/automatic", True, type=bool)

    @property
    def checking(self):
        return self._reply is not None

    def start(self):
        """Begin background checks after the pet has finished starting up."""
        self._running = True
        if self.automatic and self._installed is not None:
            self._timer.start(3000)

    def stop(self):
        self._running = False
        self._timer.stop()
        if self._reply is not None:
            reply, self._reply = self._reply, None
            reply.finished.disconnect(self._finished)
            reply.abort()
            reply.deleteLater()

    def set_automatic(self, enabled):
        if self.managed:
            return
        self.settings.setValue("updates/automatic", enabled)
        if enabled and self._running and self._installed is not None:
            self._timer.start(1000)
        else:
            self._timer.stop()

    def check(self, *, notify=False):
        if self._installed is None:
            self.status = "当前版本号无法读取"
            self.changed.emit()
            return
        if self._running and self.automatic:
            self._timer.start(CHECK_INTERVAL_MS)
        if self.checking:
            return
        request = QNetworkRequest(QUrl(LATEST_RELEASE_API))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"User-Agent", b"ArknightsDesktopPet")
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
        request.setTransferTimeout(8000)
        self._notify = notify
        if self._network is None:
            self._network = QNetworkAccessManager(self)
        self._reply = self._network.get(request)
        self._reply.finished.connect(self._finished)
        self.status = "正在检查 GitHub…"
        self.changed.emit()

    def _finished(self):
        reply, self._reply = self._reply, None
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise ValueError("Release request failed")
            release = json.loads(bytes(reply.readAll()))
            if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
                raise ValueError("Expected a published final release")
            tag = release.get("tag_name")
            version = version_key(tag)
            if version is None or not version[-1]:
                raise ValueError("Unrecognized release tag")
        except ValueError:
            self.status = "暂时无法检查更新，可以稍后重试"
        else:
            self.release_tag = tag if version > self._installed else None
            self.status = f"发现正式版 {tag}" if self.release_tag else "暂无更新"
            if self._notify and self.automatic and self.release_tag:
                last = self.settings.value("updates/lastNotice", "", type=str)
                if last != tag:
                    self.settings.setValue("updates/lastNotice", tag)
                    self.new_release.emit(tag)
        finally:
            reply.deleteLater()
        self.changed.emit()

    def open_release(self):
        url = f"{RELEASES_URL}/tag/{self.release_tag}" if self.release_tag else f"{RELEASES_URL}/latest"
        QDesktopServices.openUrl(QUrl(url))
