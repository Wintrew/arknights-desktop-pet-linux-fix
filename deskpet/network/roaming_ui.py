import getpass
import sys
import time
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMenu, QMessageBox, QPushButton, QSystemTrayIcon

from deskpet import ROOT
from deskpet.desktop.displays import display_distance, display_neighbor
from deskpet.animation.duet import Duet
from deskpet.network.file_courier import FileCourier
from deskpet.network.lan import Roaming, clean_name


class RecallButton(QPushButton):
    def __init__(self, icon, recall):
        super().__init__("召回我的桌宠")
        self.recall = recall
        self.setWindowTitle("明日方舟桌宠 · 正在串门")
        self.setWindowIcon(icon)
        self.setMinimumSize(180, 54)
        self.clicked.connect(lambda: self.recall())

    def closeEvent(self, event):
        self.recall()
        super().closeEvent(event)


class RoamingDesktop:
    def __init__(self, home, *, identity_directory=None):
        self.home = home
        self.settings = home.settings
        try:
            account = clean_name(getpass.getuser())
        except (KeyError, OSError, ImportError):
            account = ""
        name = clean_name(self.settings.value("lan/name", "")) or account or "桌宠主人"
        if identity_directory is None:
            data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
            identity_directory = Path(data) / "ArknightsDesktopPet"
        self.net = Roaming(name, home, identity_directory=identity_directory)
        self.net.role = home.rig.name
        self.guests = {}
        self.duet = None
        self.duet_traveller = None
        self.net.awayChanged.connect(self.away_changed)
        self.net.courierReturning.connect(self.courier_returning)
        self.net.visitorArrived.connect(self.arrive)
        self.net.visitorLeft.connect(self.depart)
        self.net.visitorRenamed.connect(self.rename_guest)
        home.wallHit.connect(lambda direction: self.net.wall(direction, home.rig.name, home.size_percent,
                                                              **self.walk_pose(home, direction))
                             if not home.rig.carrying and not self.files.sender_busy() else None)
        self.leaving = set()
        home.interactionStarted.connect(self.cancel_departure)
        home.interactionStarted.connect(lambda: self.drop_duet(home))
        home.desktop = self
        self.files = FileCourier(self)
        self.outbound_delivery = ""
        self.courier_wait = QTimer(home)
        self.courier_wait.setSingleShot(True)
        self.courier_wait.setInterval(6000)
        self.courier_wait.timeout.connect(self.net.recall)
        home.walkedOut.connect(self.courier_exited)
        icon = QIcon(str(ROOT / "packaging" / "Amiya.ico"))
        self.tray = QSystemTrayIcon(icon, home)
        self.tray_menu = QMenu()
        self.tray_recall = self.add_recall_action(self.tray_menu)
        self.tray_settings = self.tray_menu.addMenu("设置")
        self.tray_menu.addAction("退出桌宠", QApplication.quit)
        self.tray_menu.aboutToShow.connect(self.tray_actions)
        self.tray_actions()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.setToolTip("明日方舟桌宠")
        self.tray.show()
        self.recall_button = None
        self.tray_watch = None
        if sys.platform.startswith("linux"):
            self.recall_button = RecallButton(icon, self.recall_home)
            self.tray_watch = QTimer(home)
            self.tray_watch.setInterval(1500)
            self.tray_watch.timeout.connect(self.sync_recall_button)
        if self.settings.value("lan/enabled", False, type=bool):
            self.set_enabled(True)

    def add_network_settings(self, menu, *, settings_menu=None):
        toggle = menu.addAction("开启局域网穿屏")
        toggle.setCheckable(True)
        toggle.setChecked(bool(self.net.identity))
        toggle.triggered.connect(self.set_enabled)
        rename = menu.addAction("修改我的名字…")
        rename.triggered.connect(self.edit_name)
        if self.net.identity:
            menu.addAction(f"已发现 {len(self.net.destinations())} 台电脑").setEnabled(False)
        self.files.add_trust_menu(settings_menu if settings_menu is not None else menu)

    def add_recall_action(self, menu):
        recall = menu.addAction("召回我的桌宠")
        recall.triggered.connect(self.recall_home)
        return recall

    def recall_home(self):
        if self.net.active:
            self.net.recall()
            return
        self.net.recall()  # Cancel any pending departure before repositioning.
        self.drop_duet(self.home)
        self.home.enter_screen(0)

    def tray_actions(self):
        self.tray_settings.clear()
        self.add_network_settings(self.tray_settings)
        self.home.add_window_seating_action(self.tray_settings)
        self.home.add_autostart_action(self.tray_settings)

    def set_enabled(self, enabled):
        if enabled:
            try:
                self.net.start()
            except OSError as err:
                QMessageBox.warning(self.home, "无法开启局域网穿屏", str(err))
                return
        else:
            self.drop_duet(self.home)
            self.net.stop()
        self.settings.setValue("lan/enabled", bool(enabled))

    def edit_name(self):
        value, ok = QInputDialog.getText(None, "修改我的名字", "访客头顶显示的名字（最多 32 个字符）",
                                         QLineEdit.Normal, self.net.name)
        if ok and clean_name(value):
            name = clean_name(value)
            self.net.rename(name)
            self.settings.setValue("lan/name", name)

    def cancel_departure(self):
        if self.net.pending and not self.net.active:
            self.net.pending.close()

    @staticmethod
    def walk_pose(pet, direction):
        area = pet.display.availableGeometry()
        edge = area.right()+1 if direction > 0 else area.left()
        return dict(phase=pet.rig.walk_phase(), distance=min(240., max(0., direction*(edge-pet.root.x()))))

    def waiting_at_wall(self, pet):
        if pet is self.home:
            return self.net.pending is not None
        return pet.visit_link.wait_for_handoff or time.monotonic() < getattr(pet, "wall_deadline", 0.)

    def drop_duet(self, pet):
        if self.duet and pet in (self.home, self.duet.guest):
            self.duet = None
        if pet in (self.home, self.duet_traveller):
            self.duet_traveller = None

    @staticmethod
    def available_for_duet(pet):
        return (pet.mode in ("walk", "dance") and not pet.rig.carrying and not pet.file_drag_over
                and not (pet.desktop and pet in pet.desktop.files.fallen_packets)
                and not pet.isHidden() and not pet.menu_open)

    def duet_tick(self, pet, dt, now, area):
        home = self.home
        source = home.music
        if not self.guests or not source or source.stop_event.is_set():
            self.drop_duet(home)
            return False
        state = source.state
        if (now-state.audible >= .85 or self.net.active or self.net.pending
                or not self.available_for_duet(home)):
            self.drop_duet(home)
            return False

        if self.duet:
            guest = self.duet.guest
            if (not self.available_for_duet(guest) or guest.visit_link.wait_for_handoff
                    or display_distance(guest.display, home.display) != 0
                    or home.display != self.duet.screen or home.display.availableGeometry().getRect() != self.duet.area
                    or self.duet.sizes != (home.size_percent, guest.size_percent)):
                self.drop_duet(guest)
        if not self.duet:
            if self.select_duet_partner(pet, dt, area):
                return True
        if not self.duet or pet not in (home, self.duet.guest):
            return False
        self.duet.advance(pet, dt, now, area.bottom()-6, state)
        return True

    def select_duet_partner(self, pet, dt, area):
        home = self.home
        candidates = []
        for link, guest in self.guests.items():
            if link.wait_for_handoff or link.closed:
                continue
            en_route = guest is self.duet_traveller and guest.mode == "cross"
            if not en_route and not self.available_for_duet(guest):
                continue
            hops = display_distance(guest.display, home.display)
            if hops is not None:
                # Prefer an available guest on this screen; retain an existing
                # traveller rather than redirecting several passing visitors.
                rank = (hops != 0, guest is not self.duet_traveller if hops else False, abs(hops),
                        abs(guest.root.x()-home.root.x()))
                candidates.append((rank, hops, guest))
        self.duet_traveller = None
        for _, hops, guest in sorted(candidates, key=lambda candidate: candidate[0]):
            if not hops:
                if guest.mode == "cross":
                    continue
                pair = Duet(home, guest, home.display.availableGeometry())
                if pair.targets:
                    self.duet = pair
                    break
            else:
                self.duet_traveller = guest
                if pet is not guest or guest.mode == "cross":
                    break
                direction = 1 if hops > 0 else -1
                edge = area.right()+1 if direction > 0 else area.left()
                guest.approach_dance(edge, dt, area.bottom()-6)
                if (guest.mode == "walk" and direction*(edge-guest.root.x()) < guest.edge_span()
                        and display_neighbor(guest.display, direction) is not None):
                    guest.facing = direction
                    guest.walk_across_displays(area, 0.)
                return True
        return False

    def sync_recall_button(self):
        needed = bool(self.net.active) and not QSystemTrayIcon.isSystemTrayAvailable()
        if needed and self.recall_button.isHidden():
            self.recall_button.showNormal()
        elif not needed:
            self.recall_button.hide()

    def away_changed(self, away):
        self.courier_wait.stop()
        if self.tray_watch:
            if away:
                self.tray_watch.start()
            else:
                self.tray_watch.stop()
            self.sync_recall_button()
        if away:
            self.drop_duet(self.home)
            self.home.stop_music()
            offer = self.net.active.offer
            self.outbound_delivery = offer.get("delivery", "")
            if self.home.isVisible() and (self.outbound_delivery or self.home.mode != "exit"):
                direction = offer["direction"]
                offer.update(self.walk_pose(self.home, direction))
                if self.outbound_delivery:
                    self.home.start_portal_exit(direction)
                else:
                    self.home.start_exit(direction)
            elif self.outbound_delivery and self.home.isHidden():
                # A suspended window perch has no visible departure animation.
                self.home.timer.stop()
                self.courier_exited()
            self.tray.setToolTip("明日方舟桌宠 · 正在串门，右键可召回")
        else:
            delivery, self.outbound_delivery = self.outbound_delivery, ""
            if delivery:
                self.files.sender_left(delivery)
            if self.net.return_portal:
                # An early pickup can begin the home animation before the
                # visitor disconnects. Finish the visit with a visible sender
                # even if its window was hidden again in between.
                if self.home.isHidden() or self.home.mode in ("exit", "portal-exit"):
                    self.home.start_portal_entry(self.net.return_portal, self.home.rig.walk_phase())
                elif self.home.mode in ("portal-enter", "walk", "hover"):
                    if not self.home.timer.isActive():
                        self.home.last_time = time.monotonic()
                        self.home.timer.start(16)
                    self.home.reveal_on_desktop()
            elif delivery and self.home.return_portal_x is not None and self.home.isHidden():
                self.home.start_portal_entry(-self.home.facing, self.home.rig.walk_phase())
            else:
                self.home.enter_screen(self.net.return_direction, **self.net.return_pose)
            self.tray.setToolTip("明日方舟桌宠")

    def courier_exited(self):
        if self.outbound_delivery:
            self.files.sender_left(self.outbound_delivery)
            if self.net.active and not self.net.return_portal:
                self.courier_wait.start()

    def courier_returning(self, direction, phase):
        self.courier_wait.stop()
        self.courier_exited()
        self.home.start_portal_entry(direction, phase)

    def return_courier(self, guest, link):
        direction = guest.portal_direction()
        phase = guest.rig.walk_phase()
        guest.walkedOut.connect(lambda: link.sock.disconnectFromHost() if not link.closed else None)
        guest.start_portal_exit(direction)
        # Socket errors can synchronously end the visit and dispose the guest.
        link.send("courier-return", delivery=link.offer["delivery"], direction=direction, phase=phase)

    def arrive(self, link, data):
        try:
            guest = type(self.home)(role=data["role"], size=data["size"], owner=data["name"])
        except (RuntimeError, OSError):
            link.close()
            return
        guest.visit_link = link
        guest.desktop = self
        self.guests[link] = guest
        def visit_wall(direction):
            if guest.rig.carrying:
                return
            guest.wall_deadline = time.monotonic()+.35
            self.net.guest_wall(link, direction, **self.walk_pose(guest, direction))
        guest.wallHit.connect(visit_wall)
        guest.sendHome.connect(link.close)
        guest.interactionStarted.connect(lambda: self.drop_duet(guest))
        screen = self.files.arrival(data["delivery"], link, guest) if data.get("delivery") else None
        if screen is not None:
            guest.start_portal_entry(data["direction"], phase=data.get("phase", 0.), screen=screen,
                                     door=screen.availableGeometry().center().x())
        else:
            guest.enter_screen(data["direction"], **self.net.pose(data))

    def nearest_seat(self, pet, area):
        best = None
        nearest = float("inf")
        for other in (self.home, *self.guests.values()):
            bench = other.bench
            if bench is None or other is pet or other.isHidden():
                continue
            side = bench.vacancy()
            if side is None or not area.contains(bench.rect.center().toPoint()):
                continue
            distance = abs(bench.seat_x(side)-pet.root.x())
            if distance < nearest:
                best, nearest = (bench, side), distance
        return best

    def rename_guest(self, link, name):
        if link in self.guests:
            self.guests[link].owner = name
            self.guests[link].redraw()

    def depart(self, link):
        guest = self.guests.pop(link, None)
        if guest:
            self.files.guest_left(guest)
            self.drop_duet(guest)
            portal_exit = link.offer and link.offer.get("delivery") and guest.mode in ("walk", "hover")
            wall_exit = guest.mode == "walk" and guest.wall_attempt == guest.facing
            if self.net.identity and (portal_exit or wall_exit):
                self.leaving.add(guest)
                self.net.departing.add(link)
                def finished():
                    self.leaving.discard(guest)
                    self.net.departing.discard(link)
                    self.dispose_pet(guest)
                guest.walkedOut.connect(finished)
                if portal_exit:
                    guest.start_portal_exit()
                else:
                    guest.start_exit(guest.facing)
            else:
                self.dispose_pet(guest)

    @staticmethod
    def dispose_pet(pet):
        pet.timer.stop()
        pet.setEnabled(False)
        pet.cancel_pointer_interaction()
        pet.clear_crossing()
        pet.leave_bench()
        for menu in pet.findChildren(QMenu):
            menu.close()
        pet.hide()
        # Native input and menu callbacks may still be unwinding on this widget.
        rig = pet.rig
        pet.destroyed.connect(lambda: rig.close())
        pet.deleteLater()

    def close(self):
        if self.tray_watch:
            self.tray_watch.stop()
            self.recall_button.hide()
        self.drop_duet(self.home)
        self.home.stop_music()
        self.files.close()
        self.net.stop()
        for guest in self.leaving:
            self.dispose_pet(guest)
        self.leaving.clear()
        self.net.departing.clear()
        self.tray.hide()
        self.dispose_pet(self.home)
