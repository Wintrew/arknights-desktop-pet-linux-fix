"""Coordinate the pet's file shelf, local peer selection and courier visits."""
from dataclasses import dataclass
from pathlib import Path
import stat

from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QToolTip

from file_transfer import FileTransfer, MAX_FILES, MAX_FILE_SIZE
from file_widgets import DevicePicker, FileShelf, ReceiveOffer


@dataclass(eq=False)
class Parcel:
    pet: object
    paths: tuple
    shelf: FileShelf
    state: str = "draft"
    job: str = ""
    peer: str = ""
    name: str = ""
    offered_names: tuple = ()
    fraction: float = 0.
    picker: object = None
    courier: object = None


class FileCourier:
    def __init__(self, desk):
        self.desk, self.net = desk, desk.net
        self.transport = FileTransfer(self.net, desk.home)
        self.parcels = []
        self.offers = {}
        self.jobs = {}
        self.position_timer = QTimer(desk.home)
        self.position_timer.setTimerType(Qt.PreciseTimer)
        self.position_timer.setInterval(16)
        self.position_timer.timeout.connect(self.position)
        self.net.started.connect(self.start)
        self.net.stopping.connect(self.stop_network)
        self.net.peersChanged.connect(self.devices_changed)
        self.net.deliveryFailed.connect(self.visit_failed)
        self.net.accept_delivery = self.accept_delivery
        self.transport.offered.connect(self.offer)
        self.transport.started.connect(self.started)
        self.transport.progress.connect(self.progress)
        self.transport.finished.connect(self.finished)
        self.transport.failed.connect(self.failed)

    @property
    def directory(self):
        downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        return Path(downloads or Path.home() / "Downloads") / "明日方舟桌宠"

    def start(self, address):
        try:
            self.net.file_port = self.transport.start(address)
        except OSError as exc:
            self.tip(f"文件接收服务无法启动：{exc}")

    @staticmethod
    def tip(message):
        QToolTip.showText(QCursor.pos(), message)

    def new_parcel(self, pet, paths=()):
        item = Parcel(pet, tuple(paths), FileShelf())
        self.parcels.append(item)
        item.shelf.clicked.connect(lambda: self.activate(item))
        item.shelf.discarded.connect(lambda: self.take(item))
        item.shelf.exported.connect(lambda: self.take(item))
        item.shelf.cancelled.connect(lambda: self.cancel(item))
        if not self.position_timer.isActive():
            self.position_timer.start()
        return item

    def drop(self, pet, paths):
        try:
            paths = tuple(dict.fromkeys(Path(path).absolute() for path in paths))
            if not 0 < len(paths) <= MAX_FILES:
                raise ValueError(f"每批最多 {MAX_FILES} 个文件")
            for path in paths:
                info = path.stat()
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError(f"请拖入普通文件：{path.name}")
                if info.st_size > MAX_FILE_SIZE:
                    raise ValueError(f"{path.name} 超过了单文件 1 GB 上限")
        except (ValueError, OSError) as exc:
            self.tip(str(exc))
            return False
        item = self.new_parcel(pet, paths)
        self.refresh(item)
        self.position()
        if len(self.net.file_devices()) > 1:
            # Finish the operating system's incoming drag before taking focus.
            QTimer.singleShot(0, self.desk.home, lambda: self.show_picker(item))
        return True

    def update_hand(self, pet):
        pet.carry_files(any(item.pet is pet and item.paths for item in self.parcels))

    def refresh(self, item):
        state = item.state
        caption, fraction, cancellable = "", None, False
        if state == "draft":
            devices = self.net.file_devices()
            if len(devices) == 1:
                caption = "发送给 " + next(iter(devices.values())).name
            elif devices:
                caption = "选择接收设备"
            else:
                caption = "文件暂存 · 拖出取走"
        elif state in ("sending", "receiving"):
            caption = ("发送给 " if state == "sending" else "接收自 ") + item.name
            fraction, cancellable = min(.99, item.fraction), True
        elif state == "retry":
            caption = "继续发送给 " + item.name
        elif state == "waiting":
            caption, cancellable = "等待对方续传", True
        elif state == "dispatch":
            caption, fraction = "已送达 " + item.name, 1.
        elif state == "received":
            caption = "来自 " + item.name + " · 拖出取走"
        item.shelf.set_content(item.paths, caption, progress=fraction, cancellable=cancellable, offered_names=item.offered_names)
        self.update_hand(item.pet)

    def position(self):
        if any(item.state == "dispatch" for item in self.parcels):
            self.dispatch_pending()
        above = {}
        for item in self.parcels:
            pet, shelf = item.pet, item.shelf
            if ((not pet.isVisible() and item.state == "dispatch")
                    or (pet.portal and pet.body_region.isEmpty())):
                shelf.hide()
                continue
            anchor = pet if pet.isVisible() else next((g for g in self.desk.guests.values() if g.isVisible()), None)
            shift = above.get(anchor, 0)
            if anchor:
                shelf.place(anchor, shift)
            else:
                screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
                area = screen.availableGeometry()
                shelf.move(area.right()-shelf.width()-16, max(area.top(), area.bottom()-shelf.height()-16-shift))
            above[anchor] = shift + shelf.height()+4
            if not shelf.isVisible():
                shelf.show()

    def devices_changed(self):
        for item in tuple(self.parcels):
            if item.picker is not None:
                item.picker.set_devices(self.devices())
            if item.state == "draft":
                self.refresh(item)

    def devices(self):
        return sorted(((key, p.name, p.role, p.address.toString().removeprefix("::ffff:"))
                       for key, p in self.net.file_devices().items()), key=lambda d: (d[1].casefold(), d[3], d[0]))

    def activate(self, item):
        if item.state == "draft":
            self.choose(item)
        elif item.state == "retry":
            item.state = "sending"
            self.refresh(item)
            self.transport.retry(item.job)
        elif item.state == "received":
            self.tip("按住手中的文件或头顶文件图标，拖到要保存的位置")

    def choose(self, item):
        devices = self.devices()
        if not devices:
            self.tip("两台电脑都开启局域网穿屏后，即可发送。文件仍可从桌宠拖出。")
            return
        if len(devices) == 1 and item.picker is None:
            self.send(item, devices[0][0])
            return
        self.show_picker(item)

    def show_picker(self, item):
        if item not in self.parcels or item.state != "draft":
            return
        if item.picker is None:
            devices = self.devices()
            dialog = DevicePicker(devices)
            item.picker = dialog
            dialog.chosen.connect(lambda key: self.send(item, key))
            def closed():
                item.picker = None
                dialog.deleteLater()
            dialog.finished.connect(closed)
        self.show_dialog(item.picker, item.pet)

    @staticmethod
    def show_dialog(dialog, pet):
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        if pet.isVisible():
            dialog.adjustSize()
            area = pet.display.availableGeometry()
            center = pet.mapToGlobal(pet.body_region.boundingRect().center())
            x = max(area.left(), min(center.x()-dialog.width()//2, area.right()-dialog.width()+1))
            y = max(area.top(), min(center.y()-dialog.height(), area.bottom()-dialog.height()+1))
            dialog.move(x, y)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def send(self, item, key):
        if item not in self.parcels or item.state != "draft":
            return
        peer = self.net.file_devices().get(key)
        if not peer or item not in self.parcels or item.state != "draft":
            self.tip("设备已离线")
            return
        try:
            job = self.transport.send(key, item.paths)
        except ValueError as exc:
            self.tip(str(exc))
            return
        item.state, item.peer, item.name, item.job = "sending", key, peer.name, job
        # The selected recipient always sees this computer's operator as the sender.
        if self.net.active and not self.net.active.offer.get("delivery"):
            self.net.recall()
        if item.pet is not self.desk.home and self.desk.home.isVisible():
            source, item.pet = item.pet, self.desk.home
            self.update_hand(source)
        self.jobs[job] = item
        self.refresh(item)

    def offer(self, job, peer_id, files):
        peer = self.net.file_devices().get(peer_id)
        if not peer:
            self.transport.reject(job)
            return
        dialog = ReceiveOffer(peer.name, peer.role, files)
        self.offers[job] = dialog
        def decided(accepted):
            if self.offers.pop(job, None) is not dialog:
                return
            if accepted:
                item = self.new_parcel(self.desk.home)
                item.state, item.job, item.peer, item.name = "receiving", job, peer_id, peer.name
                item.offered_names = tuple(name for name, _ in files)
                self.jobs[job] = item
                self.refresh(item)
                self.transport.accept(job, self.directory)
            else:
                self.transport.reject(job)
            dialog.deleteLater()
        dialog.accepted.connect(lambda: decided(True))
        dialog.rejected.connect(lambda: decided(False))
        self.show_dialog(dialog, self.desk.home)

    def started(self, job, peer, outgoing):
        item = self.jobs.get(job)
        if item and not outgoing:
            item.state = "receiving"
            self.refresh(item)

    def progress(self, job, done, total):
        item = self.jobs.get(job)
        if item and item.state in ("sending", "receiving"):
            item.fraction = done/total if total else 0.
            self.refresh(item)

    def failed(self, job, reason, retryable):
        dialog = self.offers.get(job)
        if dialog and not retryable:
            dialog.reject()
        item = self.jobs.get(job)
        if not item:
            return
        if retryable:
            item.state = "retry" if item.paths else "waiting"
            self.refresh(item)
        elif item.paths:
            self.jobs.pop(job, None)
            item.state, item.job = "draft", ""
            self.refresh(item)
        else:
            self.remove(item)
        self.tip(reason)

    def cancel(self, item):
        if item.job:
            self.transport.cancel(item.job)

    def finished(self, job, paths):
        item = self.jobs.get(job)
        if not item:
            return
        if paths:
            item.state, item.paths = "received", tuple(paths)
            for link, guest in self.desk.guests.items():
                if link.peer == item.peer and guest.mode not in ("exit", "portal-exit"):
                    old_pet, item.pet = item.pet, guest
                    item.courier = link if link.offer.get("delivery") else None
                    self.update_hand(old_pet)
                    break
            self.refresh(item)
            return
        item.state = "dispatch"
        self.refresh(item)
        self.dispatch_pending()

    def dispatch_pending(self):
        # A pet can deliver several bundles on one visit and queue another destination.
        home = self.desk.home
        for item in tuple(self.parcels):
            if item.state != "dispatch" or item.job == self.desk.outbound_delivery:
                continue
            if not self.net.identity or item.peer not in self.net.destinations():
                self.visit_failed(item.job)
            elif self.net.active:
                if self.net.active.peer == item.peer and not self.net.return_portal:
                    self.remove(item)
            elif not self.net.pending and not home.portal:
                if item.pet is not home:
                    source, item.pet = item.pet, home
                    self.update_hand(source)
                    self.refresh(item)
                direction = home.portal_direction()
                self.net.begin_visit(item.peer, dict(role=home.rig.name, size=home.size_percent, direction=direction,
                                                     phase=home.rig.walk_phase(), delivery=item.job))
                return

    def accept_delivery(self, peer, job):
        item = self.jobs.get(job)
        return bool(item and item.peer == peer and item.state in ("receiving", "received"))

    def visit_failed(self, job):
        item = self.jobs.get(job)
        if item and item.state == "dispatch":
            self.tip("文件已送达，对方可从文件架取走")
            self.remove(item)

    def arrival(self, job, link, guest):
        if not self.accept_delivery(link.peer, job):
            return False
        for item in self.parcels:
            if item.peer == link.peer and item.state in ("receiving", "received"):
                old_pet = item.pet
                item.pet, item.courier = guest, link
                self.update_hand(old_pet)
                self.refresh(item)
        return True

    def sender_left(self, job):
        item = self.jobs.get(job)
        if item and item.state == "dispatch":
            self.remove(item)

    def guest_left(self, guest):
        for item in self.parcels:
            if item.pet is guest:
                item.pet, item.courier = self.desk.home, None
                self.refresh(item)
        self.update_hand(guest)

    def take_from_hand(self, pet):
        item = next((p for p in self.parcels if p.pet is pet and p.paths), None)
        if item:
            item.shelf.start_drag()

    def over_shelf(self, pet, point):
        return any(item.pet is pet and item.shelf.isVisible() and item.shelf.mask().contains(item.shelf.mapFromGlobal(point))
                   for item in self.parcels)

    def take(self, item):
        if item not in self.parcels:
            return
        if item.state in ("sending", "receiving", "retry", "waiting"):
            self.cancel(item)
        guest, link = item.pet, item.courier
        self.remove(item)
        if link and not link.closed and not any(p.pet is guest for p in self.parcels):
            self.desk.return_courier(guest, link)

    def remove(self, item):
        if item not in self.parcels:
            return
        self.parcels.remove(item)
        self.jobs.pop(item.job, None)
        if item.picker:
            item.picker.reject()
        item.shelf.retire()
        self.update_hand(item.pet)
        if not self.parcels:
            self.position_timer.stop()

    def stop_network(self):
        for dialog in tuple(self.offers.values()):
            dialog.reject()
        self.transport.stop()
        for item in tuple(self.parcels):
            if item.picker:
                item.picker.reject()

    def close(self):
        self.stop_network()
        for item in tuple(self.parcels):
            self.remove(item)
