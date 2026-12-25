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

from deskpet.animation.actions.pickup import Pickup
from deskpet.network.file_transfer import FileTransfer, MAX_FILES, MAX_FILE_SIZE, publish_file
from deskpet.network.device_pairing import DevicePairing
from deskpet.network.file_trust import TrustedDevices
from deskpet.desktop.window_edges import HostLayer


def _present(pet):
    """Temporarily hiding a pet for fullscreen does not end its courier visit."""
    return pet.isVisible() or getattr(pet, "fullscreen_hidden", False)


@dataclass(eq=False)
class Parcel:
    pet: object
    paths: tuple
    shelf: "FileShelf"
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
    local_only: bool = False
    saved: dict = field(default_factory=dict)


class FileCourier(QObject):
    saveFinished = Signal(object, object, str)

    def __init__(self, desk):
        """初始化文件暂存、传送门投递和互信管理，并连接后端的 Qt 信号。"""
        super().__init__(desk)
        self.desk, self.net = desk, desk.net
        self.save_pool = QThreadPool(self)
        self.save_pool.setMaxThreadCount(1)
        self.saveFinished.connect(self.saved)
        self.trust = TrustedDevices(desk.settings, lambda: self.net.identity or desk.settings.value("lan/lastFileIdentity", ""))
        self.transport = FileTransfer(self.net, self.trust.get, self)
        self.pairing = DevicePairing(self.transport, self.trust)
        self.pairing.changed.connect(self.check_authorizations)
        self.pairing.invitation.connect(self.show_invitation)
        self.pairing.dismissed.connect(self.dismiss_invitation)
        self.invitation = None
        self.trust_timer = QTimer(self)
        self.trust_timer.setInterval(1000)
        self.trust_timer.timeout.connect(self.expire_trust)
        self.eligible = set()
        self.parcels = []
        self.fallen_packets = {}
        self.last_position = time.monotonic()
        self.jobs = {}
        self.position_timer = QTimer(self)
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
        """返回系统下载目录，缺少系统配置时使用用户目录下的 Downloads。"""
        downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        return Path(downloads or Path.home() / "Downloads")

    @property
    def directory(self):
        """返回接收文件使用的专属下载子目录。"""
        return self.downloads / "明日方舟桌宠"

    def start(self, address):
        """开启接收服务并发布文件端口，失败时显示相应提示。"""
        try:
            self.net.file_port = self.transport.start(address)
            self.desk.settings.setValue("lan/lastFileIdentity", self.net.identity)
            self.trust_timer.start()
        except OSError as exc:
            self.tip(f"文件接收服务无法启动：{exc}")

    @staticmethod
    def tip(message):
        """在鼠标旁显示文件操作提示。"""
        QToolTip.showText(QCursor.pos(), message)

    def new_parcel(self, pet, paths=()):
        """创建一项文件批次和对应浮条，绑定点击、拖出、取消与保存操作。"""
        from deskpet.network.file_widgets import FileShelf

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
        """检查拖入的普通文件、数量和大小，接收后把文件交给指定桌宠。"""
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
        item.local_only = pet.local_guest
        self.refresh(item)
        self.position()
        if not item.local_only and len(self.trusted_devices()) > 1:
            # Finish the operating system's incoming drag before taking focus.
            QTimer.singleShot(0, self, lambda: self.show_picker(item))
        return True

    def update_hand(self, pet):
        """根据暂存文件、拖出操作与掉落物状态更新角色的持物姿态。"""
        attached = [item for item in self.parcels if item.pet is pet and item.landing_screen is None and item.paths]
        packet = self.fallen_packets.get(pet)
        if packet and ((packet.clipboard and attached) or (not packet.clipboard and not attached)):
            self.clear_fallen_packet(pet)
        pet.carry_files(pet not in self.fallen_packets and any(not item.shelf.dragging for item in attached))

    def drop_from_hand(self, pet):
        """将角色手中的文件或内置剪贴板放入独立窗体并开始下落。"""
        if pet in self.fallen_packets:
            return
        clipboard = self.parcel_in_hand(pet) is None
        if clipboard and pet.rig.clipboard_image.isNull():
            return
        from deskpet.network.file_hand import FallenPacket

        packet = self.fallen_packets[pet] = FallenPacket(pet, clipboard=clipboard)
        pet.rig.clipboard_dropped = not pet.rig.clipboard_image.isNull()
        packet.advance(0.)
        if packet.display not in getattr(self.desk, "hidden_screens", ()):
            packet.show()
        pet.rig.carry_mix = 0.
        if not self.position_timer.isActive():
            self.last_position = time.monotonic()
            self.position_timer.start()
        self.update_hand(pet)

    def clear_fallen_packet(self, pet):
        """移除角色的掉落物，恢复其骨骼上的剪贴板显示状态。"""
        packet = self.fallen_packets.pop(pet, None)
        if packet is not None:
            pet.rig.clipboard_dropped = False
            packet.close()
            packet.deleteLater()
        if not self.parcels and not self.fallen_packets:
            self.position_timer.stop()

    def recover_packet(self, pet, dt, area):
        """推进角色接近并拾取地上文件的动作，返回本帧是否被动作接管。"""
        return Pickup.advance(self, pet, dt, area)

    def refresh(self, item):
        """根据批次的收发状态更新浮条内容、进度和角色持物姿态。"""
        state = item.state
        caption, hint, fraction, cancellable = "", "", None, False
        can_resume = False
        if state == "draft":
            devices = {} if item.local_only else self.trusted_devices()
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
        """更新所有文件浮条与掉落物的位置，并派发已传完的投递。"""
        if any(item.state == "dispatch" for item in self.parcels):
            self.dispatch_pending()
        hidden = getattr(self.desk, "hidden_screens", ())
        above = {}
        now = time.monotonic()
        dt = min(.04, now-self.last_position)
        self.last_position = now
        for pet, packet in tuple(self.fallen_packets.items()):
            if packet.display not in QApplication.screens() or not _present(pet):
                self.clear_fallen_packet(pet)
                self.update_hand(pet)
            elif packet.display in hidden:
                packet.hide()
            else:
                if packet.reach_time and pet.mode != "walk":
                    packet.interrupt()
                packet.advance(dt)
                if not packet.isVisible():
                    packet.show()
        for item in self.parcels:
            pet, shelf = item.pet, item.shelf
            if shelf.dragging:
                continue
            packet = self.fallen_packets.get(pet)
            if packet is not None and item.landing_screen is None and item.paths:
                if not packet.on_floor or packet.display in hidden:
                    shelf.hide()
                    continue
                offset = above.get(packet, 0)
                area = packet.display.availableGeometry()
                x = max(area.left(), min(round(packet.floor_anchor.x()-shelf.width()/2), area.right()+1-shelf.width()))
                y = max(area.top(), round(packet.floor_anchor.y()-packet.packet_size.height()/2)-shelf.height()-4-offset)
                shelf.move(x, y)
                above[packet] = offset + shelf.height()+4
                if not shelf.isVisible():
                    shelf.show()
                item.layer.sync(shelf, 0)
                continue
            if item.landing_screen is not None:
                screen = self.delivery_screen(item)
                if screen in hidden:
                    shelf.hide()
                    continue
                area = screen.availableGeometry()
                offset = above.get(screen, 0)
                x = max(area.left(), min(area.center().x()-shelf.width()//2, area.right()+1-shelf.width()))
                y = max(area.top(), area.bottom()-75-shelf.height()-offset)
                shelf.move(x, y)
                above[screen] = offset + shelf.height()+4
                if not shelf.isVisible():
                    shelf.show()
                continue
            if (getattr(pet, "fullscreen_hidden", False) or pet.perch_suspended
                    or (not pet.isVisible() and item.state == "dispatch")
                    or (pet.portal and pet.body_region.isEmpty())):
                shelf.hide()
                continue
            anchor = pet if pet.isVisible() else next((g for g in self.desk.visitor_pets if g.isVisible()), None)
            screen = anchor.display if anchor else QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            if screen in hidden:
                shelf.hide()
                continue
            shift = above.get(anchor, 0)
            if anchor:
                shelf.place(anchor, shift)
            else:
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
        """返回接收进度或传送门所在的屏幕，拔除后选择可用屏幕。"""
        if item.landing_screen not in QApplication.screens():
            item.landing_screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        return item.landing_screen

    def trusted_devices(self):
        """返回当前在线且具备有效互信的文件传输设备。"""
        return {peer: info for peer, info in self.net.file_devices().items() if self.trust.get(peer)}

    def expire_trust(self):
        """检查已显示的设备及进行中的任务是否仍有有效授权。"""
        if any(not self.trust.get(peer) for peer in self.eligible) or any(
                not job.committed and not self.trust.get(job.peer) for job in self.transport.jobs.values()):
            self.check_authorizations()

    def check_authorizations(self):
        """取消失去互信授权的未提交任务，并刷新设备和浮条。"""
        for job in tuple(self.transport.jobs.values()):
            if not job.committed and not self.trust.get(job.peer):
                self.transport.cancel(job.key)
        self.devices_changed()

    def devices_changed(self):
        """同步可发送目标的变化，并刷新打开的选择器和待发送文件。"""
        self.eligible = set(self.trusted_devices())
        for item in tuple(self.parcels):
            if item.picker is not None:
                item.picker.set_devices(self.devices())
            if item.state in ("draft", "retry"):
                self.refresh(item)

    def devices(self):
        """构造附带角色与地址的互信目标列表，供设备选择器显示。"""
        return sorted(((key, p.name, p.role, p.address.toString().removeprefix("::ffff:"))
                       for key, p in self.trusted_devices().items()), key=lambda d: (d[1].casefold(), d[3], d[0]))

    def activate(self, item):
        """按浮条状态处理点击，发起选择、取消传输或提示文件的取走方式。"""
        if item not in self.parcels:
            return
        if item.state == "draft" and not item.saving:
            self.choose(item)
        elif item.state in ("sending", "receiving", "retry", "waiting"):
            self.cancel(item)
        elif item.state == "received":
            self.tip("按住手中的文件或头顶文件图标，拖到要保存的位置")

    def resume(self, item):
        """恢复仍获授权的暂停发送任务，并为投递保留本机角色。"""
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
        """在只有一台互信设备时直接发送，否则显示选择器或说明互信入口。"""
        if item.local_only:
            self.tip("按住手中的文件或头顶文件名，拖到要保存的位置")
            return
        devices = self.devices()
        if not devices:
            self.tip("双方开启局域网穿屏，再到「设置 → 局域网与互信」选择对方电脑并申请互信。")
            return
        if len(devices) == 1 and item.picker is None:
            self.send(item, devices[0][0])
            return
        self.show_picker(item)

    def show_picker(self, item):
        """为有效的待发文件展示设备选择器，复用已打开的对话框。"""
        if item not in self.parcels or item.state != "draft" or item.saving or item.local_only:
            return
        if item.picker is None:
            from deskpet.network.file_widgets import DevicePicker

            devices = self.devices()
            dialog = DevicePicker(devices)
            item.picker = dialog
            dialog.chosen.connect(lambda key: self.send(item, key))
            def closed():
                """在设备选择器关闭后清除该批次保存的弹窗引用。"""
                item.picker = None
                dialog.deleteLater()
            dialog.finished.connect(closed)
        self.show_dialog(item.picker, item.pet)

    @staticmethod
    def show_dialog(dialog, pet, *, activate=True):
        """将对话框摆放在角色附近，后台收到的邀请可保持原应用的焦点。"""
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        if not activate:
            dialog.setAttribute(Qt.WA_ShowWithoutActivating)
        if pet.isVisible():
            dialog.adjustSize()
            area = pet.display.availableGeometry()
            center = pet.mapToGlobal(pet.body_region.boundingRect().center())
            x = max(area.left(), min(center.x()-dialog.width()//2, area.right()-dialog.width()+1))
            y = max(area.top(), min(center.y()-dialog.height(), area.bottom()-dialog.height()+1))
            dialog.move(x, y)
        dialog.show()
        if activate:
            dialog.raise_()
            dialog.activateWindow()

    def send(self, item, key):
        """将文件交给传输后端，记录目标、任务标识和发送初始进度。"""
        if item not in self.parcels or item.state != "draft" or item.local_only:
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
        """判断是否还有正在发送或等待角色投递的批次。"""
        return any(item.state in ("sending", "dispatch") for item in self.parcels)

    def reserve_sender(self, item):
        """中止普通串门，为发送占用角色，有需要时将文件交给本机角色。"""
        # A wall visit can already be waiting for 'ready' when the user clicks Send.
        visit = self.net.pending or self.net.active
        if visit and not visit.offer.get("delivery"):
            self.net.recall()
        if item.pet is not self.desk.home and _present(self.desk.home):
            source, item.pet = item.pet, self.desk.home
            self.update_hand(source)

    def offer(self, job, peer_id, files):
        """为已互信的接收批次建立独立浮条，并自动接受到接收目录。"""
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
        """展示来自在线设备的互信申请，并将用户决定交给配对后端。"""
        from deskpet.network.file_widgets import PairInvitation

        dialog = PairInvitation(self.net.name, self.net.identity, request)
        self.invitation = dialog
        dialog.finished.connect(lambda result: self.pairing.answer(request, bool(result)))
        self.show_dialog(dialog, self.desk.home, activate=QApplication.platformName() != "cocoa")

    def dismiss_invitation(self, request):
        """撤下对应的互信确认弹窗。"""
        if self.invitation:
            dialog, self.invitation = self.invitation, None
            dialog.close()
            dialog.deleteLater()

    def started(self, job, peer, outgoing):
        """收到接收任务启动信号时，将对应浮条切换到接收状态。"""
        item = self.jobs.get(job)
        if item and not outgoing:
            item.state = "receiving"
            self.refresh(item)

    def progress(self, job, done, total):
        """按已传与总字节数更新批次进度和相关浮条。"""
        item = self.jobs.get(job)
        if item and item.state in ("sending", "receiving"):
            item.fraction = done/total if total else 0.
            # Only the ring changes while bytes arrive. Rebuilding the shelf
            # here reconstructs every path in a multi-file batch on the GUI thread.
            item.shelf.progress = min(.99, max(0., item.fraction))
            item.shelf.update()

    def failed(self, job, reason, retryable):
        """按失败能否恢复及本地文件是否存在，将浮条暂停、恢复为草稿或移除。"""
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
        """取消该文件批次当前关联的网络任务。"""
        if item.job:
            self.transport.cancel(item.job)

    def finished(self, job, paths):
        """续期有效互信，并处理已接收的文件或排队派发发送方角色。"""
        item = self.jobs.get(job)
        if not item:
            return
        self.trust.completed(item.peer)
        if paths:
            item.state, item.paths = "received", tuple(paths)
            for link, guest in self.desk.guests.items():
                if link.peer == item.peer and _present(guest) and guest.mode not in ("exit", "portal-exit"):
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
        """处理待投递批次，在目标可达且角色有空闲时开启传送门串门。"""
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
            elif not self.net.pending and not home.portal and home.mode != "pinned":
                if item.pet is not home:
                    source, item.pet = item.pet, home
                    self.update_hand(source)
                    self.refresh(item)
                direction = home.portal_direction()
                self.net.begin_visit(item.peer, dict(role=home.rig.name, size=home.size_percent, direction=direction,
                                                     phase=home.rig.walk_phase(), delivery=item.job))
                return

    def accept_delivery(self, peer, job):
        """判断指定设备的投递是否与本机正在接收或已接收的批次匹配。"""
        item = self.jobs.get(job)
        return bool(item and item.peer == peer and item.state in ("receiving", "received"))

    def visit_failed(self, job):
        """在文件已经传完而角色无法到访时保留远端文件并移除本机待投递浮条。"""
        item = self.jobs.get(job)
        if item and item.state == "dispatch":
            self.tip("文件已送达，对方可从文件架取走")
            self.remove(item)

    def arrival(self, job, link, guest):
        """将该来源已接收的文件交给到访角色，返回投递落地所在的屏幕。"""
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
        """在发送方角色成功出发后移除对应的本机投递浮条。"""
        item = self.jobs.get(job)
        if item and item.state == "dispatch":
            self.remove(item)

    def guest_left(self, guest):
        """清理离开的访客所掉落的物件，并把其文件浮条交回本机角色。"""
        self.clear_fallen_packet(guest)
        for item in self.parcels:
            if item.pet is guest:
                item.pet, item.courier = self.desk.home, None
                if item.state == "received":
                    item.landing_screen = guest.display
                self.refresh(item)
        self.update_hand(guest)

    def parcel_in_hand(self, pet):
        """找到角色此时拿着的一个可取走的文件批次。"""
        if pet in self.fallen_packets:
            return None
        return next((p for p in self.parcels if p.pet is pet and p.landing_screen is None and p.paths and not p.shelf.dragging), None)

    def take_from_hand(self, pet):
        """从角色手中的文件批次启动系统拖放。"""
        item = self.parcel_in_hand(pet)
        if item:
            item.shelf.start_drag()

    def save_to_downloads(self, item):
        """将文件保存到下载目录，已在接收目录的文件可直接取走。"""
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
            """在后台复制到暂存目录并安全发布同名文件的副本，再通知界面结果。"""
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
        """根据保存结果更新对应浮条，报告保存路径或失败原因。"""
        item.saving, item.saved = False, saved
        if error:
            if item in self.parcels:
                self.refresh(item)
            self.tip("保存到下载失败：" + error)
        else:
            self.take(item)
            self.tip(f"文件已保存在 {self.downloads}")

    def over_shelf(self, pet, point):
        """判断桌面坐标是否落在该角色某个可见文件浮条的命中区域。"""
        return any(item.pet is pet and item.shelf.isVisible() and item.shelf.mask().contains(item.shelf.mapFromGlobal(point))
                   for item in self.parcels)

    def take(self, item):
        """结束用户已经取走或丢弃的文件批次，必要时让送件角色返回。"""
        if item not in self.parcels:
            return
        if item.state in ("sending", "receiving", "retry", "waiting"):
            self.cancel(item)
        guest, link = item.pet, item.courier
        self.remove(item)
        if link and not link.closed and not any(p.pet is guest for p in self.parcels):
            self.desk.return_courier(guest, link)

    def remove(self, item):
        """从管理列表移除一项暂存文件及其界面和任务引用。"""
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
        """停止互信申请、过期检查及网络传输，关闭相关设备选择器。"""
        self.pairing.cancel()
        self.trust_timer.stop()
        self.transport.stop()
        for item in tuple(self.parcels):
            if item.picker:
                item.picker.reject()

    def close(self):
        """关闭文件与互信功能，回收暂存浮条和掉落物窗体。"""
        self.stop_network()
        for item in tuple(self.parcels):
            self.remove(item)
        for pet in tuple(self.fallen_packets):
            self.clear_fallen_packet(pet)
