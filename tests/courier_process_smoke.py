"""Exercise automatic courier return in two independent native Qt event loops."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def run_peer(folder, sender, hold):
    from PySide6.QtCore import QPointF, QSettings, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtNetwork import QHostAddress
    from PySide6.QtWidgets import QApplication, QWidget

    sys.path.insert(0, str(ROOT))
    from file_courier import FileCourier
    from pet import Amiya
    from rig import CHEST
    from roaming_ui import RoamingDesktop

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    own, peer = ("sender", "receiver") if sender else ("receiver", "sender")
    store = QSettings(str(folder / (own + ".ini")), QSettings.IniFormat)
    payload = folder / "送件测试.bin"
    with (patch("pet.QSettings", return_value=store),
          patch.object(FileCourier, "directory", property(lambda _: folder / "inbox"))):
        home = Amiya("缪尔赛思" if sender else "阿米娅")
        desk = RoamingDesktop(home, identity_directory=folder / own)
        home.show()
        # Isolate discovery from the user's LAN and disable random roaming.
        desk.net.local_networks = lambda: []
        desk.net.wall = lambda *args, **kwargs: None
        desk.net.rename(own)
        desk.net.start(QHostAddress.LocalHost, 0)
        address = folder / (own + ".address")
        scratch = address.with_suffix(".tmp")
        scratch.write_text(json.dumps([desk.net.udp.localPort(), desk.net.identity]))
        scratch.replace(address)

        sent = visited = held = False
        previous_tick = None
        def poll():
            nonlocal sent, visited, held, previous_tick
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
                    assert desk.files.drop(home, [payload])
                    desk.files.parcels[0].shelf.clicked.emit()
                    sent = True
                if (sent and (folder / "received").exists() and not desk.net.active
                        and not desk.files.parcels and home.mode in ("walk", "hover")):
                    assert home.isVisible() and not home.body_region.isEmpty()
                    (folder / "done").touch()
            elif desk.guests:
                visited = True
                guest, = desk.guests.values()
                if hold and not held and guest.mode in ("walk", "hover"):
                    point = guest.origin + guest.basis().map(guest.rig.grip_point(CHEST, 0))
                    press = QMouseEvent(QMouseEvent.MouseButtonPress, point, point + QPointF(guest.pos()),
                                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
                    QApplication.sendEvent(guest, press)
                    assert guest.mode == "held" and QWidget.mouseGrabber() is guest
                    held = True
            elif visited and not desk.leaving and not (folder / "received").exists():
                parcel, = desk.files.parcels
                assert not hold or held
                assert QWidget.mouseGrabber() is None
                assert parcel.state == "received" and parcel.landing_screen is not None
                assert parcel.shelf.isVisible() and home.isVisible()
                assert parcel.paths[0].read_bytes() == payload.read_bytes()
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
        sys.exit(run_peer(Path(sys.argv[1]), sys.argv[2] == "sender", sys.argv[3] == "held"))
    for scenario in ("unclaimed", "held"):
        run_pair(scenario)
