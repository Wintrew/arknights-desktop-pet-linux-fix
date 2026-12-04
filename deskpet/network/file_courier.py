"""Coordinate the pet's file shelf, local peer selection and courier visits."""
from dataclasses import dataclass, field
from pathlib import Path
import shutil
import stat
import time
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject, QStandardPaths, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QToolTip

from deskpet.desktop.displays import display_distance
from deskpet.network.file_hand import FallenPacket
from deskpet.network.file_transfer import FileTransfer, MAX_FILES, MAX_FILE_SIZE, publish_file
from deskpet.network.device_pairing import DevicePairing
from deskpet.network.file_trust import TrustedDevices
from deskpet.desktop.window_edges import HostLayer
from deskpet.network.file_widgets import DevicePicker, FileShelf, PairInvitation, TrustList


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
    landing_screen: object = None
    layer: HostLayer = field(default_factory=HostLayer)
    next_layer_check: float = 0.
    saving: bool = False
    saved: dict = field(default_factory=dict)


class FileCourier(QObject):
    saveFinished = Signal(object, object, str)

    def __init__(self, desk):
        super().__init__(desk.home)
        self.desk, self.net = desk, desk.net
        self.save_pool = QThreadPool(self)
        self.save_pool.setMaxThreadCount(1)
        self.saveFinished.connect(self.saved)
        self.trust = TrustedDevices(desk.settings, lambda: self.net.identity or desk.settings.value("lan/lastFileIdentity", ""))
        self.transport = FileTransfer(self.net, self.trust.get, desk.home)
        self.pairing = DevicePairing(self.transport, self.trust)
        self.pairing.changed.connect(self.check_authorizations)
        self.pairing.invitation.connect(self.show_invitation)
        self.pairing.dismissed.connect(self.dismiss_invitation)
        self.invitation = None
        self.trust_timer = QTimer(self)
        self.trust_timer.setInterval(1000)
        self.trust_timer.timeout.connect(self.expire_trust)
        self.eligible = set()
        self.trust_dialog = None
        self.parcels = []
        self.fallen_packets = {}
        self.last_position = time.monotonic()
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
    def downloads(self):
        downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        return Path(downloads or Path.home() / "Downloads")

    @property
    def directory(self):
        return self.downloads / "明日方舟桌宠"

    def start(self, address):
        try:
            self.net.file_port = self.transport.start(address)
            self.desk.settings.setValue("lan/lastFileIdentity", self.net.identity)
            self.trust_timer.start()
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
        item.shelf.dragActiveChanged.connect(lambda: self.update_hand(item.pet))
        item.shelf.saveRequested.connect(lambda: self.save_to_downloads(item))
        item.shelf.resumeRequested.connect(lambda: self.resume(item))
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
        if len(self.trusted_devices()) > 1:
            # Finish the operating system's incoming drag before taking focus.
            QTimer.singleShot(0, self.desk.home, lambda: self.show_picker(item))
        return True

    def update_hand(self, pet):
        attached = [item for item in self.parcels if item.pet is pet and item.landing_screen is None and item.paths]
        packet = self.fallen_packets.get(pet)
        if packet and ((packet.clipboard and attached) or (not packet.clipboard and not attached)):
            self.clear_fallen_packet(pet)
        pet.carry_files(pet not in self.fallen_packets and any(not item.shelf.dragging for item in attached))

    def drop_from_hand(self, pet):
        if pet in self.fallen_packets:
            return
        clipboard = self.parcel_in_hand(pet) is None
        if clipboard and pet.rig.clipboard_image.isNull():
            return
        packet = self.fallen_packets[pet] = FallenPacket(pet, clipboard=clipboard)
        pet.rig.clipboard_dropped = not pet.rig.clipboard_image.isNull()
        packet.advance(0.)
        packet.show()
        pet.rig.carry_mix = 0.
        if not self.position_timer.isActive():
            self.last_position = time.monotonic()
            self.position_timer.start()
        self.update_hand(pet)

    def clear_fallen_packet(self, pet):
        packet = self.fallen_packets.pop(pet, None)
        if packet is not None:
            pet.rig.clipboard_dropped = False
            packet.close()
            packet.deleteLater()
        if not self.parcels and not self.fallen_packets:
            self.position_timer.stop()

    def recover_packet(self, pet, dt, area):
        packet = self.fallen_packets.get(pet)
        if packet is None:
            return False
        if pet.menu_open or pet.file_drag_over:
            return False
        if any(item.pet is pet and item.shelf.dragging for item in self.parcels):
            return True
        if packet.display != pet.display:
            hops = display_distance(pet.display, packet.display)
            if hops is None or hops == 0:
                self.clear_fallen_packet(pet)
                self.update_hand(pet)
                return False
            pet.facing = 1 if hops > 0 else -1
            pet.walk_across_displays(area, pet.rig.walk_speed*dt)
        else:
            distance = packet.anchor.x() - pet.root.x()
            if abs(distance) > 16.:
                packet.reach_time = 0.
                pet.facing = 1 if distance > 0 else -1
                pet.root.setX(pet.root.x() + pet.facing*min(abs(distance)-16., pet.rig.walk_speed*dt))
            elif packet.on_floor:
                packet.reach_time += dt
                if packet.reach_time >= .44:
                    self.clear_fallen_packet(pet)
                    self.update_hand(pet)
        bending = packet.reach_time > 0. and pet in self.fallen_packets
        dip = min(1., packet.reach_time/.16, max(0., (.44-packet.reach_time)/.15)) if bending else 0.
        pet.rig.walk(not bending)
        face = pet.face_override if pet.face_override is not None else 0
        pet.rig.step(dt, pet.side, 0., 0., face=face,
                     flip=(38.*dip, 25.*dip, -27.*dip, 27., 18., .85*dip) if bending else None)
        pet.root.setY(area.bottom()-6+pet.ground_offset())
        if bending:
            blend = max(0., (packet.reach_time-.20)/.24)
            packet.lift_to(pet, pet.rig.carry_side, blend*blend*(3.-2.*blend))
        pet.redraw()
        return True

    def refresh(self, item):
        state = item.state
        caption, hint, fraction, cancellable = "", "", None, False
        can_resume = False
        if state == "draft":
            devices = self.trusted_devices()
            if devices and not item.saving:
                hint = "点击发送"
            if len(devices) == 1:
                caption = "发送给 " + next(iter(devices.values())).name
            elif devices:
                caption = "选择接收设备"
            else:
                caption = "文件暂存 · 拖出取走"
        elif state in ("sending", "receiving"):
            caption = ("发送给 " if state == "sending" else "接收自 ") + item.name
            fraction, cancellable = min(.99, item.fraction), True
            hint = "点击取消发送" if state == "sending" else "点击取消接收"
        elif state == "retry":
            caption = "已暂停发送给 " + item.name
            hint, cancellable = "点击取消发送", True
            can_resume = not item.saving and item.peer in self.trusted_devices()
        elif state == "waiting":
            caption, hint, cancellable = "等待对方续传", "点击取消接收", True
        elif state == "dispatch":
            caption, fraction = "已送达 " + item.name, 1.
        elif state == "received":
            caption = "来自 " + item.name + " · 拖出取走"
        item.shelf.set_content(item.paths, caption, progress=fraction, cancellable=cancellable,
                               offered_names=item.offered_names, action_hint=hint, saving=item.saving, can_resume=can_resume)
        self.update_hand(item.pet)

    def position(self):
        if any(item.state == "dispatch" for item in self.parcels):
            self.dispatch_pending()
        above = {}
        now = time.monotonic()
        dt = min(.04, now-self.last_position)
        self.last_position = now
        for pet, packet in tuple(self.fallen_packets.items()):
            if packet.display not in QApplication.screens() or pet.isHidden():
                self.clear_fallen_packet(pet)
                self.update_hand(pet)
            else:
                if packet.reach_time and pet.mode != "walk":
                    packet.reach_time = 0.
                    packet.angle = packet.resting_angle
                    packet.place(packet.anchor)
                packet.advance(dt)
        for item in self.parcels:
            pet, shelf = item.pet, item.shelf
            if shelf.dragging:
                continue
            packet = self.fallen_packets.get(pet)
            if packet is not None and item.landing_screen is None and item.paths:
                if not packet.on_floor:
                    shelf.hide()
                    continue
                offset = above.get(packet, 0)
                area = packet.display.availableGeometry()
                x = max(area.left(), min(round(packet.anchor.x()-shelf.width()/2), area.right()+1-shelf.width()))
                y = max(area.top(), round(packet.anchor.y()-packet.packet_size.height()/2)-shelf.height()-4-offset)
                shelf.move(x, y)
                above[packet] = offset + shelf.height()+4
                if not shelf.isVisible():
                    shelf.show()
                item.layer.sync(shelf, 0)
                continue
            if item.landing_screen is not None:
                screen = self.delivery_screen(item)
                area = screen.availableGeometry()
                offset = above.get(screen, 0)
                x = max(area.left(), min(area.center().x()-shelf.width()//2, area.right()+1-shelf.width()))
                y = max(area.top(), area.bottom()-75-shelf.height()-offset)
                shelf.move(x, y)
                above[screen] = offset + shelf.height()+4
                if not shelf.isVisible():
                    shelf.show()
                continue
            if (pet.perch_suspended or (not pet.isVisible() and item.state == "dispatch")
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
            host = anchor.window_seat.window_id if anchor and anchor.window_seat else 0
            if host != item.layer.host or (host and now >= item.next_layer_check):
                item.layer.sync(shelf, host)
                item.next_layer_check = now + .12

    @staticmethod
    def delivery_screen(item):
        if item.landing_screen not in QApplication.screens():
            item.landing_screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        return item.landing_screen

    def trusted_devices(self):
        return {peer: info for peer, info in self.net.file_devices().items() if self.trust.get(peer)}

    def expire_trust(self):
        if any(not self.trust.get(peer) for peer in self.eligible) or any(
                not job.committed and not self.trust.get(job.peer) for job in self.transport.jobs.values()):
            self.check_authorizations()

    def check_authorizations(self):
        for job in tuple(self.transport.jobs.values()):
            if not job.committed and not self.trust.get(job.peer):
                self.transport.cancel(job.key)
        self.devices_changed()

    def devices_changed(self):
        self.eligible = set(self.trusted_devices())
        for item in tuple(self.parcels):
            if item.picker is not None:
                item.picker.set_devices(self.devices())
            if item.state in ("draft", "retry"):
                self.refresh(item)

    def devices(self):
        return sorted(((key, p.name, p.role, p.address.toString().removeprefix("::ffff:"))
                       for key, p in self.trusted_devices().items()), key=lambda d: (d[1].casefold(), d[3], d[0]))

    def activate(self, item):
        if item not in self.parcels:
            return
        if item.state == "draft" and not item.saving:
            self.choose(item)
        elif item.state in ("sending", "receiving", "retry", "waiting"):
            self.cancel(item)
        elif item.state == "received":
            self.tip("按住手中的文件或头顶文件图标，拖到要保存的位置")

    def resume(self, item):
        if item not in self.parcels or item.state != "retry" or item.saving:
            return
        if item.peer not in self.trusted_devices():
            self.refresh(item)
            return
        item.state = "sending"
        self.reserve_sender(item)
        self.refresh(item)
        self.transport.retry(item.job)

    def choose(self, item):
        devices = self.devices()
        if not devices:
            self.tip("双方开启局域网穿屏，再到「设置 → 文件传输信任」选择对方电脑并申请互信。")
            return
        if len(devices) == 1 and item.picker is None:
            self.send(item, devices[0][0])
            return
        self.show_picker(item)

    def show_picker(self, item):
        if item not in self.parcels or item.state != "draft" or item.saving:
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
        if not peer:
            self.tip("设备已离线")
            return
        try:
            job = self.transport.send(key, item.paths)
        except ValueError as exc:
            self.tip(str(exc))
            return
        item.state, item.peer, item.name, item.job = "sending", key, peer.name, job
        item.fraction = 0.
        self.reserve_sender(item)
        self.jobs[job] = item
        self.refresh(item)

    def sender_busy(self):
        return any(item.state in ("sending", "dispatch") for item in self.parcels)

    def reserve_sender(self, item):
        # A wall visit can already be waiting for 'ready' when the user clicks Send.
        visit = self.net.pending or self.net.active
        if visit and not visit.offer.get("delivery"):
            self.net.recall()
        if item.pet is not self.desk.home and self.desk.home.isVisible():
            source, item.pet = item.pet, self.desk.home
            self.update_hand(source)

    def offer(self, job, peer_id, files):
        peer = self.trusted_devices().get(peer_id)
        if not peer:
            self.transport.reject(job)
            return
        item = self.new_parcel(self.desk.home)
        item.landing_screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        item.state, item.job, item.peer, item.name = "receiving", job, peer_id, peer.name
        item.offered_names = tuple(filename for filename, _ in files)
        self.jobs[job] = item
        self.refresh(item)
        self.transport.accept(job, self.directory)

    def show_invitation(self, request):
        dialog = PairInvitation(self.net.name, self.net.identity, request)
        self.invitation = dialog
        dialog.finished.connect(lambda result: self.pairing.answer(request, bool(result)))
        self.show_dialog(dialog, self.desk.home)

    def dismiss_invitation(self, request):
        if self.invitation:
            dialog, self.invitation = self.invitation, None
            dialog.close()
            dialog.deleteLater()

    def add_trust_menu(self, menu):
        menu.addAction("文件传输信任…", self.show_trust_list)

    def show_trust_list(self):
        if self.trust_dialog is None:
            dialog = TrustList(self.trust, self.net, self.pairing)
            dialog.changed.connect(self.check_authorizations)
            self.trust_dialog = dialog
            def closed():
                self.trust_dialog = None
                dialog.deleteLater()
            dialog.finished.connect(closed)
        self.show_dialog(self.trust_dialog, self.desk.home)

    def started(self, job, peer, outgoing):
        item = self.jobs.get(job)
        if item and not outgoing:
            item.state = "receiving"
            self.refresh(item)

    def progress(self, job, done, total):
        item = self.jobs.get(job)
        if item and item.state in ("sending", "receiving"):
            item.fraction = done/total if total else 0.
            # Only the ring changes while bytes arrive. Rebuilding the shelf
            # here reconstructs every path in a multi-file batch on the GUI thread.
            item.shelf.progress = min(.99, max(0., item.fraction))
            item.shelf.update()

    def failed(self, job, reason, retryable):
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
        self.trust.completed(item.peer)
        if paths:
            item.state, item.paths = "received", tuple(paths)
            for link, guest in self.desk.guests.items():
                if link.peer == item.peer and guest.isVisible() and guest.mode not in ("exit", "portal-exit"):
                    old_pet, item.pet = item.pet, guest
                    item.landing_screen = None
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
            if (item.state != "dispatch" or item.job == self.desk.outbound_delivery or item.shelf.dragging
                    or item.saving or item.pet in self.fallen_packets):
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
            return None
        screen = self.delivery_screen(self.jobs[job])
        for item in self.parcels:
            if item.peer == link.peer and item.state == "received":
                old_pet = item.pet
                item.pet, item.courier, item.landing_screen = guest, link, None
                self.update_hand(old_pet)
                self.refresh(item)
        return screen

    def sender_left(self, job):
        item = self.jobs.get(job)
        if item and item.state == "dispatch":
            self.remove(item)

    def guest_left(self, guest):
        self.clear_fallen_packet(guest)
        for item in self.parcels:
            if item.pet is guest:
                item.pet, item.courier = self.desk.home, None
                if item.state == "received":
                    item.landing_screen = guest.display
                self.refresh(item)
        self.update_hand(guest)

    def parcel_in_hand(self, pet):
        if pet in self.fallen_packets:
            return None
        return next((p for p in self.parcels if p.pet is pet and p.landing_screen is None and p.paths and not p.shelf.dragging), None)

    def take_from_hand(self, pet):
        item = self.parcel_in_hand(pet)
        if item:
            item.shelf.start_drag()

    def save_to_downloads(self, item):
        if item not in self.parcels or not item.paths or item.saving:
            return
        # Completed incoming files are already in Downloads/明日方舟桌宠.
        if item.state == "received":
            if all(path.is_file() for path in item.paths):
                self.take(item)
                self.tip(f"文件已保存在 {item.paths[0].parent}")
            else:
                self.tip("找不到已接收的文件，请检查下载目录")
            return
        item.saving = True
        if item.picker:
            item.picker.reject()
        directory, paths, saved = self.downloads, item.paths, item.saved.copy()
        self.refresh(item)

        def copy():
            error = ""
            try:
                directory.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(prefix=".deskpet-save-", dir=directory) as temp:
                    for path in paths:
                        if path in saved and saved[path].is_file():
                            continue
                        if path.is_file() and path.parent.samefile(directory):
                            saved[path] = path
                            continue
                        staged = Path(temp) / "file"
                        shutil.copy2(path, staged)
                        filename = Path(path.name)
                        target = directory / filename
                        suffix = 1
                        while True:
                            try:
                                publish_file(staged, target)
                                break
                            except FileExistsError:
                                target = directory / f"{filename.stem} ({suffix}){filename.suffix}"
                                suffix += 1
                        saved[path] = target
                        staged.unlink(missing_ok=True)
            except OSError as exc:
                error = str(exc)
            self.saveFinished.emit(item, saved, error)

        self.save_pool.start(copy)

    @Slot(object, object, str)
    def saved(self, item, saved, error):
        item.saving, item.saved = False, saved
        if error:
            if item in self.parcels:
                self.refresh(item)
            self.tip("保存到下载失败：" + error)
        else:
            self.take(item)
            self.tip(f"文件已保存在 {self.downloads}")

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
        if not self.parcels and not self.fallen_packets:
            self.position_timer.stop()

    def stop_network(self):
        self.pairing.cancel()
        self.trust_timer.stop()
        self.transport.stop()
        for item in tuple(self.parcels):
            if item.picker:
                item.picker.reject()

    def close(self):
        if self.trust_dialog:
            self.trust_dialog.close()
        self.stop_network()
        for item in tuple(self.parcels):
            self.remove(item)
        for pet in tuple(self.fallen_packets):
            self.clear_fallen_packet(pet)
