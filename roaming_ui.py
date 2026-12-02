import getpass
from pathlib import Path

from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMenu, QMessageBox, QSystemTrayIcon

from lan import Roaming, clean_name


class RoamingDesktop:
    def __init__(self, home):
        self.home = home
        self.settings = home.settings
        try:
            account = clean_name(getpass.getuser())
        except (KeyError, OSError, ImportError):
            account = ""
        name = clean_name(self.settings.value("lan/name", "")) or account or "桌宠主人"
        self.net = Roaming(name, home)
        self.guests = {}
        self.net.awayChanged.connect(self.away_changed)
        self.net.visitorArrived.connect(self.arrive)
        self.net.visitorLeft.connect(self.depart)
        self.net.visitorRenamed.connect(self.rename_guest)
        home.wallHit.connect(lambda direction: self.net.wall(direction, home.rig.name, home.size_percent))
        home.interactionStarted.connect(self.cancel_departure)
        home.desktop = self
        icon = QIcon(str(Path(__file__).resolve().parent / "packaging" / "Amiya.ico"))
        self.tray = QSystemTrayIcon(icon, home)
        self.tray_menu = QMenu()
        self.tray_menu.aboutToShow.connect(self.tray_actions)
        self.tray_actions()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.setToolTip("明日方舟桌宠")
        self.tray.show()
        if self.settings.value("lan/enabled", False, type=bool):
            self.set_enabled(True)

    def actions(self, menu):
        toggle = menu.addAction("开启局域网穿屏")
        toggle.setCheckable(True)
        toggle.setChecked(bool(self.net.identity))
        toggle.triggered.connect(self.set_enabled)
        rename = menu.addAction("修改我的名字…")
        rename.triggered.connect(self.edit_name)
        recall = menu.addAction("召回我的桌宠")
        recall.setEnabled(bool(self.net.active or self.net.pending))
        recall.triggered.connect(lambda: self.net.recall())
        if self.net.identity:
            menu.addAction(f"已发现 {len(self.net.destinations())} 台电脑").setEnabled(False)

    def tray_actions(self):
        self.tray_menu.clear()
        self.actions(self.tray_menu)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("退出桌宠", QApplication.quit)

    def set_enabled(self, enabled):
        if enabled:
            try:
                self.net.start()
            except OSError as err:
                QMessageBox.warning(self.home, "无法开启局域网穿屏", str(err))
                return
        else:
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

    def away_changed(self, away):
        if away:
            self.home.leave_bench()
            self.home.timer.stop()
            if self.home.mode == "held":
                self.home.releaseMouse()
            self.home.hide()
            self.tray.setToolTip("明日方舟桌宠 · 正在串门，右键可召回")
        else:
            self.home.enter_screen(self.net.return_direction)
            self.tray.setToolTip("明日方舟桌宠")

    def arrive(self, link, data):
        try:
            guest = type(self.home)(role=data["role"], size=data["size"], owner=data["name"])
        except (RuntimeError, OSError):
            link.close()
            return
        guest.desktop = self
        self.guests[link] = guest
        guest.wallHit.connect(lambda direction: self.net.guest_wall(link, direction))
        guest.sendHome.connect(link.close)
        guest.enter_screen(data["direction"])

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
            guest.leave_bench()
            guest.timer.stop()
            if guest.mode == "held":
                guest.releaseMouse()
            for menu in guest.findChildren(QMenu):
                menu.close()
            guest.hide()
            guest.rig.close()
            guest.deleteLater()

    def close(self):
        self.net.stop()
        self.tray.hide()
        self.home.timer.stop()
        self.home.rig.close()
