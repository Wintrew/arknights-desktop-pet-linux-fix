"""Window frames from KWin, including native Wayland clients on Plasma.

The pet runs as an X11 client through XWayland. X11 only exposes XWayland
windows, so ordinary Wayland applications would never offer a window edge.
A short KWin script reports every window here; the compositor already keeps
the override-redirect pet surface above normal windows.
"""
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import zlib

from PySide6.QtCore import QObject, QRect, QStandardPaths, Slot

try:
    from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage
except ImportError:  # A minimal Qt build without the session-bus module.
    QDBus = QDBusConnection = QDBusMessage = None

SERVICE = "org.arknights.DesktopPet.Windows"
PATH = "/Windows"
PLUGIN = "arknights-desktop-pet-windows"

_SCRIPT = r"""(function () {
    var own = %(pid)d;
    var last = null;
    function emit() {
        if (!workspace.windowList) {
            callDBus("%(service)s", "%(path)s", "%(service)s", "Report",
                     JSON.stringify({token: "%(token)s", unsupported: true}));
            return;
        }
        var list = workspace.windowList();
        var windows = [];
        for (var i = 0; i < list.length; ++i) {
            var w = list[i], fg = w.frameGeometry;
            if (!fg || w.pid === own) continue;
            var desks = [], acts = [];
            if (w.desktops) for (var d = 0; d < w.desktops.length; ++d) desks.push(String(w.desktops[d].id));
            if (w.activities) for (var a = 0; a < w.activities.length; ++a) acts.push(String(w.activities[a]));
            windows.push({id: String(w.internalId), x: fg.x, y: fg.y,
                          w: fg.width, h: fg.height, pid: w.pid, stack: w.stackingOrder,
                          normal: !!w.normalWindow, dialog: !!w.dialog,
                          special: !!w.specialWindow, desktop: !!w.desktopWindow,
                          minimized: !!w.minimized, hidden: !!w.hidden,
                          deleted: !!w.deleted, all: !!w.onAllDesktops,
                          desks: desks, acts: acts});
        }
        var text = JSON.stringify({
            token: "%(token)s",
            desktop: String(workspace.currentDesktop ? workspace.currentDesktop.id : ""),
            activity: String(workspace.currentActivity || ""),
            windows: windows
        });
        if (text !== last) {
            last = text;
            callDBus("%(service)s", "%(path)s", "%(service)s", "Report", text);
        }
    }
    function watch(w) {
        var signals = ["frameGeometryChanged", "clientGeometryChanged", "minimizedChanged",
                       "hiddenChanged", "desktopsChanged", "activitiesChanged",
                       "stackingOrderChanged", "fullScreenChanged"];
        for (var i = 0; i < signals.length; ++i) {
            try { w[signals[i]].connect(emit); } catch (e) {}
        }
    }
    var list = workspace.windowList ? workspace.windowList() : [];
    for (var i = 0; i < list.length; ++i) if (list[i].pid !== own) watch(list[i]);
    workspace.windowAdded.connect(function (w) { if (w.pid !== own) watch(w); emit(); });
    workspace.windowRemoved.connect(emit);
    workspace.windowActivated.connect(emit);
    workspace.currentDesktopChanged.connect(emit);
    workspace.currentActivityChanged.connect(emit);
    emit();
})();
"""


def _applicable(app):
    if QDBusConnection is None or not sys.platform.startswith("linux"):
        return False
    if app is None or app.platformName() != "xcb":
        return False
    if (os.environ.get("XDG_SESSION_TYPE") != "wayland"
            and not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("WAYLAND_SOCKET")):
        return False
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    return "KDE" in desktop or "PLASMA" in desktop


class _Receiver(QObject):
    def __init__(self, tracker):
        super().__init__()
        self.tracker = tracker

    @Slot(str)
    def Report(self, text):
        self.tracker.update(text)


class Tracker:
    """Keep the latest KWin desktop window list for the perch logic."""

    def __init__(self):
        self.lock = threading.Lock()
        self.windows = []
        self.known = set()
        self.updated = 0.
        self.started = False
        self.ready_to_serve = False
        self.receiver = None
        self.script_path = None
        self.ids = {}
        self.token = secrets.token_hex(8)
        self.plugin = PLUGIN

    def start(self, app=None):
        if self.started:
            return
        self.started = True
        if not _applicable(app):
            return
        try:
            bus = QDBusConnection.sessionBus()
            if (not bus.isConnected()
                    or not bus.interface().isServiceRegistered("org.kde.KWin").value()):
                return
            if not bus.registerService(SERVICE):
                return
            self.receiver = _Receiver(self)
            if not bus.registerObject(PATH, SERVICE, self.receiver, QDBusConnection.ExportAllSlots):
                bus.unregisterService(SERVICE)
                return
            script = _SCRIPT % {"pid": os.getpid(), "service": SERVICE, "path": PATH,
                                "token": self.token}
            handle, self.script_path = tempfile.mkstemp(
                prefix="arknights-pet-", suffix=".js",
                dir=QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation) or None)
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(script)
            self._unload(bus)
            reply = self._call(bus, "/Scripting", "org.kde.kwin.Scripting", "loadScript",
                               self.script_path, self.plugin)
            if reply is None or not reply.arguments():
                self.stop()
                return
            script_id = int(reply.arguments()[0])
            self._call(bus, f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "run")
            # KWin only starts executing newly loaded scripts once the global
            # scripting engine is running; run() alone is a no-op after a
            # previous script unloaded it.
            self._call(bus, "/Scripting", "org.kde.kwin.Scripting", "start")
            self.ready_to_serve = True
            app.aboutToQuit.connect(self.stop)
        except (RuntimeError, ValueError, OSError):
            self.stop()

    @staticmethod
    def _call(bus, path, interface, method, *arguments):
        message = QDBusMessage.createMethodCall("org.kde.KWin", path, interface, method)
        for argument in arguments:
            message << argument
        reply = bus.call(message, QDBus.Block, 2000)
        return reply if reply.type() == QDBusMessage.MessageType.ReplyMessage else None

    def _unload(self, bus):
        self._call(bus, "/Scripting", "org.kde.kwin.Scripting", "unloadScript", self.plugin)

    def stop(self):
        self.ready_to_serve = False
        if QDBusConnection is None:
            return
        try:
            bus = QDBusConnection.sessionBus()
            if bus.isConnected():
                self._unload(bus)
                bus.unregisterObject(PATH)
                bus.unregisterService(SERVICE)
        except RuntimeError:
            pass
        if self.script_path:
            try:
                os.unlink(self.script_path)
            except OSError:
                pass
            self.script_path = None

    def id_for(self, internal):
        """Stable negative ids keep KWin hosts apart from X11 window ids."""
        value = self.ids.get(internal)
        if value is None:
            value = -1-(zlib.crc32(internal.encode("utf-8")) & 0x7fffffff)
            self.ids[internal] = value
        return value

    def update(self, text):
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            return
        if data.get("token") != self.token:
            return
        if data.get("unsupported"):
            self.ready_to_serve = False
            return
        desktop = str(data.get("desktop") or "")
        activity = str(data.get("activity") or "")
        entries = []
        known = set()
        own = os.getpid()
        for item in data.get("windows") or ():
            try:
                internal = str(item["id"])
                if not internal or item.get("pid") == own:
                    continue
                window_id = self.id_for(internal)
                known.add(window_id)
                if (item.get("deleted") or item.get("minimized") or item.get("hidden")
                        or item.get("desktop")):
                    continue
                if not item.get("all") and item.get("desks") and desktop not in item["desks"]:
                    continue
                if item.get("acts") and activity and activity not in item["acts"]:
                    continue
                width, height = round(item["w"]), round(item["h"])
                if width <= 0 or height <= 0:
                    continue
                seatable = bool(item.get("normal")) and not item.get("dialog") and not item.get("special")
                entries.append((item.get("stack") or 0, WindowFrame(
                    window_id, QRect(round(item["x"]), round(item["y"]), width, height), seatable)))
            except (KeyError, TypeError, ValueError):
                continue
        entries.sort(key=lambda entry: -entry[0])
        with self.lock:
            self.windows = [entry[1] for entry in entries]
            self.known = known
            self.updated = time.monotonic()

    def ready(self):
        # A static desktop may not produce another KWin event for minutes.
        return self.ready_to_serve and self.updated > 0.

    def snapshot(self, screen=None):
        if not self.ready():
            return []
        with self.lock:
            windows = list(self.windows)
        if screen is None:
            return windows
        bounds = screen.geometry()
        return [window for window in windows if bounds.intersects(window.rect)]

    def exists(self, window_id):
        if not self.ready():
            return False
        with self.lock:
            return window_id in self.known


class WindowFrame:
    """Same shape as WindowEdge; converted lazily to avoid a circular import."""
    __slots__ = ("id", "rect", "seatable")

    def __init__(self, window_id, rect, seatable):
        self.id = window_id
        self.rect = rect
        self.seatable = seatable


tracker = Tracker()


def start(app=None):
    tracker.start(app)
