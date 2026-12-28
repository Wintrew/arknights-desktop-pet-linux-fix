"""Choose an operator and preview their outfits before switching."""
import os
import subprocess
import sys
from threading import Event
from time import monotonic

from PySide6.QtCore import QObject, QTimer, QSize, Qt, QThreadPool, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout,
)

from deskpet import SUPPORT_GROUP
from deskpet.animation.outfits import CATEGORIES, CATEGORY_BY_ROLE, outfit_available, outfit_choices
from deskpet.animation.performances import PERFORMANCES
from deskpet.animation.portraits import portrait, portrait_preview
from deskpet.animation.role_assets import (
    PackError, action_source, copied_archive, download_role_pack, pack_directory,
    prepare_role, role_available, role_name,
)
from deskpet.animation.roster import ROSTER, matches_role
from deskpet.desktop.role_cards import (
    CARD, DEFAULT_OUTFIT, LOCAL_VISIT_BLOCKED, OUTFIT_ID, PACK_ACTION, PortraitList, icon,
)
from deskpet.desktop.role_preview import RolePreview
from deskpet.desktop.resource_import import imports, summary
from deskpet.resource_bundles import Archive, BundleResult


STYLE = """
    QDialog { background: #142029; }
    QLabel, QListWidget, QLineEdit, QPushButton { color: #eaf0f3; font-size: 13px; }
    QLabel#title { font-size: 22px; font-weight: bold; }
    QLabel#subtle { color: #a6bbc5; }
    QLabel#name { font-size: 24px; font-weight: bold; }
    QLabel#outfit { font-size: 16px; font-weight: bold; }
    QFrame#stage {
        background: qradialgradient(cx:.43, cy:.45, radius:.76, fx:.43, fy:.45,
                    stop:0 #40525d, stop:.54 #293a46, stop:1 #21303a);
        border: 1px solid #394c59; border-radius: 16px;
    }
    QFrame#summary { background: #1b2a34; border-bottom-left-radius: 15px; border-bottom-right-radius: 15px; }
    QListWidget { background: transparent; border: none; outline: none; }
    QListWidget#categories { font-size: 14px; }
    QListWidget#categories::item { color: #c2d1da; padding-left: 10px; border-radius: 7px; }
    QListWidget#categories::item:hover { background: #243642; }
    QListWidget#categories::item:selected { background: #483937; color: #ffb494; font-weight: bold; }
    QLineEdit { background: #1e2e39; border: 1px solid #374c58; border-radius: 8px; padding: 6px 8px; }
    QPushButton { background: #21323d; border: 1px solid #3a505e; border-radius: 7px; padding: 7px 11px; }
    QPushButton:hover { background: #304753; }
    QPushButton:pressed { background: #182630; }
    QPushButton#visit { font-size: 12px; padding: 4px 8px; }
    QPushButton#visit:checked { background: #563541; color: #ffccd1; border-color: #995561; }
    QPushButton#visit:checked:hover { background: #70404c; }
    QPushButton#defaultSkin { font-size: 12px; padding: 5px 10px; }
    QPushButton#defaultSkin:checked { background: #473e2b; color: #ffda80; border-color: #94743c; }
    QPushButton#defaultSkin:checked:hover { background: #5a492e; }
    QMenu { color: #eaf0f3; background: #1e2e39; border: 1px solid #40525e; padding: 4px; }
    QMenu::item { padding: 6px 12px; border-radius: 4px; }
    QMenu::item:selected { background: #483937; color: #ffb494; }
    QPushButton#apply { background: #ffa27d; color: #251e1b; padding: 9px 16px;
                        font-size: 15px; font-weight: bold; border: 1px solid #ffa27d; }
    QPushButton#apply:hover { background: #ffb394; }
    QPushButton#apply:pressed { background: #e78764; }
    QPushButton:disabled, QPushButton#apply:disabled { color: #78919f; background: #1a2932; border-color: #31424b; }
    QLineEdit:focus, QPushButton:focus { border-color: #ffab89; }
    QScrollBar:vertical { background: transparent; width: 7px; }
    QScrollBar::handle:vertical { background: #4a6270; border-radius: 3px; min-height: 24px; }
    QScrollBar::handle:vertical:hover { background: #7892a1; }
    QScrollBar::handle:vertical:disabled { background: transparent; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
    QProgressBar { border: none; background: #314653; color: #edf4f7; }
    QProgressBar::chunk { background-color: #ffa27d; }
"""


def button(text, callback, symbol=None):
    control = QPushButton(text)
    control.setAutoDefault(False)
    if symbol:
        control.setIcon(icon(symbol))
    control.clicked.connect(callback)
    return control


def selection_available(role, outfit):
    return role_available(role) and (not outfit or outfit_available(role, outfit))


def all_outfits_available(role, *, studio=False):
    return all(outfit_available(role, asset) for asset, _ in outfit_choices(role, studio=studio) if asset)


class RolePackTask(QObject):
    """在工作线程依次安装所需的角色包。"""

    role_started = Signal(int, str)
    progress = Signal(int)
    finished = Signal(str, str)

    def __init__(self, roles, *, selected, from_disk, outfit="", studio=False):
        super().__init__()
        self.roles = roles
        self.selected = selected
        self.from_disk = from_disk
        self.source = None
        self.outfit = outfit
        self.studio = studio
        self.cancelled = Event()
        self.percent = -1

    def report(self, received, total):
        percent = min(100, 100 * received // total) if total else -1
        if percent != self.percent:
            self.percent = percent
            self.progress.emit(percent)

    def run(self):
        for number, role in enumerate(self.roles, 1):
            if self.cancelled.is_set():
                return
            self.percent = -1
            self.role_started.emit(number, role_name(role))
            try:
                if role in PERFORMANCES:
                    if not action_source(role):
                        download_role_pack(role, progress=self.report, cancelled=self.cancelled.is_set)
                    continue
                if self.from_disk:
                    archive = copied_archive(role)
                    if archive:
                        try:
                            self.source = Archive.capture(archive)
                        except (OSError, ValueError):
                            pass  # An unreadable source is never offered for deletion.
                    options = {"outfit": self.outfit} if self.outfit else {}
                    if not prepare_role(role, cancelled=self.cancelled.is_set, **options):
                        raise PackError("未找到已复制的资源包")
                elif not selection_available(role, self.outfit) or (
                        self.selected is None and not all_outfits_available(role, studio=self.studio)):
                    download_role_pack(role, progress=self.report, cancelled=self.cancelled.is_set)
                if not role_available(role):
                    raise PackError("资源包未安装成功")
                if self.outfit and not outfit_available(role, self.outfit):
                    raise PackError("资源包中没有这套服装，请使用新版角色包")
                if self.selected is None and not all_outfits_available(role, studio=self.studio):
                    raise PackError("资源包中的服装不完整，请使用新版角色包")
            except (OSError, PackError) as error:
                if not self.cancelled.is_set():
                    self.finished.emit(role_name(role), str(error) or "无法安装资源包")
                return
        if not self.cancelled.is_set():
            self.finished.emit("", "")


class LinuxDirectoryOpener(QTimer):
    """异步检查启动器的退出状态，防止 xdg-open 已启动但实际打开失败。"""

    completed = Signal(str, bool)

    def __init__(self, directory):
        # Some launchers keep running until the file manager closes. Closing
        # the picker must not kill one of them or block the UI waiting for it.
        super().__init__(QApplication.instance())
        self.directory = str(directory)
        self.commands = iter((["xdg-open", self.directory], ["gio", "open", self.directory]))
        self.requested_at = monotonic()
        self.process = None
        self.timeout.connect(self.check)
        self.env = os.environ.copy()
        if getattr(sys, "frozen", False):
            # Keep PyInstaller's bundled libraries out of the desktop session.
            if "LD_LIBRARY_PATH_ORIG" in self.env:
                self.env["LD_LIBRARY_PATH"] = self.env["LD_LIBRARY_PATH_ORIG"]
            else:
                self.env.pop("LD_LIBRARY_PATH", None)
            for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH", "QML_IMPORT_PATH"):
                self.env.pop(key, None)

    def launch(self):
        for command in self.commands:
            try:
                self.process = subprocess.Popen(command, env=self.env, start_new_session=True,
                                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                stderr=subprocess.DEVNULL)
            except OSError:
                continue
            self.start(100)
            return
        # A desktop portal may still be available when neither command exists.
        self.complete(self.process is None and QDesktopServices.openUrl(QUrl.fromLocalFile(self.directory)))

    def check(self):
        code = self.process.poll()
        if code is None:
            if self.interval() == 100 and monotonic()-self.requested_at > 3.:
                self.setInterval(2000)
            return
        self.stop()
        if code == 0:
            self.complete(True)
        else:
            self.launch()

    def complete(self, opened):
        self.completed.emit(self.directory, opened)
        self.deleteLater()


class RolePicker(QDialog):
    default_changed = Signal(str, object)

    def __init__(self, current, screen_area, parent=None, *, outfit="", selections=None, defaults=None,
                 visit_blocks=None, studio=False):
        # A transient of the pinned, non-focusable pet can stay above the file
        # manager even without its own "always on top" flag on X11/XWayland.
        linux = sys.platform.startswith("linux")
        detached = linux and parent is not None and bool(parent.windowFlags() & Qt.WindowStaysOnTopHint)
        super().__init__(None if detached else parent)
        if detached:
            self.setWindowIcon(parent.windowIcon())
            parent.destroyed.connect(self.reject)
        self.current = current
        self.current_outfit = outfit
        self.studio = studio
        self.visit_blocks = visit_blocks
        self.role = None
        self.outfit = ""
        self.task = None
        self.retry_role = None
        # Browsing another outfit must not change saved preferences on cancel.
        self.selections = dict(selections or {})
        self.selections[current] = outfit
        self.defaults = dict(defaults or {})
        self.selections.update(self.defaults)
        self.setWindowTitle("明日方舟桌宠 · 切换干员")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, not linux)
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("切换干员")
        title.setObjectName("title")
        self.total = QLabel()
        self.total.setObjectName("subtle")
        self.total.setMinimumWidth(41)
        self.search = QLineEdit()
        self.search.addAction(icon("搜索"), QLineEdit.LeadingPosition)
        self.search.setPlaceholderText("搜索干员")
        self.search.setAccessibleName("搜索干员")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(245)
        self.search.setMinimumWidth(88)
        self.folder = button("资源文件夹", self.open_pack_directory, "目录")
        self.refresh = button("刷新资源", self.refresh_packs, "刷新")
        self.download_all = button("一键下载全部", lambda: self.start_task(), "下载")
        self.download_all.setToolTip("下载缺少的干员、服装和动作资源")
        header.addWidget(title)
        header.addWidget(self.total)
        header.addSpacing(8)
        header.addWidget(self.search, 2)
        header.addStretch(1)
        for control in (self.folder, self.refresh, self.download_all):
            header.addWidget(control)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.categories = QListWidget()
        self.categories.setAccessibleName("职业分类")
        self.categories.setObjectName("categories")
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.categories.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.categories.setIconSize(QSize(18, 18))
        self.categories.setSpacing(2)
        for name in ("全部", *CATEGORIES):
            item = QListWidgetItem(icon(name), name, self.categories)
            item.setSizeHint(QSize(84, 42))
        self.categories.setCurrentRow(0)
        body.addWidget(self.categories)
        self.roles = PortraitList()
        self.roles.setAccessibleName("可切换的干员")
        for name in ROSTER:
            item = QListWidgetItem(name, self.roles)
            item.setData(Qt.UserRole, name == current)
            if name == current:
                self.roles.setCurrentItem(item)
        if not self.roles.currentItem():
            self.roles.setCurrentRow(0)
        body.addWidget(self.roles, 1)
        self.empty = QLabel("没有匹配的干员", self.roles.viewport())
        self.empty.setObjectName("subtle")
        self.empty.hide()
        body.addWidget(self.create_stage())
        layout.addLayout(body, 1)

        message_row = QHBoxLayout()
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.message.setWordWrap(True)
        self.message.hide()
        message_row.addWidget(self.message, 1)
        self.retry = button("从 GitHub 下载", self.retry_online)
        self.retry.hide()
        message_row.addWidget(self.retry)
        layout.addLayout(message_row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setAccessibleName("角色资源安装进度")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(4)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        self.categories.currentTextChanged.connect(self.filter_roles)
        self.search.textChanged.connect(self.filter_roles)
        self.roles.currentItemChanged.connect(self.select_role)
        self.roles.itemDoubleClicked.connect(self.choose)
        if self.visit_blocks:
            self.roles.setContextMenuPolicy(Qt.CustomContextMenu)
            self.roles.customContextMenuRequested.connect(self.role_menu)
            self.visit_blocks.changed.connect(self.visit_block_changed)
        self.outfits.currentItemChanged.connect(self.select_outfit)
        self.outfits.itemDoubleClicked.connect(self.apply_selection)
        self.outfits.setContextMenuPolicy(Qt.CustomContextMenu)
        self.outfits.customContextMenuRequested.connect(self.outfit_menu)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(self.apply_selection)
        self.finished.connect(self.stop_task)
        QApplication.instance().aboutToQuit.connect(self.stop_task)
        self.offline = imports()
        self.offline.progress.connect(self.show_import)
        self.offline.finished.connect(self.import_complete)
        self.refresh_packs(initial=True)
        self.roles.setFocus()
        width = min(1260, screen_area.width()-36)
        self.configure_width(width)
        self.resize(width, min(780, screen_area.height()-66))
        self.move(screen_area.center() - self.rect().center())

    def create_stage(self):
        self.stage = QFrame()
        self.stage.setObjectName("stage")
        panel = QVBoxLayout(self.stage)
        panel.setSpacing(0)
        panel.setContentsMargins(1, 1, 1, 1)
        top = QHBoxLayout()
        top.setContentsMargins(12, 13, 9, 8)
        top.setSpacing(2)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.name_label = QLabel()
        self.name_label.setObjectName("name")
        self.name_label.setWordWrap(True)
        self.category_label = QLabel()
        self.category_label.setObjectName("subtle")
        self.preview = RolePreview()
        self.preview.failed.connect(self.preview_failed)
        self.preview_error = False
        left.addWidget(self.name_label)
        details = QHBoxLayout()
        details.addWidget(self.category_label)
        details.addSpacing(8)
        self.visit_button = button("", self.toggle_visit_block)
        self.visit_button.setObjectName("visit")
        self.visit_button.setCheckable(True)
        self.visit_button.setToolTip("仅影响这位干员的单机随机串门，所有服装共用。右键干员头像也能更改。")
        details.addWidget(self.visit_button)
        details.addStretch()
        left.addLayout(details)
        left.addWidget(self.preview, 1)
        self.default_button = button("设为默认皮肤", self.toggle_default)
        self.default_button.setObjectName("defaultSkin")
        self.default_button.setCheckable(True)
        left.addWidget(self.default_button, 0, Qt.AlignHCenter)
        top.addLayout(left, 1)
        self.outfits = PortraitList(strip=True)
        self.outfits.setAccessibleName("服装列表")
        self.outfits.setToolTip("单击预览服装，双击应用，右键设置默认皮肤")
        top.addWidget(self.outfits)
        panel.addLayout(top, 1)
        summary = QFrame()
        summary.setObjectName("summary")
        footer = QHBoxLayout(summary)
        footer.setContentsMargins(16, 14, 16, 14)
        caption = QVBoxLayout()
        caption.setSpacing(2)
        self.number = QLabel()
        self.number.setObjectName("subtle")
        self.outfit_label = QLabel()
        self.outfit_label.setObjectName("outfit")
        self.outfit_label.setWordWrap(True)
        self.outfit_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        caption.addWidget(self.number)
        caption.addWidget(self.outfit_label)
        footer.addLayout(caption, 1)
        self.apply_button = button("应用", self.apply_selection)
        self.apply_button.setMinimumWidth(90)
        self.apply_button.setObjectName("apply")
        footer.addWidget(self.apply_button)
        panel.addWidget(summary)
        return self.stage

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.configure_width(self.width())

    def configure_width(self, width):
        self.categories.setFixedWidth(95 if width < 1080 else 114)
        self.stage.setFixedWidth(max(240, round(width*.375)))
        self.outfits.setFixedWidth(max(64, min(86, round(width*.074))))
        for control, label in ((self.folder, "资源文件夹"), (self.refresh, "刷新资源")):
            control.setText("" if width < 840 else label)
            control.setToolTip(label)
            control.setAccessibleName(label)
        self.total.setVisible(width >= 750)

    def showEvent(self, event):
        super().showEvent(event)
        self.roles.scrollToItem(self.roles.currentItem(), QAbstractItemView.EnsureVisible)
        self.select_outfit()

    def hideEvent(self, event):
        self.preview.release()
        super().hideEvent(event)

    @Slot()
    def filter_roles(self):
        category = self.categories.currentItem().text()
        text = self.search.text().strip().casefold()
        first = None
        count = 0
        for row in range(self.roles.count()):
            item = self.roles.item(row)
            name = item.text()
            matches = (category == "全部" or CATEGORY_BY_ROLE.get(name, "联动") == category)
            matches = matches and matches_role(name, text)
            item.setHidden(not matches)
            if matches:
                first = first or item
                count += 1
        self.total.setText(f"{count} 位")
        self.roles.fit_cards(count)
        self.empty.setVisible(first is None)
        if first is None:
            self.empty.adjustSize()
            self.empty.move(self.roles.viewport().rect().center()-self.empty.rect().center())
        item = self.roles.currentItem()
        if not item or item.isHidden():
            self.roles.setCurrentItem(first)
        if first:
            self.roles.scrollToItem(self.roles.currentItem(), QAbstractItemView.EnsureVisible)

    def role_menu(self, pos):
        item = self.roles.itemAt(pos)
        if item is None or self.task is not None:
            return
        role = item.text()
        menu = QMenu(self.roles)
        action = menu.addAction(self.visit_blocks.action_text(role))
        if menu.exec(self.roles.viewport().mapToGlobal(pos)) == action:
            self.visit_blocks.toggle(role)
        menu.deleteLater()

    def outfit_menu(self, pos):
        item = self.outfits.itemAt(pos)
        if item is None or self.task is not None or self.outfits.count() < 2:
            return
        self.outfits.setCurrentItem(item)
        menu = QMenu(self.outfits)
        action = menu.addAction(self.default_button.text())
        action.setEnabled(self.default_button.isEnabled())
        if menu.exec(self.outfits.viewport().mapToGlobal(pos)) == action and item is self.outfits.currentItem():
            self.toggle_default()
        menu.deleteLater()

    def describe_outfits(self):
        name = self.roles.currentItem().text()
        for row in range(self.outfits.count()):
            item = self.outfits.item(row)
            preferred = self.defaults.get(name) == item.data(OUTFIT_ID)
            item.setData(DEFAULT_OUTFIT, preferred)
            text = item.text()
            if item.data(PACK_ACTION):
                text += " · 未安装"
            if preferred:
                text += " · 默认皮肤"
            if item.data(Qt.UserRole):
                text += " · 使用中"
            item.setToolTip(text + "（右键设置默认皮肤）" if self.outfits.count() > 1 else text)
            item.setData(Qt.AccessibleDescriptionRole, text)

    def update_default_button(self):
        item = self.outfits.currentItem()
        self.default_button.setVisible(self.outfits.count() > 1)
        preferred = bool(item and item.data(DEFAULT_OUTFIT))
        self.default_button.setChecked(preferred)
        self.default_button.setText("取消默认皮肤" if preferred else "设为默认皮肤")
        self.default_button.setToolTip("取消后沿用上次应用的服装" if preferred else
                                       "下次选择、启动或单机串门时优先使用这套皮肤，不改变当前主控")
        self.default_button.setEnabled(bool(item and not item.data(PACK_ACTION)
                                            and self.task is None and not self.preview_error))

    @Slot()
    def toggle_default(self):
        """只在用户明确指定时保存。单击、键盘浏览和关闭选择器均不会写入。"""
        item = self.outfits.currentItem()
        if not item or not self.default_button.isEnabled():
            return
        role = self.roles.currentItem()
        name, asset = role.text(), item.data(OUTFIT_ID)
        if not selection_available(name, asset):
            self.refresh_packs()
            return
        if item.data(DEFAULT_OUTFIT):
            del self.defaults[name]
        else:
            self.defaults[name] = asset
        self.default_changed.emit(name, self.defaults.get(name))
        role.setData(Qt.DecorationRole, portrait(name, self.defaults.get(name, "")))
        self.describe_outfits()
        self.outfit_label.setToolTip(item.toolTip())
        self.update_default_button()

    @Slot()
    def toggle_visit_block(self):
        item = self.roles.currentItem()
        if item and self.visit_blocks:
            self.visit_blocks.toggle(item.text())

    def update_visit_button(self):
        item = self.roles.currentItem()
        self.visit_button.setVisible(self.visit_blocks is not None and item is not None)
        if item and self.visit_blocks:
            blocked = bool(item.data(LOCAL_VISIT_BLOCKED))
            self.visit_button.setChecked(blocked)
            self.visit_button.setText("解除屏蔽" if blocked else "屏蔽单机串门")
            self.visit_button.setAccessibleName(f"{item.text()} · {self.visit_blocks.action_text(item.text())}")

    @Slot(str, bool)
    def visit_block_changed(self, role, blocked):
        for item in self.roles.findItems(role, Qt.MatchExactly):
            self.describe_role(item, blocked)
            if item == self.roles.currentItem():
                self.update_visit_button()

    def describe_role(self, item, blocked):
        item.setData(LOCAL_VISIT_BLOCKED, blocked)
        status = item.data(Qt.StatusTipRole)
        if blocked:
            status += " · 已屏蔽单机串门"
        item.setToolTip(f"{item.text()} · {status}")
        item.setData(Qt.AccessibleDescriptionRole, f"当前干员 · {status}" if item.data(Qt.UserRole) else status)

    @Slot()
    def select_role(self):
        item = self.roles.currentItem()
        self.update_visit_button()
        self.outfits.blockSignals(True)
        self.outfits.clear()
        if item:
            name = item.text()
            self.name_label.setText(name)
            self.category_label.setText(CATEGORY_BY_ROLE.get(name, "联动"))
            row = 0
            for asset, title in outfit_choices(name, studio=self.studio):
                choice = QListWidgetItem(title, self.outfits)
                choice.setData(OUTFIT_ID, asset)
                choice.setData(Qt.UserRole, (name, asset) == (self.current, self.current_outfit))
                choice.setData(Qt.DecorationRole, portrait(name, asset) if asset or self.defaults.get(name)
                               else item.data(Qt.DecorationRole))
                missing = not outfit_available(name, asset) if asset else bool(item.data(PACK_ACTION))
                choice.setData(PACK_ACTION, "缺少资源" if missing else "")
                if self.selections.get(name) == asset:
                    row = self.outfits.row(choice)
            self.describe_outfits()
            self.outfits.setCurrentRow(row)
            self.outfits.scrollToItem(self.outfits.currentItem(), QAbstractItemView.EnsureVisible)
        self.outfits.blockSignals(False)
        self.select_outfit()

    @Slot()
    def select_outfit(self):
        if self.retry_role or self.preview_error:
            self.preview_error = False
            self.retry_role = None
            self.retry.hide()
            self.show_message("")
        item = self.outfits.currentItem()
        self.update_default_button()
        if item is None:
            self.preview.release()
            self.preview.hide()
            self.apply_button.setEnabled(False)
            for label in (self.name_label, self.category_label, self.number, self.outfit_label):
                label.clear()
            return
        name = self.roles.currentItem().text()
        asset = item.data(OUTFIT_ID)
        self.selections[name] = asset
        ready = selection_available(name, asset)
        index = f"服装  {self.outfits.currentRow()+1} / {self.outfits.count()}"
        self.number.setText(index if ready else f"{index} · 未安装")
        self.outfit_label.setText(item.text())
        self.outfit_label.setToolTip(item.toolTip())
        self.apply_button.setEnabled(self.task is None)
        self.apply_button.setText("应用" if ready else "导入资源" if copied_archive(name) else "下载资源")
        self.preview.show()
        self.preview.setAccessibleName(f"{name} · {item.text()}")
        if self.isVisible():
            self.preview.load(name, asset, item.data(Qt.DecorationRole), ready)

    def preview_failed(self, reason):
        self.preview_error = True
        self.default_button.setEnabled(False)
        self.show_message(f"无法预览这套服装。{reason}")
        self.apply_button.setEnabled(False)

    @Slot()
    def apply_selection(self):
        if self.apply_button.isEnabled():
            self.choose(self.roles.currentItem())

    def choose(self, item):
        """Confirm a selected role, importing or downloading a missing pack."""
        if item is None or self.role is not None or self.task is not None:
            return
        if item != self.roles.currentItem():
            self.roles.setCurrentItem(item)
        if not self.apply_button.isEnabled():
            return
        name = item.text()
        asset = self.selections[name]
        if selection_available(name, asset):
            self.role, self.outfit = name, asset
            self.accept()
        else:
            self.start_task(name, from_disk=copied_archive(name) is not None)

    @Slot()
    def refresh_packs(self, *, initial=False):
        """打开选择器或手动刷新时，离线导入缺少的角色和服装。"""
        if self.task is not None or self.role is not None:
            return
        self._update_pack_list()
        if self.offline.busy:
            self.show_import(0, 0)
        elif not self.offline.scan() and not initial and not self.preview_error:
            self.show_message("资源已刷新，未发现需要导入的干员或宿舍资源包。")

    @Slot(int, int)
    def show_import(self, done, total):
        if self.task or self.role is not None:
            return
        self.set_busy(True)
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(done)
        self.progress_bar.show()
        self.show_message(f"正在安装本地资源  {done}/{total}" if total else "正在检查干员和宿舍资源…")

    @Slot(object)
    def import_complete(self, result):
        if self.task or self.role is not None:
            return
        self.progress_bar.hide()
        self.set_busy(False)
        self._update_pack_list()
        self.show_message(summary(result))
        self.retry_role = next((role for role in ROSTER if any(
            role in error for error in result.failures)), None)
        self.retry.setVisible(self.retry_role is not None)

    def _update_pack_list(self):
        missing = False
        for row in range(self.roles.count()):
            item = self.roles.item(row)
            role = item.text()
            installed = role_available(role)
            action = ""
            status = "已安装"
            if not installed or not all_outfits_available(role, studio=self.studio):
                missing = True
                archive = copied_archive(role)
                if not installed:
                    action = "导入资源" if archive else "下载资源"
                    status = action
                else:
                    status = "部分服装未安装"
            item.setData(PACK_ACTION, action)
            item.setData(Qt.DecorationRole, portrait(role, self.defaults.get(role, "")) if installed
                         else portrait_preview(role))
            item.setData(Qt.StatusTipRole, status)
            self.describe_role(item, self.visit_blocks is not None and self.visit_blocks.is_blocked(role))
        if any(not action_source(key) for key in PERFORMANCES):
            missing = True
        self.download_all.setEnabled(missing and self.task is None)
        self.filter_roles()
        self.select_role()

    @Slot()
    def open_pack_directory(self):
        """打开用户可以放入已打包 ZIP 的目录。"""
        directory = pack_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.show_message(f"无法创建资源文件夹，请检查目录权限：{directory}")
            return
        if sys.platform.startswith("linux"):
            self.show_message(f"资源文件夹：{directory}")
            self.folder_opener = LinuxDirectoryOpener(directory)
            self.folder_opener.completed.connect(self.directory_opened)
            self.folder_opener.launch()
        else:
            self.directory_opened(str(directory), QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))))

    @Slot(str, bool)
    def directory_opened(self, directory, opened):
        linux = sys.platform.startswith("linux")
        if linux and self.sender() is not self.folder_opener:
            return  # The user has already moved on, e.g. to refreshing packs.
        if not opened:
            self.show_message(f"无法打开资源文件夹。可手动打开：{directory}")
            return
        message = "将干员或宿舍 ZIP 原名放在这里即可自动安装，也可点击「刷新资源」。安装完成后可选择删除压缩包。"
        if linux:
            message += f"\n资源文件夹：{directory}"
            # A helper can also exit *after* the user closes the file manager.
            if QApplication.platformName() == "xcb" and monotonic() - self.folder_opener.requested_at < 3:
                self.lower()
        self.show_message(message)

    def show_message(self, message):
        self.folder_opener = None
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def set_busy(self, busy):
        for control in (self.roles, self.categories, self.search, self.outfits, self.apply_button, self.visit_button,
                        self.default_button, self.refresh, self.folder, self.download_all):
            control.setEnabled(not busy)

    def start_task(self, role=None, *, from_disk=False):
        """安装指定干员或在后台依次下载全部缺少的干员。"""
        if self.task is not None or self.role is not None:
            return
        roles = (role,) if role is not None else tuple(
            name for name in ROSTER if not role_available(name) or not all_outfits_available(name, studio=self.studio)
        ) + tuple(key for key in PERFORMANCES if not action_source(key))
        if not roles:
            self._update_pack_list()
            self.show_message("全部干员资源已安装。")
            return
        selected = None if role in PERFORMANCES else role
        self._run_task(RolePackTask(roles, selected=selected, from_disk=from_disk, studio=self.studio,
                                    outfit=self.selections.get(role, "")))

    def _run_task(self, task):
        self.retry_role = None
        self.retry.hide()
        self.task = task
        self.task.role_started.connect(self.show_task_role, Qt.QueuedConnection)
        self.task.progress.connect(self.update_progress, Qt.QueuedConnection)
        self.task.finished.connect(self.finish_task, Qt.QueuedConnection)
        self.set_busy(True)
        self.show_message("正在准备资源包…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        QThreadPool.globalInstance().start(self.task.run)

    @Slot(int, str)
    def show_task_role(self, number, role):
        if self.task is None:
            return
        action = "导入" if self.task.from_disk else "下载"
        progress = f"（{number}/{len(self.task.roles)}）" if self.task.selected is None else ""
        self.show_message(f"正在{action} {role} 的资源包{progress}…")
        self.progress_bar.setRange(0, 0)

    @Slot(int)
    def update_progress(self, percent):
        if self.task is not None:
            self.progress_bar.setRange(0, 0 if percent < 0 else 100)
            if percent >= 0:
                self.progress_bar.setValue(percent)

    @Slot(str, str)
    def finish_task(self, failed_role, error):
        task, self.task = self.task, None
        if task is None:
            return
        self.progress_bar.hide()
        self.set_busy(False)
        self._update_pack_list()
        self.roles.setFocus()
        if not error and task.selected is not None:
            if not self.preview_error:
                self.role, self.outfit = task.selected, task.outfit
                self.accept()
                if task.source:
                    self.offline.offer_cleanup(BundleResult(operators=1, removable=[task.source]))
            return
        if not error:
            self.show_message("全部干员资源已安装。" if not self.download_all.isEnabled() else "资源已安装。")
        elif task.from_disk:
            self.show_message(f"{failed_role} 资源包导入失败。{error}。请重新导入或在线下载。")
            self.retry_role = failed_role
            self.retry.show()
        else:
            self.show_message(f"{failed_role} 资源包下载失败。{error}。"
                              f"请检查 VPN 连接，或前往 QQ 群 {SUPPORT_GROUP} 下载。")

    @Slot()
    def retry_online(self):
        if self.retry_role is not None and self.task is None:
            self.start_task(self.retry_role, from_disk=False)

    @Slot()
    def stop_task(self):
        if not getattr(self, "_disconnected", False):
            self.offline.progress.disconnect(self.show_import)
            self.offline.finished.disconnect(self.import_complete)
            self._disconnected = True
        self.preview.release()
        if self.task is not None:
            self.task.cancelled.set()
            self.task = None
