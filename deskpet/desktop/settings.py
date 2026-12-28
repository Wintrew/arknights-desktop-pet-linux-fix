"""Shared, non-modal settings for the pet and the system tray."""
from time import perf_counter

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLineEdit,
    QMenu, QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from deskpet import SUPPORT_GROUP
from deskpet.animation.music import FOOTWORK_MOVES, REAR_MOVES, REFERENCE_MOVES, SOFT_MOVES, STAGE_MOVES
from deskpet.desktop import autostart
from deskpet.desktop.frame_rate import FRAME_RATES
from deskpet.desktop.residents import MAX_RESIDENTS
from deskpet.desktop.screen_edges import EDGE_LABELS
from deskpet.desktop.sprint import SOUND_SETTING
from deskpet.desktop.updates import REPOSITORY_URL, ReleaseChecker
from deskpet.desktop.window_edges import linux_session
from deskpet.network.file_widgets import DIALOG_STYLE, TrustPanel, label


RENDER_QUALITY_OPTIONS = (("标准（2 倍超采样）", "high"), ("性能优先（按屏幕像素）", "performance"))


STYLE = DIALOG_STYLE + """
QDialog, QTabWidget::pane, QScrollArea, QWidget#page {background: #19262d; border: none;}
QTabWidget::tab-bar {alignment: left;}
QTabBar::tab {background: #19262d; color: #adc1c8; padding: 10px 18px;
              border-bottom: 2px solid #344850; font-size: 15px;}
QTabBar::tab:selected {color: #85e7df; border-color: #85e7df; font-weight: bold;}
QTabBar::tab:hover {background: #22343b;}
QLabel#muted {color: #adc1c8;}
QLabel#status, QLabel#section {color: #85e7df;}
QLabel#empty, QListWidget {background: #21323b; border: 1px solid #354951; border-radius: 8px;}
QLabel#empty {color: #adc1c8; padding: 16px;}
QLineEdit, QComboBox {background: #283c45; color: #eff6f8; border: 1px solid #425a64;
                      border-radius: 6px; padding: 6px 10px; font-size: 14px;}
QComboBox::drop-down {border: none; width: 26px;}
QComboBox QAbstractItemView {color: #eff6f8; background: #21323b; selection-background-color: #32565b;}
QComboBox:focus, QLineEdit:focus {border-color: #81e1dc;}
QListWidget {padding: 2px; font-size: 13px;}
QListWidget::item {padding: 5px;}
QListWidget::item:selected {background: #32565b; color: white;}
QListWidget::item:disabled {color: #9db5bb;}
QPushButton {font-size: 14px;}
QPushButton#residents {background: #234449; color: #93eee2; border-color: #4d837f; font-weight: bold;}
QPushButton#residents:hover, QPushButton#residents:focus {background: #2e5459; border-color: #85e7df;}
QPushButton:disabled, QPushButton#accept:disabled, QComboBox:disabled {
    background: #223139; color: #92a2a5; border: 1px solid #3a494d;}
"""


class Switch(QCheckBox):
    """保留复选框的键盘操作和辅助功能，用滑块显示状态。"""

    def __init__(self, checked, callback):
        super().__init__()
        self.setFixedSize(42, 26)
        self.setChecked(checked)
        self.clicked.connect(callback)
        self.setCursor(Qt.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        painter.setPen(QPen(QColor("#eff6f8"), 1) if self.hasFocus() else Qt.NoPen)
        painter.setBrush(QColor("#81e1dc" if self.isChecked() else "#51646c"))
        painter.drawRoundedRect(1, 2, 40, 22, 11, 11)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#16353b" if self.isChecked() else "#eff6f8"))
        painter.drawEllipse(22 if self.isChecked() else 4, 5, 16, 16)
        painter.end()


def row(layout, title, control, detail=None):
    """把标签和说明放在左边，键盘可操作的控件放在右边。"""
    line = QHBoxLayout()
    text = QVBoxLayout()
    text.setSpacing(3)
    caption = label(title, layout.parentWidget(), 15)
    caption.setBuddy(control)
    control.setAccessibleName(title)
    text.addWidget(caption)
    if detail is not None:
        detail.setObjectName("muted")
        text.addWidget(detail)
    line.addLayout(text, 1)
    line.addWidget(control)
    layout.addLayout(line)


def section(layout, title):
    heading = label(title, layout.parentWidget(), 14, True)
    heading.setObjectName("section")
    layout.addWidget(heading)


def display_backend(backend):
    """说明 Linux 桌宠当前使用的显示后端和会话类型。"""
    if backend == "xcb":
        return "XWayland（Wayland 会话）" if linux_session() == "wayland" else "X11"
    if backend == "wayland":
        return "原生 Wayland（窗口位置由合成器决定）"
    return backend


class ChoiceBox(QComboBox):
    """自绘深色下拉箭头，滚动页面时不意外切换选项。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#b2cdd0" if self.isEnabled() else "#657980"), 1.6, Qt.SolidLine, Qt.RoundCap))
        x, y = self.width()-16, self.height()//2
        painter.drawLine(x-4, y-2, x, y+2)
        painter.drawLine(x, y+2, x+4, y-2)
        painter.end()

    def wheelEvent(self, event):
        event.ignore()


def choice(options, value, apply):
    """先显示当前值，避免初始化时写入配置。"""
    box = ChoiceBox()
    box.setMinimumWidth(176)
    for title, data in options:
        box.addItem(title, data)
        if data == value:
            box.setCurrentIndex(box.count()-1)
    box.currentIndexChanged.connect(lambda index: apply(box.itemData(index)))
    return box


class SettingsDialog(QDialog):
    def __init__(self, home, sizes):
        """设置页独立于透明桌宠窗体，切换标签无需重建连接。"""
        super().__init__()
        self.home = home
        self._shown_home = home
        self.desk = home.desktop
        self.updates = self.desk.updates if self.desk else ReleaseChecker(home.settings, self)
        self._fps_sample = (perf_counter(), home.rendered_frame_count)
        self.setWindowTitle("明日方舟桌宠 · 设置")
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs)
        self.general_page(sizes)
        if self.desk:
            self.network_page()
            if getattr(self.desk, "rehearsal", None):
                from .rehearsal import add_page
                add_page(self)
        self.support_page()
        self.tabs.currentChanged.connect(self.refresh)
        self.refresh()
        # Window and action state may change while this non-modal window remains open.
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        screen = QApplication.screenAt(QCursor.pos()) or home.display
        area = screen.availableGeometry()
        self.resize(min(540, area.width()), min(518, area.height()-46))
        self.move(area.center() - self.rect().center())

    def page(self, title):
        """用滚动区兼容低分辨率屏幕、较大字体和多个在线设备。"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 16, 10, 10)
        layout.setSpacing(12)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, title)
        return layout

    def general_page(self, sizes):
        home = self.home
        layout = self.page("常规")

        section(layout, "角色与动作")
        self.role = QPushButton()
        self.role.setMinimumWidth(176)
        self.role.setAutoDefault(False)
        self.role.clicked.connect(self.pick_role)
        row(layout, "切换干员", self.role)
        self.cleanup = QPushButton("清理已安装压缩包")
        self.cleanup.setMinimumWidth(176)
        self.cleanup.setAutoDefault(False)
        self.cleanup.clicked.connect(self.review_archives)
        detail = label("只清理源 ZIP，保留已安装内容和布置。", self, 12)
        detail.setWordWrap(True)
        row(layout, "干员与宿舍资源", self.cleanup, detail)
        self.cleanup.setAccessibleName(self.cleanup.text())
        if self.desk:
            self.resident_picker = None
            self.residents = QPushButton()
            self.residents.setObjectName("residents")
            self.residents.setMinimumWidth(176)
            self.residents.setAutoDefault(False)
            self.residents.clicked.connect(self.pick_residents)
            detail = label("含当前主控。双击桌面上的常驻干员可切换主控。", self, 12)
            detail.setWordWrap(True)
            row(layout, "多人同屏", self.residents, detail)
        options = [(f"{name}（{size}%）", size) for name, size in sizes.items()]
        self.sizes = choice(options, home.size_percent, self.change_size)
        row(layout, "人物大小", self.sizes)
        faces = [("随互动变化", None), ("自然", 0), ("微笑", 1), ("紧张", 2), ("闭眼", 3),
                 ("专注", 8), ("惊讶", 9)]
        self.faces = choice(faces, home.face_override, lambda face: self.home.set_face_override(face))
        row(layout, "表情", self.faces)
        moves = ("自动编舞", *REFERENCE_MOVES, *SOFT_MOVES, *REAR_MOVES, *STAGE_MOVES,
                 *FOOTWORK_MOVES, "应援跳", "交替挥手", "轻轻摇头", "点步摆臂", "乐句转身")
        self.moves = choice(((name, name) for name in moves), home.dance_choice,
                            lambda value: setattr(self.home, "dance_choice", value))
        row(layout, "舞步", self.moves)
        self.sprint_sound = Switch(home.settings.value(SOUND_SETTING, True, type=bool),
                                   lambda enabled: self.home.settings.setValue(SOUND_SETTING, enabled))
        row(layout, "水灯心冲刺音效", self.sprint_sound, label("关闭后仍显示残影和音爆波纹", self, 12))
        if self.desk:
            from deskpet.desktop.local_social import TITLES, TRIALS

            director = self.desk.social
            section(layout, "干员自主互动")
            self.local_social = Switch(director.local_enabled, director.set_local_enabled)
            self.local_social.clicked.connect(self.refresh)
            detail = label("离线运行，不用密钥。熟悉后更常结伴，关系保留到本次退出。", self, 12)
            detail.setWordWrap(True)
            row(layout, "本地互动", self.local_social, detail)
            self.try_social = QPushButton("试演互动")
            self.try_social.setMinimumWidth(176)
            self.try_social.setAutoDefault(False)
            menu = QMenu(self.try_social)
            for op in TRIALS:
                menu.addAction(TITLES[op], lambda checked=False, op=op: self.try_encounter(op))
            self.try_social.setMenu(menu)
            self.local_status = label("", self, 12)
            self.local_status.setWordWrap(True)
            row(layout, "互动动态", self.try_social, self.local_status)
            self.try_social.setAccessibleName("试演互动")
            self.social = Switch(director.enabled, director.set_enabled)
            self.social.clicked.connect(self.refresh)
            self.social_status = label(director.status, self, 12)
            self.social_status.setWordWrap(True)
            row(layout, "千问互动", self.social, self.social_status)
            detail = label("两种模式只能选一种。开启千问会向阿里云发送相遇干员的角色卡、相对站位和可选动作，使用本机的 API 额度。", self, 12)
            detail.setWordWrap(True)
            detail.setObjectName("muted")
            layout.addWidget(detail)
        layout.addSpacing(4)
        section(layout, "显示与运行")
        self.opacity = choice(((f"{value}% 不透明", value) for value in range(100, 19, -10)),
                              home.opacity_percent, lambda value: self.home.set_character_opacity(value))
        row(layout, "人物透明度", self.opacity)
        self.head_labels = Switch(home.show_head_labels, lambda enabled: self.home.set_show_head_labels(enabled))
        detail = label("关闭后隐藏名字。蓝色箭头代表自己，绿色代表好友，单机访客无箭头。", self, 12)
        detail.setWordWrap(True)
        row(layout, "显示头部标签", self.head_labels, detail)
        if self.desk:
            self.fullscreen = Switch(self.desk.show_in_fullscreen, self.desk.set_show_in_fullscreen)
            detail = label("关闭后，其他应用全屏时隐藏该屏幕上的干员和道具，退出全屏后恢复。", self, 12)
            detail.setWordWrap(True)
            row(layout, "全屏时显示桌宠", self.fullscreen, detail)
        self.passthrough = Switch(home.mouse_passthrough, lambda enabled: self.home.set_mouse_passthrough(enabled))
        row(layout, "鼠标穿透", self.passthrough, label("隐藏媒体控制，从菜单栏或托盘恢复", self, 12))
        self.fps = choice(((f"{rate} FPS", rate) for rate in FRAME_RATES), home.frame_rate, self.change_frame_rate)
        self.actual_fps = label("本机实时帧率采样中…", self, 12)
        self.actual_fps.setToolTip("每秒更新本机角色的实际绘制帧率。帧率上限也适用于所有访客。")
        row(layout, "最高渲染帧率", self.fps, self.actual_fps)
        self.quality = choice(RENDER_QUALITY_OPTIONS,
                              home.settings.value("renderQuality", "high", type=str), self.change_quality)
        detail = label("性能优先按屏幕物理像素渲染，多人同屏时更省 CPU；标准保留超采样，移动更细腻。", self, 12)
        detail.setWordWrap(True)
        row(layout, "渲染质量", self.quality, detail)
        if QApplication.platformName() == "windows":
            from deskpet.desktop.windows_performance import GPU_SETTING, render_adapters

            options = [("系统默认", "")]
            options.extend((f"{gpu.name}（适配器 {gpu.index}）", gpu.key) for gpu in render_adapters())
            saved = home.settings.value(GPU_SETTING, "", type=str)
            if saved and all(key != saved for _, key in options):
                options.append(("已保存的 GPU 当前不可用", saved))
            self.gpu = choice(options, saved, lambda key: self.home.settings.setValue(GPU_SETTING, key))
            self.gpu.setMaximumWidth(310)
            self.gpu_status = label("重启桌宠后生效", self, 12)
            self.gpu_status.setWordWrap(True)
            row(layout, "渲染 GPU", self.gpu, self.gpu_status)
        self.seating = Switch(home.window_seating_enabled, lambda enabled: self.home.set_window_seating_enabled(enabled))
        row(layout, "允许坐上窗沿", self.seating)
        self.gravity = choice(EDGE_LABELS, home.gravity_direction, lambda value: self.home.set_gravity_direction(value))
        row(layout, "重力方向", self.gravity)
        self.orbit = Switch(home.orbit_enabled, lambda enabled: self.home.set_orbit_enabled(enabled))
        self.orbit_detail = label("", self, 12)
        self.orbit_detail.setWordWrap(True)
        row(layout, "环绕模式", self.orbit, self.orbit_detail)
        if self.desk:
            self.pet_limit = choice(((f"{limit} 人", limit) for limit in self.desk.PET_LIMITS),
                                    self.desk.desktop_pet_limit, self.desk.set_desktop_pet_limit)
            row(layout, "桌面人数上限", self.pet_limit, label("局域网来访和送件优先，单机访客会让位", self, 12))
            self.visits = Switch(self.desk.local_visit_timer.isActive(), self.desk.set_local_visits)
            row(layout, "单机随机串门", self.visits, label("在「切换干员」里右键头像可屏蔽或解除屏蔽", self, 12))
        self.startup = Switch(False, self.set_startup)
        try:
            self.startup.setChecked(autostart.is_enabled())
        except (OSError, ValueError) as error:
            self.startup.setEnabled(False)
            self.startup.setToolTip(str(error))
        row(layout, "开机启动" if self.startup.isEnabled() else "开机启动（无法读取）", self.startup)
        layout.addStretch()

    def try_encounter(self, op):
        self.desk.social.local.request_trial(op)
        self.refresh()

    def change_size(self, value):
        """在同一帧应用本机和所有桌面访客的体型。"""
        if self.desk is not None:
            self.desk.set_character_size(value)
        else:
            self.home.interactionStarted.emit()
            self.home.set_character_size(value)

    def change_frame_rate(self, rate):
        self.home.set_frame_rate(rate)
        self._fps_sample = (perf_counter(), self.home.rendered_frame_count)
        self.actual_fps.setText("本机实时帧率采样中…")

    def change_quality(self, quality):
        """切换渲染质量；没有桌面管理器时只更新本机角色。"""
        if self.desk is not None:
            self.desk.set_render_quality(quality)
        else:
            from deskpet.animation.rig import set_render_quality

            if set_render_quality(quality):
                self.home.settings.setValue("renderQuality", quality)
                self.home.redraw()

    def refresh_frame_rate(self):
        now, count = perf_counter(), self.home.rendered_frame_count
        if not self.home.isVisible() or self.home.isMinimized():
            self.actual_fps.setText("本机角色暂未显示")
            self._fps_sample = (now, count)
            return
        started, previous = self._fps_sample
        elapsed = now-started
        if elapsed >= .8:
            self.actual_fps.setText(f"本机实时 {(count-previous)/elapsed:.0f} FPS")
            self._fps_sample = (now, count)

    def pick_role(self):
        """选择器关闭后立即显示新角色。"""
        if self.home.pointer_locked():
            return
        self.home.interactionStarted.emit()
        self.home.show_role_picker()
        if self.home.role_picker:
            self.home.role_picker.finished.connect(self.refresh)

    def review_archives(self):
        from deskpet.desktop.archive_cleanup import ArchiveCleanup
        from deskpet.desktop.resource_import import imports

        queue = imports()
        if queue.busy or queue.cleaning or queue.prompt is not None:
            QMessageBox.information(self, "资源正在使用", "请等待当前安装或清理完成后重试。")
            return
        self.archive_dialog = ArchiveCleanup(self, queue)
        self.archive_dialog.show()

    def pick_residents(self):
        """编辑当前主控之外的常驻名单，应用后立即更新人数。"""
        from deskpet.desktop.resident_picker import ResidentPicker

        if self.resident_picker is not None:
            self.resident_picker.showNormal()
            self.resident_picker.raise_()
            self.resident_picker.activateWindow()
            return
        self.home.interactionStarted.emit()
        self.resident_picker = ResidentPicker(self.desk, self)
        self.resident_picker.setAttribute(Qt.WA_DeleteOnClose)
        self.resident_picker.finished.connect(self.residents_finished)
        self.resident_picker.show()

    def residents_finished(self):
        self.resident_picker = None
        self.refresh()

    def set_startup(self, enabled):
        """系统拒绝更改时恢复开关状态。"""
        try:
            autostart.set_enabled(enabled)
        except (OSError, ValueError) as error:
            self.startup.setChecked(not enabled)
            QMessageBox.warning(self, "无法更改开机启动", str(error))

    def network_page(self):
        layout = self.page("局域网与互信")
        self.direct = QPushButton("打开直连")
        self.direct.setAutoDefault(False)
        self.direct.clicked.connect(self.show_direct)
        row(layout, "IPv6 直连（实验）", self.direct, label("跨网络发送消息和文件，无需开启局域网穿屏", self, 12))
        self.network = Switch(bool(self.desk.net.identity), self.toggle_network)
        self.discovered = label("", self, 12)
        row(layout, "开启局域网穿屏", self.network, self.discovered)
        self.name = QLineEdit(self.desk.net.name)
        self.name.setPlaceholderText("最多 32 个字符")
        self.name.setMaxLength(32)
        self.name.setMinimumWidth(220)
        self.name.editingFinished.connect(self.save_name)
        self.finished.connect(self.save_name)
        row(layout, "我的名字", self.name)
        files = self.desk.files
        self.trust = TrustPanel(files.trust, self.desk.net, files.pairing)
        self.trust.changed.connect(files.check_authorizations)
        layout.addWidget(self.trust)
        layout.addStretch()

    def show_direct(self):
        """直连会话归桌面所有，关闭或重开设置不影响传输。"""
        from deskpet.network.direct_ui import DirectDialog

        desk = self.desk
        dialog = getattr(desk, "direct_dialog", None)
        if dialog is None:
            desk.direct_dialog = dialog = DirectDialog()
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            dialog.finished.connect(lambda: setattr(desk, "direct_dialog", None))
            self.home.destroyed.connect(dialog.close)
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def support_page(self):
        layout = self.page("帮助与支持")
        self.copy_group = QPushButton("复制群号")
        self.copy_group.clicked.connect(self.copy_support_group)
        row(layout, f"QQ 群 {SUPPORT_GROUP}", self.copy_group, label("Rhine桌宠开发计划 · 使用帮助与反馈", self, 12))
        self.repository = QPushButton("打开 GitHub")
        self.repository.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPOSITORY_URL)))
        row(layout, "项目代码仓库", self.repository)

        layout.addSpacing(8)
        section(layout, "版本更新")
        if not self.updates.managed:
            self.auto_update = Switch(self.updates.automatic, self.updates.set_automatic)
            row(layout, "自动检查更新", self.auto_update, label("启动后查询正式版，运行期间每天复查", self, 12))
        self.check_update = QPushButton("检查更新")
        self.check_update.clicked.connect(lambda: self.updates.check())
        self.update_status = label("", self, 12)
        self.update_status.setWordWrap(True)
        row(layout, f"当前版本 {self.updates.version or '未知'}", self.check_update, self.update_status)
        backend = QApplication.platformName()
        if backend in ("xcb", "wayland"):
            row(layout, "显示后端", label(display_backend(backend), self, 12))
        self.open_release = QPushButton()
        self.open_release.clicked.connect(self.updates.open_release)
        row(layout, "GitHub 发布页", self.open_release)
        layout.addStretch()
        self.updates.changed.connect(self.refresh_update)
        self.refresh_update()

    def copy_support_group(self):
        QApplication.clipboard().setText(SUPPORT_GROUP)
        self.copy_group.setText("已复制")
        QTimer.singleShot(1500, self.copy_group, lambda: self.copy_group.setText("复制群号"))

    def refresh_update(self):
        self.update_status.setText(self.updates.status)
        self.check_update.setEnabled(not self.updates.checking)
        tag = self.updates.release_tag
        self.open_release.setText(f"查看 {tag}" if tag else "打开发布页")

    def save_name(self):
        if self.name.text() != self.desk.net.name:
            self.desk.set_name(self.name.text())
            self.name.setText(self.desk.net.name)

    def toggle_network(self, enabled):
        self.desk.set_enabled(enabled)
        self.refresh()

    def show_network(self):
        if not self.desk:
            return
        if self.tabs.currentIndex() == 1:
            self.refresh()
        else:
            self.tabs.setCurrentIndex(1)

    def refresh(self):
        """刷新实际帧率和当前页面，保留正在输入的名字。"""
        if self.home is not self._shown_home:
            self._shown_home = self.home
            self._fps_sample = (perf_counter(), self.home.rendered_frame_count)
            for box, value in ((self.faces, self.home.face_override), (self.moves, self.home.dance_choice),
                               (self.sizes, self.home.size_percent), (self.opacity, self.home.opacity_percent),
                               (self.gravity, self.home.gravity_direction), (self.fps, self.home.frame_rate),
                               (self.quality, self.home.settings.value("renderQuality", "high", type=str))):
                with QSignalBlocker(box):
                    box.setCurrentIndex(box.findData(value))
            self.head_labels.setChecked(self.home.show_head_labels)
            self.seating.setChecked(self.home.window_seating_enabled)
            self.orbit.setChecked(self.home.orbit_enabled)
        self.refresh_frame_rate()
        if hasattr(self, "gpu_status"):
            display = self.home.gpu_display
            if display and display.available and display.adapter:
                status = f"当前使用 {display.adapter}。更改后重启桌宠。"
            elif display and not display.available:
                status = "当前使用软件渲染。更改后重启桌宠。"
            else:
                status = "更改后重启桌宠。"
            self.gpu_status.setText(status)
        if self.tabs.currentIndex() == 0:
            locked = getattr(self.home, "band_grounded", False)
            with QSignalBlocker(self.gravity):
                self.gravity.setCurrentIndex(self.gravity.findData(self.home.gravity_direction))
            self.orbit.setChecked(self.home.orbit_enabled)
            self.gravity.setEnabled(not locked)
            self.orbit.setEnabled(not locked)
            self.orbit_detail.setText("桌面乐队演出时固定向下，暂时关闭环绕" if locked else
                                      "沿屏幕四边行走，抵达外侧边缘时可触发局域网串门")
            if self.desk:
                director = self.desk.social
                self.social.setChecked(director.enabled)
                self.social_status.setText(director.status)
                self.local_social.setChecked(director.local_enabled)
                self.try_social.setEnabled(director.local_enabled)
                self.local_status.setText(director.local.status)
                residents = self.desk.resident_roles
                self.residents.setText(f"常驻干员 {len(residents)}/{MAX_RESIDENTS}")
                self.residents.setAccessibleName(self.residents.text())
                self.residents.setToolTip("、".join(residents))
            self.passthrough.setChecked(self.home.mouse_passthrough)
            self.role.setText(self.home.rig.name + "…")
            self.role.setEnabled(self.home.can_switch_role and not self.home.pointer_locked())
            self.sizes.setEnabled(self.home.descent is None and not self.home.pointer_locked())
        elif self.desk and self.tabs.currentIndex() == 1:
            net = self.desk.net
            self.network.setChecked(bool(net.identity))
            self.discovered.setText(f"已发现 {len(net.destinations())} 台电脑" if net.identity else "已关闭")
            self.trust.refresh()
        elif hasattr(self, "band_tab") and self.tabs.currentIndex() == self.band_tab:
            self.refresh_rehearsal()
