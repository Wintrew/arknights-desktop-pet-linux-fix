"""Exercise automatic courier return in two independent Qt processes."""
import ctypes as ct
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def cocoa_window_probe():
    from ctypes.util import find_library

    class NSPoint(ct.Structure):
        _fields_ = [("x", ct.c_double), ("y", ct.c_double)]

    objc = ct.CDLL(find_library("objc"))
    objc.sel_registerName.argtypes = [ct.c_char_p]
    objc.sel_registerName.restype = ct.c_void_p
    objc.objc_getClass.argtypes = [ct.c_char_p]
    objc.objc_getClass.restype = ct.c_void_p
    window_class = objc.objc_getClass(b"NSWindow")

    def method(name, result, *args):
        function = ct.CFUNCTYPE(result, ct.c_void_p, ct.c_void_p, *args)(("objc_msgSend", objc))
        selector = objc.sel_registerName(name)
        return lambda target, *values: function(target, selector, *values)

    get_window = method(b"window", ct.c_void_p)
    is_visible = method(b"isVisible", ct.c_bool)
    on_space = method(b"isOnActiveSpace", ct.c_bool)
    alpha = method(b"alphaValue", ct.c_double)
    number = method(b"windowNumber", ct.c_long)
    window_at = method(b"windowNumberAtPoint:belowWindowWithWindowNumber:", ct.c_long, NSPoint, ct.c_long)
    order_out = method(b"orderOut:", None, ct.c_void_p)

    def hit(pet, point):
        from PySide6.QtGui import QGuiApplication
        window = get_window(int(pet.winId()))
        if not window or not is_visible(window) or not on_space(window) or alpha(window) <= .01:
            return False
        # Qt's global origin is the primary screen's upper left, AppKit's its lower left.
        pos = pet.mapToGlobal(point)
        height = QGuiApplication.primaryScreen().geometry().height()
        return window_at(window_class, NSPoint(pos.x() + .5, height - pos.y() - .5), 0) == number(window)

    def hide(pet):
        window = get_window(int(pet.winId()))
        order_out(window, None)
        assert not is_visible(window), "AppKit did not order out the test window"

    return hit, hide


def windows_window_probe():
    from ctypes import wintypes as wt

    user = ct.windll.user32
    user.IsWindowVisible.argtypes = user.IsIconic.argtypes = [wt.HWND]
    user.ClientToScreen.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
    user.WindowFromPoint.argtypes = [wt.POINT]
    user.WindowFromPoint.restype = wt.HWND
    user.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    user.GetAncestor.restype = wt.HWND
    user.ShowWindow.argtypes = [wt.HWND, ct.c_int]
    get_attribute = ct.windll.dwmapi.DwmGetWindowAttribute
    get_attribute.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]

    def hit(pet, point):
        window = int(pet.winId())
        cloaked = wt.DWORD()
        if (not user.IsWindowVisible(window) or user.IsIconic(window) or
                get_attribute(window, 14, ct.byref(cloaked), ct.sizeof(cloaked)) != 0 or cloaked.value):
            return False
        scale = pet.devicePixelRatioF()
        pos = wt.POINT(round(point.x() * scale), round(point.y() * scale))
        return user.ClientToScreen(window, ct.byref(pos)) and user.GetAncestor(user.WindowFromPoint(pos), 2) == window

    def hide(pet):
        window = int(pet.winId())
        user.ShowWindow(window, 0)  # SW_HIDE
        assert not user.IsWindowVisible(window), "Win32 did not hide the test window"

    return hit, hide


def visible_body_pixel(pet, screen, native_hit):
    if not pet.isVisible() or not pet.windowHandle().isExposed() or pet.display != screen:
        return False
    return any(native_hit(pet, pos) for pos in opaque_body_samples(pet, screen))


def opaque_body_samples(pet, screen):
    from PySide6.QtCore import QPoint
    region = pet.body_region
    box = region.boundingRect().intersected(screen.availableGeometry().translated(-pet.pos()))
    frame = pet.logical_hit_image()
    # Sample opaque sprite pixels away from the moving edges. The native hit test
    # also catches an ordered-out, cloaked or covered window with valid Qt geometry.
    for y in range(box.top(), box.bottom() + 1, 8):
        for x in range(box.left(), box.right() + 1, 8):
            pos = QPoint(x, y)
            if region.contains(pos) and frame.pixelColor(pos).alpha() >= 200:
                yield pos


def window_diagnostics(pet, screen):
    points = list(opaque_body_samples(pet, screen))
    handle = pet.windowHandle()
    state = dict(mode=pet.mode, qtVisible=pet.isVisible(), exposed=handle.isExposed(),
                 qtState=handle.windowState().name, qtRect=pet.geometry().getRect(),
                 body=pet.body_region.boundingRect().getRect(), sampledPixels=len(points),
                 display=pet.display.name(), expected=screen.name(), available=screen.availableGeometry().getRect(),
                 handleScreen=handle.screen().name(), scale=pet.devicePixelRatioF())
    if sys.platform != "win32":
        return state

    from ctypes import wintypes as wt
    user = ct.windll.user32
    user.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    user.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]

    def describe(hwnd):
        bounds = wt.RECT()
        pid = wt.DWORD()
        name = ct.create_unicode_buffer(160)
        user.GetWindowRect(hwnd, ct.byref(bounds))
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        user.GetClassNameW(hwnd, name, len(name))
        cloak = wt.DWORD()
        result = ct.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ct.byref(cloak), ct.sizeof(cloak))
        return dict(hwnd=hwnd, pid=pid.value, cls=name.value, rect=(bounds.left, bounds.top, bounds.right, bounds.bottom),
                    visible=user.IsWindowVisible(hwnd), iconic=user.IsIconic(hwnd), cloak=(result, cloak.value),
                    exStyle=hex(user.GetWindowLongW(hwnd, -20) & 0xffffffff))

    hwnd = int(pet.winId())
    state["sender"] = describe(hwnd)
    state["hits"] = []
    if points:
        for point in (points[0], points[len(points)//2], points[-1]):
            pos = wt.POINT(round(point.x() * state["scale"]), round(point.y() * state["scale"]))
            converted = bool(user.ClientToScreen(hwnd, ct.byref(pos)))
            hit = user.WindowFromPoint(pos) if converted else None
            state["hits"].append(dict(local=point.toTuple(), desktop=(pos.x, pos.y), converted=converted,
                                      top=describe(user.GetAncestor(hit, 2)) if hit else None))
    return state


def run_peer(folder, sender, mode):
    from PySide6.QtCore import QPointF, QSettings, Qt, QTimer
    from PySide6.QtGui import QCursor, QMouseEvent
    from PySide6.QtNetwork import QHostAddress
    from PySide6.QtWidgets import QApplication, QWidget

    sys.path.insert(0, str(ROOT))
    from deskpet.network.file_courier import FileCourier
    from pet import Amiya
    from deskpet.animation.rig import CHEST
    from deskpet.network.roaming_ui import RoamingDesktop

    app = QApplication([])
    probes = {"cocoa": cocoa_window_probe, "windows": windows_window_probe}
    if app.platformName() in probes:
        native_hit, native_hide = probes[app.platformName()]()
    elif sys.platform.startswith("linux"):
        native_hit = lambda pet, point: app.topLevelAt(pet.mapToGlobal(point)) is pet
        native_hide = None
    else:
        raise RuntimeError(f"A native Cocoa or Windows desktop is required, got {app.platformName()}")
    hold = mode == "held"
    app.setQuitOnLastWindowClosed(False)
    own, peer = ("sender", "receiver") if sender else ("receiver", "sender")
    store = QSettings(str(folder / (own + ".ini")), QSettings.IniFormat)
    payload = folder / "送件测试.bin"
    with (patch("pet.QSettings", return_value=store), patch("deskpet.network.lan.random", wraps=random) as travel_random,
          patch.object(FileCourier, "directory", property(lambda _: folder / "inbox"))):
        home = Amiya("缪尔赛思" if sender else "阿米娅")
        desk = RoamingDesktop(home, identity_directory=folder / own)
        current = app.screenAt(QCursor.pos()) or app.primaryScreen()
        home.display = next((s for s in app.screens() if s != current), current) if sender and hold else current
        area = home.display.availableGeometry()
        home.root = QPointF(area.x() + area.width() * (.3 if sender else .8), area.bottom() - 6)
        home.redraw()
        home.show()
        # Isolate discovery from the user's LAN and make only the injected trip succeed.
        desk.net.local_networks = lambda: []
        travel_random.random.return_value = 1.
        desk.net.rename(own)
        desk.net.start(QHostAddress.LocalHost, 0)
        address = folder / (own + ".address")
        scratch = address.with_suffix(".tmp")
        scratch.write_text(json.dumps([desk.net.udp.localPort(), desk.net.identity]))
        scratch.replace(address)

        sent = visited = held = saw_return = False
        return_screen = None
        visibility_deadline = None
        if sender:
            if hold:
                # Only disturb this test's hidden sender. Its return must restore the
                # native window even when the system retained a minimized state.
                home.walkedOut.connect(lambda: home.setWindowState(home.windowState() | Qt.WindowMinimized))

            def returning(*args):
                nonlocal saw_return, return_screen
                if saw_return:
                    return
                saw_return = True
                return_screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
                assert home.mode == "portal-enter" and home.body_region.isEmpty(), "expected a clipped first return frame"
                if hold and native_hide:
                    # Model an OS-suppressed tool window at the transparent first
                    # frame. A later painted frame must become visible without recall.
                    native_hide(home)
            desk.net.courierReturning.connect(returning)
            desk.net.awayChanged.connect(lambda away: None if away else returning())

        previous_tick = None
        def poll():
            nonlocal sent, visited, held, previous_tick, visibility_deadline
            now = time.monotonic()
            if previous_tick is not None and now - previous_tick > 5:
                raise RuntimeError(f"{own} event loop stalled for {now - previous_tick:.1f}s")
            previous_tick = now
            if (folder / "done").exists():
                app.quit()
                return
            peer_address = folder / (peer + ".address")
            if not peer_address.exists():
                return
            port, identity = json.loads(peer_address.read_text())
            if identity not in desk.net.file_devices():
                desk.net.announce(QHostAddress.LocalHost, port)
                return
            trusted = folder / (own + ".trusted")
            if not trusted.exists():
                desk.files.trust.grant(identity, peer)
                desk.files.devices_changed()
                trusted.touch()

            if sender:
                if not sent and (folder / (peer + ".trusted")).exists():
                    payload.write_bytes(os.urandom(512 * 1024))
                    if hold:
                        travel_random.random.return_value = 0.
                        home.wallHit.emit(1)
                        travel_random.random.return_value = 1.
                        assert desk.net.pending and not desk.net.pending.offer.get("delivery")
                    assert desk.files.drop(home, [payload])
                    desk.files.parcels[0].shelf.clicked.emit()
                    sent = True
                if (sent and (folder / "received").exists() and not desk.net.active and not desk.net.pending
                        and not desk.files.parcels and home.mode in ("walk", "hover")):
                    assert saw_return, "sender never entered the return portal"
                    if visible_body_pixel(home, return_screen, native_hit):
                        (folder / "done").touch()
                    elif visibility_deadline is None:
                        visibility_deadline = now + 3
                    elif now >= visibility_deadline:
                        detail = window_diagnostics(home, return_screen)
                        raise AssertionError(f"{app.platformName()} could not see the sender: {json.dumps(detail)}")
            elif desk.guests:
                guest, = desk.guests.values()
                if not guest.visit_link.offer.get("delivery"):
                    return
                visited = True
                if mode == "claimed" and desk.files.parcels:
                    parcel, = desk.files.parcels
                    assert parcel.state == "received" and parcel.courier is guest.visit_link
                    assert parcel.paths[0].read_bytes() == payload.read_bytes()
                    parcel.shelf.saveRequested.emit()
                    assert not desk.files.parcels, "claiming did not release the delivery"
                if hold and not held and guest.mode in ("walk", "hover"):
                    point = guest.origin + guest.basis().map(guest.rig.grip_point(CHEST, 0))
                    press = QMouseEvent(QMouseEvent.MouseButtonPress, point, point + QPointF(guest.pos()),
                                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
                    QApplication.sendEvent(guest, press)
                    assert guest.mode == "held" and QWidget.mouseGrabber() is guest
                    held = True
            elif visited and not desk.leaving and not (folder / "received").exists():
                assert not hold or held
                assert QWidget.mouseGrabber() is None
                assert home.isVisible()
                if mode != "claimed":
                    parcel, = desk.files.parcels
                    assert parcel.state == "received" and parcel.landing_screen is not None
                    assert parcel.shelf.isVisible() and parcel.paths[0].read_bytes() == payload.read_bytes()
                (folder / "received").touch()

        def fail(error_type, error, tb):
            traceback.print_exception(error_type, error, tb)
            app.exit(1)

        sys.excepthook = fail  # Qt normally keeps running after a Python slot raises.
        timer = QTimer()
        timer.timeout.connect(poll)
        timer.start(80)
        try:
            return app.exec()
        finally:
            timer.stop()
            desk.close()


def run_pair(mode):
    with tempfile.TemporaryDirectory() as folder:
        processes = []
        try:
            for peer in ("sender", "receiver"):
                processes.append(subprocess.Popen([sys.executable, __file__, folder, peer, mode]))
            deadline = time.monotonic() + 65
            while any(p.poll() is None for p in processes):
                if any(p.returncode not in (None, 0) for p in processes):
                    raise RuntimeError(f"A {mode} delivery peer failed")
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"The {mode} delivery did not return home")
                time.sleep(.1)
            if any(p.returncode for p in processes):
                raise RuntimeError(f"A {mode} delivery peer exited with an error")
        finally:
            for p in processes:
                if p.poll() is None:
                    p.kill()
                p.wait()
    print(f"{mode}: received file and sender returned", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 4:
        sys.exit(run_peer(Path(sys.argv[1]), sys.argv[2] == "sender", sys.argv[3]))
    for scenario in ("unclaimed", "held", "claimed"):
        run_pair(scenario)
