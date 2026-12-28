import getpass
import math
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QToolTip

from deskpet import APP_ICON
from deskpet.animation.actions import ACTION_HANDLERS
from deskpet.animation.actions.broom_ride import ANGELINA, BroomRide
from deskpet.animation.duet import Duet
from deskpet.animation.wheelchair import pair_allowed, uses_seat
from deskpet.animation.policy import ActionReceipt, GESTURES, MAX_POLICY_BYTES, PAIR_ACTIONS, PolicyRunner, validate_policy
from deskpet.animation.policy_source import load_policy_source
from deskpet.animation.outfits import saved_outfit
from deskpet.animation.role_assets import installed_roles, role_available
from deskpet.animation.roster import ROSTER
from deskpet.desktop.depth_order import raise_on_fullscreen
from deskpet.desktop.displays import display_distance, display_neighbor
from deskpet.desktop.easter_eggs import EasterEggs
from deskpet.desktop.fullscreen import fullscreen_screens
from deskpet.desktop.residents import MAX_RESIDENTS, RESIDENTS_KEY, place_resident, saved_companions, validate_roster
from deskpet.desktop.screen_edges import DOWN, WALK_DIRECTION, along, edge_distance
from deskpet.desktop.social import SocialDirector
from deskpet.desktop.updates import ReleaseChecker
from deskpet.desktop.visit_blocks import LocalVisitBlocks
from deskpet.network.file_courier import FileCourier
from deskpet.network.lan import Roaming, clean_name


class RecallButton(QPushButton):
    def __init__(self, icon, recall):
        """建立托盘不可用时显示的独立召回按钮。"""
        super().__init__("召回我的桌宠")
        self.recall = recall
        self.setWindowTitle("明日方舟桌宠 · 正在串门")
        self.setWindowIcon(icon)
        self.setMinimumSize(180, 54)
        self.clicked.connect(lambda: self.recall())

    def closeEvent(self, event):
        """隐藏召回窗口，保留后续出访时复用的界面。"""
        self.recall()
        super().closeEvent(event)


class RoamingDesktop(QObject):
    """协调本机与访客角色的动作、穿屏和文件投递，向策略提供桌面状态。"""

    PET_LIMITS = range(3, 11)
    DEFAULT_PET_LIMIT = 5

    def __init__(self, home, *, identity_directory=None):
        """将管理器挂到本机角色 home 并初始化访客和交互功能。

        identity_directory 可指定文件传输身份存放目录，默认用系统应用数据目录。
        """
        super().__init__()
        self.home = home
        self.stool_race = False
        self.cup = None
        self.settings = home.settings
        self.show_in_fullscreen = self.settings.value("showInFullscreen", True, type=bool)
        self.fullscreen_displays = ()
        self.hidden_screens = ()
        self.fullscreen_timer = QTimer(self)
        self.fullscreen_timer.setInterval(350)
        self.fullscreen_timer.timeout.connect(self.refresh_fullscreen)
        try:
            account = clean_name(getpass.getuser())
        except (KeyError, OSError, ImportError):
            account = ""
        name = clean_name(self.settings.value("lan/name", "")) or account or "桌宠主人"
        if identity_directory is None:
            data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
            identity_directory = Path(data) / "ArknightsDesktopPet"
        self.net = Roaming(name, self, identity_directory=identity_directory)
        self.net.role = home.rig.name
        self.net.outfit = home.rig.outfit
        self.guests = {}
        self.residents = []
        self.local_guests = {}
        self.visit_blocks = LocalVisitBlocks(self.settings)
        self.visit_blocks.changed.connect(self.local_visit_block_changed)
        saved = self.settings.value("desktopPetLimit", self.DEFAULT_PET_LIMIT)
        self.desktop_pet_limit = next((limit for limit in self.PET_LIMITS if str(limit) == str(saved)),
                                      self.DEFAULT_PET_LIMIT)
        self.local_visit_timer = QTimer(self)
        self.local_visit_timer.setInterval(1000)
        self.local_visit_timer.timeout.connect(self.local_visit_tick)
        self.next_local_visit = 0.
        self.duet = None
        self.duet_traveller = None
        self.pair_contact = None
        self.tray_land = None
        self.gesture_action = None
        self.policy_runner = None
        self.policy_status = "idle"
        self.policy_timer = QTimer(self)
        self.policy_timer.setInterval(16)
        self.policy_timer.timeout.connect(self.advance_policy)
        self.net.awayChanged.connect(self.away_changed)
        self.net.courierReturning.connect(self.courier_returning)
        self.net.visitorArrived.connect(self.arrive)
        self.net.visitorLeft.connect(self.depart)
        self.net.visitorRenamed.connect(self.rename_guest)
        self.leaving = set()
        self.bind_local_pet(home)
        self.files = FileCourier(self)
        if self.settings.value("localVisitsEnabled", False, type=bool):
            self.local_visit_timer.start()
        self.outbound_delivery = ""
        self.social = SocialDirector(self)
        self.eggs = EasterEggs(self)
        self.courier_wait = QTimer(self)
        self.courier_wait.setSingleShot(True)
        self.courier_wait.setInterval(6000)
        self.courier_wait.timeout.connect(self.net.recall)
        icon = QIcon(str(APP_ICON))
        QApplication.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray_menu = QMenu()
        self.tray_recall = self.add_recall_action(self.tray_menu)
        self.tray_passthrough = self.tray_menu.addAction("鼠标穿透")
        self.tray_passthrough.setCheckable(True)
        self.tray_passthrough.setChecked(home.mouse_passthrough)
        self.tray_passthrough.triggered.connect(lambda checked: self.home.set_mouse_passthrough(checked))
        self.cup_action = self.tray_menu.addAction("圆凳竞赛", self.toggle_cup)
        self.studio = None
        if sys.platform == "win32":
            self.tray_menu.addAction("动捕直播间…", self.show_studio)
        self.tray_menu.addAction("设置", lambda: self.home.show_settings())
        self.tray_menu.addAction("退出桌宠", QApplication.quit)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.setToolTip("明日方舟桌宠")
        self.tray.show()
        self.tray_update = None
        self.release_notice = None
        self.updates = ReleaseChecker(self.settings, self)
        self.updates.changed.connect(self.sync_update_action)
        self.updates.new_release.connect(self.notify_update)
        self.tray.messageClicked.connect(self.updates.open_release)
        self.recall_button = None
        self.tray_watch = None
        if sys.platform.startswith("linux"):
            self.recall_button = RecallButton(icon, self.recall_or_settings)
            self.tray_watch = QTimer(self)
            self.tray_watch.setInterval(1500)
            self.tray_watch.timeout.connect(self.sync_recall_button)
        if self.settings.value("lan/enabled", False, type=bool):
            self.set_enabled(True)
        self.sync_recall_button()
        self.refresh_fullscreen()
        for name in saved_companions(self.settings, home.rig.name):
            try:
                self.set_resident_roles((*self.resident_roles, name), remember=False)
            except (ValueError, RuntimeError) as error:
                print(f"无法恢复常驻干员 {name}：{error}", file=sys.stderr)

    def toggle_cup(self):
        """Use a race-only track and riders. Never change stored gravity or the roster."""
        from deskpet.desktop.stool_cup import StoolCup

        if self.cup is not None:
            self.cup.close()
            return
        self.cup = StoolCup(self)
        try:
            self.cup.start()
        except (RuntimeError, OSError, ValueError) as error:
            self.cup.close()
            QToolTip.showText(QCursor.pos(), str(error))
            return
        self.cup_action.setText("退出圆凳竞赛")

    def show_studio(self):
        """Open a session independent of visitors, delivery and the saved home outfit."""
        if self.studio is None:
            from deskpet.mocap.studio import Studio
            self.studio = Studio(self.home)
        self.studio.showNormal()
        self.studio.raise_()
        self.studio.activateWindow()

    def set_show_in_fullscreen(self, enabled):
        self.show_in_fullscreen = enabled
        self.settings.setValue("showInFullscreen", enabled)
        self.refresh_fullscreen()

    def refresh_fullscreen(self):
        """只隐藏全屏所在显示器的桌宠，保留托盘、设置与原本的离场状态。"""
        windows = QApplication.platformName() == "windows"
        previous = self.hidden_screens
        if self.show_in_fullscreen and not windows:
            self.fullscreen_timer.stop()
            covered = ()
        else:
            if not self.fullscreen_timer.isActive():
                self.fullscreen_timer.start()
            covered = fullscreen_screens()
        self.hidden_screens = () if self.show_in_fullscreen else covered
        if previous or self.hidden_screens:
            for pet in (self.home, *self.visitor_pets, *self.leaving):
                if self.cup and pet in self.cup.suspended:
                    continue
                pet.sync_fullscreen()
        if previous != self.hidden_screens:
            self.files.position()
        if self.show_in_fullscreen and windows:
            # Restore the entire stack once, without activating a pet or fighting the game every frame.
            entered = tuple(s for s in covered if s not in self.fullscreen_displays or s in previous)
            if entered:
                raise_on_fullscreen(self.home, entered)
        self.fullscreen_displays = covered

    def sync_update_action(self):
        tag = self.updates.release_tag
        if tag:
            if self.tray_update is None:
                self.tray_update = QAction(self.tray_menu)
                self.tray_update.triggered.connect(self.updates.open_release)
                self.tray_menu.insertAction(self.tray_passthrough, self.tray_update)
            self.tray_update.setText(f"查看更新 {tag}")
        elif self.tray_update is not None:
            self.tray_menu.removeAction(self.tray_update)
            self.tray_update.deleteLater()
            self.tray_update = None

    def notify_update(self, tag):
        if self.tray.isSystemTrayAvailable() and self.tray.supportsMessages():
            self.tray.showMessage("明日方舟桌宠有新版本", f"正式版 {tag} 已发布，点击查看。")
            return
        if self.release_notice is not None:
            self.release_notice.close()
        notice = QMessageBox(QMessageBox.Information, "明日方舟桌宠有新版本", f"GitHub 已发布正式版 {tag}。")
        notice.setModal(False)
        notice.setAttribute(Qt.WA_DeleteOnClose)
        notice.setAttribute(Qt.WA_ShowWithoutActivating)
        notice.addButton("查看发布", QMessageBox.AcceptRole).clicked.connect(self.updates.open_release)
        later = notice.addButton("稍后", QMessageBox.RejectRole)
        notice.setDefaultButton(later)
        notice.finished.connect(lambda: setattr(self, "release_notice", None))
        self.release_notice = notice
        notice.show()

    def add_recall_action(self, menu):
        """添加召回本机桌宠的操作并返回菜单项。"""
        recall = menu.addAction("召回我的桌宠")
        recall.triggered.connect(self.recall_home)
        return recall

    def recall_home(self):
        """中断正在进行的社交动作或串门，将本机桌宠带回桌面。"""
        if self.cup:
            self.cup.close()
        self.interrupt_actions(self.home)
        if self.net.active:
            self.net.recall()
            return
        self.net.recall()  # Cancel any pending departure before repositioning.
        self.drop_duet(self.home)
        self.home.enter_screen(0)

    @property
    def visitor_pets(self):
        """统一遍历主控以外的常驻干员和访客，供绘制、设置与双人动作使用。"""
        return (*self.residents, *self.guests.values(), *self.local_guests)

    @property
    def resident_roles(self):
        return (self.home.rig.name, *(pet.rig.name for pet in self.residents))

    def bind_local_pet(self, pet):
        """The primary can change without rebuilding its window or its rig."""
        pet.desktop = self

        def wall(direction):
            if pet is self.home and not pet.rig.carrying and not self.files.sender_busy():
                self.net.wall(direction, pet.rig.name, pet.size_percent, **self.walk_pose(pet, direction))

        def interact():
            if pet is self.home:
                self.cancel_departure()
            self.drop_duet(pet)
            self.interrupt_actions(pet)

        pet.wallHit.connect(wall)
        pet.walkedOut.connect(lambda: self.courier_exited() if pet is self.home else None)
        pet.interactionStarted.connect(interact)
        pet.sendHome.connect(lambda: self.end_local_visit(pet))

    def new_local_pet(self, role, outfit=None):
        pet = type(self.home)(role=role, size=self.home.size_percent, owner=role,
                              outfit=saved_outfit(self.settings, role) if outfit is None else outfit)
        pet.local_guest = True
        pet.settings = self.settings
        self.bind_local_pet(pet)
        pet.gravity_direction = self.home.gravity_direction
        pet.orbit_enabled = self.home.orbit_enabled
        pet.timer.set_frame_rate(self.frame_rate)
        return pet

    def remember_outfit(self, pet):
        self.settings.setValue(f"outfits/{ROSTER[pet.rig.name].asset}", pet.rig.outfit)

    def can_change_primary(self):
        home = self.home
        return (not self.net.active and not self.outbound_delivery and not self.files.sender_busy()
                and home.role_picker is None and not home.pointer_locked() and not home.file_drag_over)

    def make_primary(self, pet):
        """把主控交给点中的常驻窗体，保留两边的骨骼、位置和文件归属。"""
        if (pet not in self.residents or not self.can_change_primary() or pet.pointer_locked()
                or pet.menu_open or pet.exit_direction is not None or pet.file_drag_over):
            return False
        selected = self.residents.copy()
        selected[selected.index(pet)] = self.home
        self._commit_residents([pet, *selected], [])
        return True

    def _change_primary(self, pet):
        old = self.home
        old.control.stop()
        if self.stool_race:
            from deskpet.desktop.stool_race import stop
            stop(self)
        old.interactionStarted.emit()
        pet.interactionStarted.emit()
        old.owner, old.local_guest = old.rig.name, True
        pet.owner, pet.local_guest = "", False
        pet._show_head_labels = old._show_head_labels
        pet._window_seating_enabled = old._window_seating_enabled
        pet.music, old.music = old.music, None
        pet.dance_choice = old.dance_choice
        pet.face_override, old.face_override = old.face_override, None
        self.home = pet
        if old.settings_dialog is not None:
            pet.settings_dialog, old.settings_dialog = old.settings_dialog, None
            pet.settings_dialog.home = pet
        if self.studio is not None:
            self.studio.home = pet
        self.net.role, self.net.outfit = pet.rig.name, pet.rig.outfit
        self.net.refresh_profile()
        for actor in (old, pet):
            actor.wall_attempt = 0
            actor._badge_head_y = None
            actor.redraw(refresh_hover_area=True)

    def set_resident_roles(self, roles, *, remember=True):
        """先准备全部新角色，资源损坏时保留原来的常驻名单。"""
        roles = tuple(roles)
        validate_roster(roles, self.home.rig.name)
        existing = {pet.rig.name: pet for pet in self.residents}
        visiting = {pet.rig.name: pet for pet in self.local_guests
                    if pet.exit_direction is None or pet.visible_departure()}
        selected, created = [], []
        try:
            for name in roles[1:]:
                pet = existing.get(name) or visiting.get(name)
                if pet is None:
                    pet = self.new_local_pet(name)
                    created.append(pet)
                selected.append(pet)
        except (RuntimeError, OSError) as error:
            for pet in created:
                self.dispose_pet(pet)
            raise RuntimeError(f"无法载入{name}的角色资源") from error

        self._commit_residents([self.home, *selected], created, remember=remember)

    def remove_resident(self, pet):
        if pet in self.residents:
            self._commit_residents([self.home, *(p for p in self.residents if p is not pet)], [])

    def _commit_residents(self, members, created, *, remember=True):
        previous = (self.home, *self.residents)
        if self.cup and tuple(members) != previous:
            self.cup.close()
        removed = [pet for pet in previous if pet not in members]
        for pet in members:
            if self.local_guests.pop(pet, None) is not None:
                if pet.exit_direction is not None:
                    # Removing the visit first also disarms its walkedOut callback.
                    direction = pet.exit_direction
                    pet.exit_direction = None
                    pet.wall_attempt = 0
                    pet.setAcceptDrops(not pet.mouse_passthrough)
                    if pet.mode in ("exit", "walk", "hover"):
                        if pet.mode == "exit":
                            pet.mode = "walk"
                        # A nearly departed visitor can still be clicked by the
                        # trailing edge of its sprite. Bring it back into view.
                        area = pet.display.availableGeometry()
                        length = area.width() if abs(direction) == 1 else area.height()
                        margin = min(pet.edge_span(), length * .45)
                        gap = edge_distance(area, pet.root, direction)
                        if gap < margin:
                            pet.root += along(-direction, margin-gap)
                        pet.face_exit(-direction)
                        pet.redraw(refresh_hover_area=True)
                self.remember_outfit(pet)
            if pet not in previous:
                self.end_local_visits_for_role(pet.rig.name, immediate=True)
        if members[0] is not self.home:
            self._change_primary(members[0])
        self.residents = members[1:]
        present = [pet for pet in members if pet not in created]
        for pet in created:
            place_resident(pet, previous[0], present)
            present.append(pet)
        for pet in removed:
            self.interrupt_actions(pet)
            self.drop_duet(pet)
            self.files.guest_left(pet)
            self.dispose_pet(pet)
        control = self.home.control
        if control.active:
            if control.pending and control.pending[1] in removed:
                control.pending = None
                control.hint.set_status("")
            control._sync_target()
        if remember:
            self.settings.setValue("role", self.home.rig.name)
            self.settings.setValue(RESIDENTS_KEY, list(self.resident_roles[1:]))
        self.make_room_for_remote_guests()
        if self.home.settings_dialog:
            self.home.settings_dialog.refresh()

    def add_visitor_to_residents(self, guest, replace=None):
        """菜单展开期间名单可能变化，替换前重新核对访客和被选中的名额。"""
        members = [self.home, *self.residents]
        if guest not in self.local_guests and guest not in self.guests.values() and guest not in self.leaving:
            return False
        # A disconnected visitor may still be walking out. Only copy its
        # outfit to a new local pet; never take ownership of a network window.
        if guest in self.leaving and not guest.visible_departure():
            return False
        if guest.rig.name in self.resident_roles:
            return False
        if replace is None:
            if len(members) >= MAX_RESIDENTS:
                return False
        elif (replace not in members or len(members) != MAX_RESIDENTS
              or (replace is self.home and not self.can_change_primary())):
            return False

        created = []
        if guest in self.local_guests:
            pet = guest
        else:
            # A friend's window still belongs to the remote session.
            try:
                pet = self.new_local_pet(guest.rig.name, guest.rig.outfit)
            except (OSError, RuntimeError) as error:
                QToolTip.showText(QCursor.pos(), f"加入常驻失败，{error}")
                return False
            created.append(pet)
            self.remember_outfit(pet)
        if replace is None:
            members.append(pet)
        else:
            members[members.index(replace)] = pet
        self._commit_residents(members, created)
        return True

    @property
    def frame_rate(self):
        """返回本机桌宠与访客共用的动画帧率。"""
        return self.home.frame_rate

    def set_frame_rate(self, fps):
        """同步更新本机、来访和正在离场的角色，并保存本机选择。"""
        for pet in (self.home, *self.visitor_pets, *self.leaving):
            pet.timer.set_frame_rate(fps)
        self.settings.setValue("frameRate", fps)

    def set_render_quality(self, quality):
        """切换渲染质量并立即重绘所有角色，保存本机选择。"""
        from deskpet.animation.rig import set_render_quality

        if not set_render_quality(quality):
            return
        self.settings.setValue("renderQuality", quality)
        for pet in (self.home, *self.visitor_pets, *self.leaving):
            pet.redraw()

    def set_character_size(self, percent):
        """立即缩放此桌面的本机、访客和正在离场的角色。"""
        from pet import SIZE_OPTIONS

        if percent not in SIZE_OPTIONS.values():
            return
        pets = tuple(dict.fromkeys((self.home, *self.visitor_pets, *self.leaving)))
        for pet in pets:
            if pet.size_percent != percent:
                self.drop_duet(pet)
                self.interrupt_actions(pet)
        for pet in pets:
            pet.set_character_size(percent, remember=pet is self.home)

    def set_local_visits(self, enabled):
        """更新单机来访配置，开启或停止随机来访计时。"""
        self.settings.setValue("localVisitsEnabled", enabled)
        if enabled:
            self.next_local_visit = 0.
            self.local_visit_timer.start()
        else:
            self.local_visit_timer.stop()
            for guest in tuple(self.local_guests):
                self.end_local_visit(guest)

    def local_visit_block_changed(self, role, blocked):
        """屏蔽时沿用正常离场流程，交还访客保管的文件。"""
        if blocked:
            self.end_local_visits_for_role(role)

    def set_desktop_pet_limit(self, limit):
        """Set the desktop population target and make room by sending local visitors away."""
        if type(limit) is not int or limit not in self.PET_LIMITS:
            raise ValueError("桌面人数可设为 3 至 10")
        self.desktop_pet_limit = limit
        self.settings.setValue("desktopPetLimit", limit)
        self.make_room_for_remote_guests()

    def has_local_visitor_room(self):
        """Reserve the home pet's place and give accepted remote entries first choice."""
        visiting_peers = {link.peer for link in self.guests}
        reserved = len(self.net.pending_visitor_peers()-visiting_peers)
        occupied = 1+len(self.visitor_pets)+len(self.leaving)+reserved
        return occupied < self.desktop_pet_limit

    def make_room_for_remote_guests(self):
        local = [guest for guest in self.local_guests if guest.exit_direction is None]
        remaining = max(0, self.desktop_pet_limit-1-len(self.residents)-len(self.guests))
        excess = len(local)-remaining
        if excess <= 0:
            return
        # Prefer guests already due to leave, without interrupting a visitor
        # the user is currently holding or using to store a file if possible.
        local.sort(key=lambda pet: (pet.mode in ("held", "pinned") or pet.menu_open or pet.rig.carrying
                                    or pet.file_press is not None or pet.file_drag_over,
                                    self.local_guests[pet]))
        for guest in local[:excess]:
            self.end_local_visit(guest)

    def local_visit_tick(self):
        """在桌面容量与角色状态允许时生成一个单机来访角色。"""
        if self.cup is not None or not self.local_visit_timer.isActive():
            return
        now = time.monotonic()
        for guest, deadline in tuple(self.local_guests.items()):
            if (now >= deadline and guest.mode == "walk"
                    and not (guest.menu_open or guest.file_drag_over or guest.file_press is not None)
                    and not any(item.pet is guest for item in self.files.parcels)):
                self.end_local_visit(guest)
        if (now < self.next_local_visit or not self.home.isVisible() or self.home.menu_open
                or self.home.portal or self.home.mode in ("enter", "exit", "cross") or not self.has_local_visitor_room()):
            return
        self.next_local_visit = now + random.uniform(45., 90.)
        # Outfits are preferences, not additional candidates for a visit.
        present = {pet.rig.name for pet in (self.home, *self.visitor_pets, *self.leaving)}
        choices = [name for name in installed_roles()
                   if name not in present and not self.visit_blocks.is_blocked(name)]
        if not choices:
            return
        role = random.choice(choices)
        try:
            guest = self.new_local_pet(role)
        except (RuntimeError, OSError) as error:
            print(f"无法创建单机访客 {role}：{error}", file=sys.stderr)
            return
        self.local_guests[guest] = now + random.uniform(90., 180.)
        surface = self.home.surface
        axis = WALK_DIRECTION[surface]
        directions = tuple(WALK_DIRECTION) if guest.orbit_enabled else (-axis, axis)
        guest.enter_screen(random.choice(directions), screen=self.home.display, surface=surface)

    def end_local_visits_for_role(self, role, *, immediate=False):
        """按干员身份处理单机访客，保留同名好友及其服装。"""
        for guest in tuple(self.local_guests):
            if guest.rig.name == role:
                self.end_local_visit(guest, immediate=immediate)

    def end_local_visit(self, guest, *, immediate=False):
        """正常离场走出屏幕，同名替换时在新角色显示前交还文件并移除。"""
        if guest not in self.local_guests or (guest.exit_direction is not None and not immediate):
            return
        self.interrupt_actions(guest)
        self.drop_duet(guest)
        guest.setAcceptDrops(False)
        self.files.guest_left(guest)

        def finished():
            """在单机访客离场完成后释放其窗体和相关状态。"""
            if self.local_guests.pop(guest, None) is not None:
                self.dispose_pet(guest)

        if immediate or guest.isHidden():
            finished()
        else:
            guest.walkedOut.connect(finished)
            area = guest.display.availableGeometry()
            axis = WALK_DIRECTION[guest.surface]
            direction = min((axis, -axis), key=lambda edge: edge_distance(area, guest.root, edge))
            guest.start_exit(direction)

    def set_enabled(self, enabled):
        """根据用户设置启动或停止局域网穿屏，并同步设置和界面。"""
        if enabled:
            try:
                self.net.start()
            except OSError as err:
                QMessageBox.warning(self.home.settings_dialog or self.home, "无法开启局域网穿屏", str(err))
                return
        else:
            self.drop_duet(self.home)
            self.net.stop()
        self.settings.setValue("lan/enabled", bool(enabled))

    def set_name(self, value):
        """同步访客头顶的公开名称，忽略空白输入和未修改的名字。"""
        name = clean_name(value)
        if name and name != self.net.name:
            self.net.rename(name)
            self.settings.setValue("lan/name", name)

    def cancel_departure(self):
        """在新交互需要留住角色时取消尚未生效的出访。"""
        if self.net.pending and not self.net.active:
            self.net.pending.close()

    @staticmethod
    def walk_pose(pet, direction):
        """打包角色跨屏时的步态相位与距指定边缘的距离。"""
        area = pet.display.availableGeometry()
        return dict(phase=pet.rig.walk_phase(), surface=pet.surface,
                    distance=min(240., max(0., edge_distance(area, pet.root, direction))))

    def waiting_at_wall(self, pet):
        """判断桌宠是否正等待串门交接或舞伴，需要暂留屏幕边缘。"""
        if pet is self.home:
            return self.net.pending is not None
        if pet.local_guest:
            return False
        return pet.visit_link.wait_for_handoff or time.monotonic() < getattr(pet, "wall_deadline", 0.)

    def drop_duet(self, pet):
        """清理指定角色参与的双人舞或会合安排。"""
        if self.duet and pet in (self.home, self.duet.guest):
            self.duet = None
        if pet in (self.home, self.duet_traveller):
            self.duet_traveller = None

    def contact_available(self, pet):
        """判断角色能否在站立或悬停状态开始双人接触动作。"""
        return (self.available_for_duet(pet, modes=("walk", "hover"), allow_departing=True)
                and pet.portal is None and pet.file_press is None and pet.window_seat is None
                and pet.control.jump is None)

    def contact_candidates(self, actor, passenger=None):
        """按常驻名单和访客顺序列出同屏可互动对象，不随走动改变顺序。"""
        for pet in (self.home, *self.visitor_pets, *self.leaving):
            if (pet is not actor and (passenger is None or pet is passenger)
                    and pet.display == actor.display and self.contact_available(pet)):
                yield pet

    @staticmethod
    def _contact_distance(actor, partner):
        return math.hypot(partner.root.x()-actor.root.x(), partner.control.depth-actor.control.depth)

    def in_contact_range(self, actor, partner):
        return self._contact_distance(actor, partner) < 2.6*max(actor.rig.standing_height, partner.rig.standing_height)

    def nearby_contact_partner(self, actor, passenger=None, *, allow_approach=False):
        """只有自动靠近时可以跨深度选人。真正开始接触仍须同层。"""
        if self.pair_contact is not None or not self.contact_available(actor):
            return None
        return min((pet for pet in self.contact_candidates(actor, passenger)
                    if (allow_approach or pet.control.depth == actor.control.depth)
                    and self.in_contact_range(actor, pet)),
                   key=lambda pet: self._contact_distance(actor, pet), default=None)

    def start_pair_contact(self, actor, action, passenger=None):
        """尝试启动指定的双人动作，并返回是否接受。"""
        pair = self._prepare_pair_contact(actor, action, passenger)
        if pair is None:
            return False
        self._begin_pair_contact(pair)
        return True

    def start_broom_flight(self, actor, passenger=None):
        """Start a mouse-controlled broom flight from either context menu."""
        if (self.pair_contact is not None or not self.contact_available(actor)
                or not pair_allowed("broom_ride", actor, passenger)):
            return False
        if passenger is None:
            if actor.rig.name != ANGELINA:
                return False
        elif self.nearby_contact_partner(actor, passenger) is None:
            return False
        flight = BroomRide(actor, passenger, follow_cursor=True)
        if not flight.can_start:
            return False
        self._begin_pair_contact(flight)
        return True

    def _prepare_pair_contact(self, actor, action, passenger):
        """验证互动对象与动作空间，返回可启动的双人动作实例。"""
        passenger = self.nearby_contact_partner(actor, passenger)
        if passenger is None or action not in PAIR_ACTIONS or not pair_allowed(action, actor, passenger):
            return None
        pair = ACTION_HANDLERS[action](actor, passenger)
        return pair if pair.can_start else None

    def _begin_pair_contact(self, pair):
        """解除参与者的其他交互，启动动作并返回回执。"""
        for pet in pair.pets:
            self.drop_duet(pet)
            pet.cancel_pointer_interaction()
            pet.mode = "pair"
            pet.rig.mount_suspended = True
            pet.rig.walk(False)
        self.cancel_departure()
        self.pair_contact = pair
        if isinstance(pair, BroomRide) and pair.follow_cursor:
            for pet in pair.pets:
                pet.set_flight_passthrough(True)
            self.tray_land = self.tray_menu.addAction("扫帚降落", pair.request_landing)
            self.tray_menu.insertAction(self.tray_passthrough, self.tray_land)
        self.home.control.order.sync(self.home)
        return ActionReceipt(pair)

    def end_pair_contact(self, pet=None, *, interrupted=True, preserve_pose=False):
        """结束当前接触动作，并按中断方式释放双方姿态和执行回执。"""
        pair = self.pair_contact
        if pair and (pet is None or pet in pair.pets):
            self.pair_contact = None
            self.home.control.order.clear()
            for member in pair.pets:
                member.rig.mount_suspended = False
            pair.release(pet if preserve_pose else None, interrupted=interrupted)
            if self.tray_land is not None:
                self.tray_menu.removeAction(self.tray_land)
                self.tray_land.deleteLater()
                self.tray_land = None
                for member in pair.pets:
                    member.set_flight_passthrough(False)
            self.finish_policy_action(pair, interrupted)

    def advance_pair_contact(self, pet, dt):
        """由发起者的帧循环同步更新两名角色，检查期间是否仍可互动。"""
        pair = self.pair_contact
        if pair is None:
            return
        if not pair.still_available():
            self.end_pair_contact()
        elif pet is pair.actor:
            if pair.advance(dt):
                # Contact tiles and GPU surfaces may appear during the pose.
                self.home.control.order.sync(self.home)
            else:
                self.end_pair_contact(interrupted=False)

    def gesture_available(self, actor, action, target=None):
        """检查指定手势和目标能否立即开始。"""
        packet = self.files.fallen_packets.get(actor)
        return (action in GESTURES and self.gesture_action is None and not (packet and packet.reach_time > 0.)
                and ACTION_HANDLERS[action].can_start(actor, target))

    def _begin_gesture(self, gesture_type, actor, duration, intensity, target, **options):
        """中止角色冲突状态并启动指定持续时间和强度的手势。"""
        gesture = gesture_type(actor, duration=duration, intensity=intensity, target=target, **options)
        self.drop_duet(actor)
        actor.mode = "gesture"
        self.gesture_action = gesture
        return ActionReceipt(gesture)

    def end_gesture(self, pet=None, *, interrupted=True, preserve_pose=False):
        """释放当前手势，并将完成或中断状态写入策略回执。"""
        gesture = self.gesture_action
        if gesture is not None and (pet is None or pet in (gesture.actor, gesture.target)):
            self.gesture_action = None
            gesture.release(interrupted=interrupted, preserve_pose=preserve_pose and pet is gesture.actor)
            self.finish_policy_action(gesture, interrupted)

    def advance_gesture(self, pet, dt):
        """在执行角色的帧循环中推进手势，结束后释放控制。"""
        gesture = self.gesture_action
        if gesture is not None and pet is gesture.actor:
            if not gesture.still_available():
                self.end_gesture(pet)
            elif not gesture.advance(dt):
                self.end_gesture(pet, interrupted=False)

    def interrupt_actions(self, pet, *, preserve_pose=False):
        """中断指定角色参与的接触、手势及策略，可保留它的当前姿态。"""
        self.eggs.interrupt(pet)
        self.social.interrupt(pet)
        self.end_pair_contact(pet, preserve_pose=preserve_pose)
        self.end_gesture(pet, preserve_pose=preserve_pose)
        if self.policy_controls(pet):
            receipt = self.policy_runner.receipt
            if receipt is not None:
                if receipt.action is self.pair_contact:
                    self.end_pair_contact()
                if receipt.action is self.gesture_action:
                    self.end_gesture()
            self.policy_status = "interrupted"
            self.policy_runner = None
            self.policy_timer.stop()

    def policy_controls(self, pet):
        """判断指定角色是否被正在运行的策略占用。"""
        return pet.social_walk is not None or (self.policy_runner is not None and pet in self.policy_runner.participants)

    def run_policy(self, program, actor, partner=None):
        """校验并启动策略，返回是否成功接受。

        program 为脚本文本、UTF-8 字节或动作树。actor 绑定 self。
        partner 为可选搭档，省略时由当前同屏角色和站位决定。
        """
        tree = load_policy_source(program) if isinstance(program, (str, bytes)) else validate_policy(program)
        if self.policy_runner is not None or not actor.isVisible():
            return False
        if partner is None:
            partner = self.nearby_contact_partner(actor)
        roles = {"self": actor, "home": self.home, "partner": partner}
        self.policy_runner = PolicyRunner(tree, roles, self.launch_policy_action, self.check_policy_condition)
        for pet in self.policy_runner.participants:
            self.social.interrupt(pet)
            self.drop_duet(pet)
        self.policy_status = "running"
        self.policy_clock = time.monotonic()
        self.advance_policy()
        if self.policy_runner is None:
            return self.policy_status == "completed"
        self.policy_timer.start()
        return True

    def open_policy(self, actor, partner):
        """让用户选择一个策略文件，读取内容并对当前角色执行。"""
        path, _ = QFileDialog.getOpenFileName(actor, "执行动作策略", "", "动作策略 (*.policy)")
        if not path:
            return
        try:
            with open(path, "rb") as file:
                source = file.read(MAX_POLICY_BYTES+1)
            if not self.run_policy(source, actor, partner):
                raise ValueError("当前角色无法开始该动作策略")
        except (OSError, ValueError, RecursionError) as error:
            QToolTip.showText(QCursor.pos(), str(error), actor)

    def check_policy_condition(self, node, roles):
        """根据当前角色条件判断策略的原子条件。"""
        if node["op"] == "can_start":
            return self._prepare_policy_action(node["action"], roles) is not None
        actor = roles[node["actor"]]
        return actor is not None and actor.isVisible() and actor in self.files.fallen_packets

    def _prepare_policy_action(self, node, roles):
        """验证并准备策略动作，返回可启动的回调。"""
        actor = roles[node["actor"]]
        target = roles.get(node.get("target"))
        if actor is None or not actor.isVisible() or ("target" in node and target is None):
            return None
        return ACTION_HANDLERS[node["op"]].prepare(self, node, actor, target)

    def launch_policy_action(self, node, roles):
        """准备并启动一个策略动作，返回对应执行回执。"""
        prepared = self._prepare_policy_action(node, roles)
        return prepared() if prepared is not None else None

    def finish_policy_action(self, action, interrupted):
        """将被跟踪动作的完成或中断结果写回策略执行器。"""
        receipt = self.policy_runner.receipt if self.policy_runner is not None else None
        if receipt is not None and receipt.action is action:
            receipt.status = "interrupted" if interrupted else "completed"

    def advance_policy(self):
        """用两次定时更新的时间差推进策略，并在结束后停止计时器。"""
        runner = self.policy_runner
        if runner is None:
            return
        now = time.monotonic()
        dt, self.policy_clock = now-self.policy_clock, now
        runner.advance(dt)
        if runner.status != "running":
            self.policy_status = runner.status
            self.policy_runner = None
            self.policy_timer.stop()
            self.social.local.policy_finished(runner)

    @staticmethod
    def available_for_duet(pet, modes=("walk", "dance"), *, allow_departing=False):
        """检查角色是否可见、处于可用状态且没有需要优先处理的交互。"""
        link = getattr(pet, "visit_link", None)
        departing = allow_departing and pet.visible_departure()
        return (pet.surface == DOWN and (pet.mode in modes or departing) and (pet.exit_direction is None or departing)
                and ("dance" not in modes or not uses_seat(pet.rig))
                and not pet.rig.carrying and not pet.file_drag_over
                and not (pet.desktop and pet in pet.desktop.files.fallen_packets)
                and (departing or not (link and (link.wait_for_handoff or link.closed)))
                and not pet.isHidden() and not pet.menu_open)

    def duet_tick(self, pet, dt, now, area):
        """推进角色的共舞会合或同步舞步，返回本帧是否由共舞逻辑接管。"""
        home = self.home
        source = home.music
        if not self.visitor_pets or not source or source.stop_event.is_set() or home.control.active:
            self.drop_duet(home)
            return False
        state = source.state
        if (pet.local_guest and uses_seat(pet.rig) and not self.policy_controls(pet)
                and pet.display == home.display and not self.net.active and not self.net.pending):
            # A seated guest can follow the shared beat without entering the duet route.
            return pet.dance_tick(dt, now, area.bottom()-6, state=state)
        if (now-state.audible >= .85 or self.net.active or self.net.pending or self.policy_controls(home)
                or not self.available_for_duet(home)):
            self.drop_duet(home)
            return False

        if self.duet:
            guest = self.duet.guest
            if (self.policy_controls(guest) or not self.available_for_duet(guest)
                    or display_distance(guest.display, home.display) != 0
                    or home.display != self.duet.screen or home.display.availableGeometry().getRect() != self.duet.area
                    or self.duet.sizes != (home.size_percent, guest.size_percent)):
                self.drop_duet(guest)
        if not self.duet:
            if self.select_duet_partner(pet, dt, area):
                return True
        floor = area.bottom()-6
        if self.duet and pet in (home, self.duet.guest):
            self.duet.advance(pet, dt, now, floor, state)
            return True
        if pet.local_guest and pet.display == home.display and self.available_for_duet(pet):
            if self.duet and self.duet.move is not None:
                return pet.dance_tick(dt, now, floor, state=state, beat=self.duet.beat, choice=self.duet.move)
            if not self.duet and home.mode == "dance":
                return pet.dance_tick(dt, now, floor, state=state, choice=home.dance_choice)
        return False

    def select_duet_partner(self, pet, dt, area):
        """寻找并靠近合适的同屏角色，在会合后建立双人舞。"""
        home = self.home
        candidates = []
        for guest in self.visitor_pets:
            if self.policy_controls(guest):
                continue
            link = getattr(guest, "visit_link", None)
            if link and (link.wait_for_handoff or link.closed):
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
        """根据本机出访与托盘可用状态显示或隐藏备用召回按钮。"""
        self.tray_passthrough.setChecked(self.home.mouse_passthrough)
        if self.recall_button is None:
            return
        needed = (bool(self.net.active) or self.home.mouse_passthrough) and not QSystemTrayIcon.isSystemTrayAvailable()
        self.recall_button.setText("召回我的桌宠" if self.net.active else "桌宠设置")
        if needed and self.recall_button.isHidden():
            self.recall_button.showNormal()
        elif not needed:
            self.recall_button.hide()

    def recall_or_settings(self):
        if self.net.active:
            self.recall_home()
        else:
            self.home.show_settings()

    def away_changed(self, away):
        """按出发或返回状态安排跨屏或传送门动画，并更新托盘提示。"""
        self.courier_wait.stop()
        if self.tray_watch:
            if away:
                self.tray_watch.start()
            else:
                self.tray_watch.stop()
            self.sync_recall_button()
        if away:
            self.interrupt_actions(self.home)
            self.drop_duet(self.home)
            self.home.stop_music()
            offer = self.net.active.offer
            self.outbound_delivery = offer.get("delivery", "")
            if self.home.fullscreen_hidden:
                # A pending visit may have been accepted while the screen was
                # hidden. Only the return message should reveal the home pet.
                self.home.hide()
                self.home.timer.stop()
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
                        self.home.timer.start()
                    self.home.reveal_on_desktop()
            elif delivery and self.home.return_portal_x is not None and self.home.isHidden():
                self.home.start_portal_entry(-self.home.facing, self.home.rig.walk_phase())
            else:
                self.home.enter_screen(self.net.return_direction, **self.net.return_pose)
            self.tray.setToolTip("明日方舟桌宠")

    def courier_exited(self):
        """处理送件角色走出本机视野后的浮条与自动返回计时。"""
        if self.outbound_delivery:
            self.files.sender_left(self.outbound_delivery)
            if self.net.active and not self.net.return_portal:
                self.courier_wait.start()

    def courier_returning(self, direction, phase):
        """清除送件等待状态，并按给定方向和步态播放返回动画。"""
        self.courier_wait.stop()
        self.courier_exited()
        self.home.start_portal_entry(direction, phase)

    def return_courier(self, guest, link):
        """让送件访客通过传送门离开，并通知其主人播放返回动画。"""
        direction = guest.portal_direction()
        phase = guest.rig.walk_phase()
        guest.walkedOut.connect(lambda: link.sock.disconnectFromHost() if not link.closed else None)
        guest.start_portal_exit(direction)
        # Socket errors can synchronously end the visit and dispose the guest.
        link.send("courier-return", delivery=link.offer["delivery"], direction=direction, phase=phase)

    def arrive(self, link, data):
        """建立远端访客并接入桌面交互，按普通串门或收件地点播放入场。"""
        role = data["role"] if role_available(data["role"]) else "阿米娅"
        try:
            guest = type(self.home)(role=role, size=self.home.size_percent, owner=data["name"],
                                    outfit=data.get("outfit", ""))
        except (RuntimeError, OSError):
            link.close()
            return
        self.end_local_visits_for_role(role, immediate=True)
        guest.visit_link = link
        guest.desktop = self
        guest.gravity_direction = self.home.gravity_direction
        guest.orbit_enabled = self.home.orbit_enabled
        guest.timer.set_frame_rate(self.frame_rate)
        self.guests[link] = guest
        def visit_wall(direction):
            """保存访客碰墙后的短暂等待时间，并向对端同步移动状态。"""
            if guest.rig.carrying:
                return
            guest.wall_deadline = time.monotonic()+.35
            self.net.guest_wall(link, direction, **self.walk_pose(guest, direction))
        guest.wallHit.connect(visit_wall)
        guest.sendHome.connect(link.close)
        guest.interactionStarted.connect(lambda: self.drop_duet(guest))
        guest.interactionStarted.connect(lambda: self.interrupt_actions(guest))
        screen = self.files.arrival(data["delivery"], link, guest) if data.get("delivery") else None
        if screen is not None:
            guest.start_portal_entry(data["direction"], phase=data.get("phase", 0.), screen=screen,
                                     door=screen.availableGeometry().center().x())
        else:
            guest.enter_screen(data["direction"], **self.net.pose(data))
        self.make_room_for_remote_guests()

    def benches_on(self, screen):
        """返回指定屏幕上供角色使用的长凳。"""
        benches = []
        for other in (self.home, *self.visitor_pets):
            if other.bench is None or other.bench in benches or other.isHidden():
                continue
            if other.display == screen or other.display.availableGeometry() == screen.availableGeometry():
                benches.append(other.bench)
        return benches

    def nearest_seat(self, pet, area):
        """寻找附近的可坐位置，方便访客与本机角色同坐。"""
        best = None
        nearest = float("inf")
        for bench in self.benches_on(pet.display):
            if bench is pet.bench:
                continue
            side = bench.vacancy()
            if side is None or not area.contains(bench.rect.center().toPoint()):
                continue
            distance = abs(bench.seat_x(side)-pet.root.x())
            if distance < nearest:
                best, nearest = (bench, side), distance
        return best

    def rename_guest(self, link, name):
        """将网络同步的名称应用到对应访客的显示标签。"""
        if link in self.guests:
            self.guests[link].owner = name
            self.guests[link].redraw()

    def depart(self, link):
        """让离开的远端访客完成退出动画，并清理其关联状态。"""
        guest = self.guests.pop(link, None)
        if guest:
            self.interrupt_actions(guest)
            self.files.guest_left(guest)
            self.drop_duet(guest)
            portal_exit = link.offer and link.offer.get("delivery") and guest.mode in ("walk", "hover")
            wall_exit = guest.mode == "walk" and guest.wall_attempt == guest.travel_direction
            replaced = any(other.live and other.peer == link.peer for other in self.net.incoming)
            if self.net.identity and not replaced and (portal_exit or wall_exit):
                guest.setAcceptDrops(False)
                self.leaving.add(guest)
                def finished():
                    """在远端访客退出画面后释放窗体和跨屏状态。"""
                    self.leaving.discard(guest)
                    self.dispose_pet(guest)
                guest.walkedOut.connect(finished)
                if portal_exit:
                    guest.start_portal_exit()
                else:
                    guest.start_exit(guest.travel_direction)
            else:
                self.dispose_pet(guest)

    @staticmethod
    def dispose_pet(pet):
        """停止角色活动并延迟回收窗体，避开仍在执行的原生输入或菜单回调。"""
        pet.timer.stop()
        pet.control.stop()
        pet.setEnabled(False)
        pet.cancel_pointer_interaction()
        pet.clear_crossing()
        pet.clear_window_highlight()
        pet.detach_window()
        pet.leave_bench()
        for menu in pet.findChildren(QMenu):
            menu.close()
        pet.hide()
        # Native input and menu callbacks may still be unwinding on this widget.
        rig = pet.rig
        pet.destroyed.connect(lambda: rig.close())
        pet.deleteLater()

    def close(self):
        """停止局域网服务和本机定时器，并销毁访客与辅助界面。"""
        self.eggs.close()
        if self.cup is not None:
            self.cup.close()
        self.fullscreen_timer.stop()
        self.social.close()
        if self.studio is not None:
            self.studio.close()
        self.local_visit_timer.stop()
        self.updates.stop()
        if self.release_notice is not None:
            self.release_notice.close()
        self.policy_timer.stop()
        self.policy_runner = None
        self.end_pair_contact(interrupted=False)
        self.end_gesture(interrupted=False)
        if self.tray_watch:
            self.tray_watch.stop()
            self.recall_button.hide()
        self.drop_duet(self.home)
        self.home.stop_music()
        if self.home.settings_dialog is not None:
            self.home.settings_dialog.close()
        self.files.close()
        self.net.stop()
        for guest in (*self.residents, *self.local_guests):
            self.dispose_pet(guest)
        self.residents.clear()
        self.local_guests.clear()
        for guest in self.leaving:
            self.dispose_pet(guest)
        self.leaving.clear()
        self.tray.hide()
        self.dispose_pet(self.home)
