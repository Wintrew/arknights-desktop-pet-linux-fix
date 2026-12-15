"""The local studio controls and two independent views of its current stage."""
from collections import Counter
from dataclasses import replace
from statistics import median
from time import monotonic

from PySide6.QtCore import QRectF, Qt, QTimer, Signal, QSize
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from deskpet import APP_ICON
from deskpet.animation.outfits import CLOUD_STUDIO, outfit_available, outfit_choices, saved_outfit
from deskpet.animation.portraits import portrait
from deskpet.animation.rig import Rig
from deskpet.animation.role_assets import installed_roles, role_available
from deskpet.animation.roster import ROSTER
from deskpet.animation.wheelchair import LEMUEN, UOFFICIAL
from deskpet.mocap.capture import Camera, MotionCapture
from deskpet.mocap.frame import demo_frame
from deskpet.mocap.outline import OutlineView
from deskpet.mocap.pose import MotionStage
from deskpet.mocap.scene import ACCENTS, BroadcastScene, CHAT_RECT, WIDTH, HEIGHT

OBS_WINDOW = "明日方舟桌宠 · OBS 画面"
HOST = "凯尔希"
DEFAULT_STREAMER = "阿米娅"
CAMERA_LABELS = {"integrated camera": "内置摄像头", "integrated webcam": "内置摄像头",
                 "obs virtual camera": "OBS 虚拟摄像头"}
STYLE = """
QWidget#studio {background: #151e26;}
QLabel, QCheckBox, QPushButton, QComboBox, QSpinBox, QLineEdit, QComboBox QAbstractItemView {
    font-size: 14px; color: #f1f6fa;
}
QWidget#controls {background: #202d38; border-radius: 12px;}
QLabel#muted {color: #b4c5d1; font-size: 13px;}
QLabel#group {color: #87e5da; font-weight: bold;}
QLabel#heading {font-size: 22px; font-weight: bold;}
QPushButton, QComboBox, QSpinBox, QLineEdit {
    min-height: 30px; padding: 1px 9px; border: 1px solid #405361; border-radius: 6px;
    background: #293946;
}
QPushButton:hover, QComboBox:hover {background: #394d5a;}
QLineEdit:focus, QComboBox:focus {border-color: #90eddf;}
QComboBox QAbstractItemView {background: #253541; selection-background-color: #406464;}
QPushButton:checked {color:#90ede3; background:#224846; border-color:#62cdbd;}
QPushButton#camera {background:#80e4d4; color:#17282a; font-weight:bold;}
QPushButton#camera:checked {background:#ffd3d5; color:#591729;}
QPushButton:disabled, QComboBox:disabled, QCheckBox:disabled, QSpinBox:disabled {color:#8194a0;}
"""


def _note(text=""):
    label = QLabel(text, wordWrap=True)
    label.setObjectName("muted")
    label.setTextFormat(Qt.PlainText)
    return label


def _standard_streamer(name):
    """Rank default outfits without loading a rig for every installed role."""
    profile = ROSTER[name]
    # Muelsyse carries a clipboard in one hand. Lemuen has a fixed wheelchair.
    return (len(profile.hand_sides) == 2 and name not in ("缪尔赛思", LEMUEN)
            and not profile.chair_only and not profile.walk_broom)


class Calibration:
    """Use two seconds of consecutive neutral frames. Never store camera images."""

    def __init__(self):
        self.samples = []
        self.neutral = None

    def apply(self, frame):
        if not frame.tracked:
            self.samples.clear()
            return frame
        if self.neutral is None:
            if self.samples and frame.timestamp-self.samples[-1].timestamp > .35:
                self.samples.clear()
            self.samples.append(frame)
            if frame.timestamp-self.samples[0].timestamp < 2.:
                return None
            self.neutral = {field: median(getattr(sample, field) for sample in self.samples)
                            for field in ("tilt", "nod", "lean")}
            self.samples.clear()
        return replace(frame, **{key: getattr(frame, key)-value for key, value in self.neutral.items()})


class View(QWidget):
    """One fixed camera. The only paint input is the rendered character scene."""
    closed = Signal()

    def __init__(self, *, output=False, floating=False):
        flags = Qt.Widget
        if floating:
            flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        elif output:
            flags = Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.CustomizeWindowHint
        super().__init__(None, flags)
        self.scene = None
        self.floating = floating
        self.setAttribute(Qt.WA_QuitOnClose, False)
        if floating:
            self.setWindowTitle("动捕桌面小人")
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setCursor(Qt.OpenHandCursor)
        elif output:
            self.setWindowTitle(OBS_WINDOW)
            self.setWindowIcon(QIcon(str(APP_ICON)))
            self.setFixedSize(WIDTH, HEIGHT)
            self.setCursor(Qt.BlankCursor)
        else:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.setMinimumSize(420, 236)

    def paintEvent(self, event):
        with QPainter(self) as p:
            if self.floating:
                p.setCompositionMode(QPainter.CompositionMode_Source)
                p.fillRect(self.rect(), Qt.transparent)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                if self.scene:
                    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                    self.scene.paint_stage(p, QRectF(self.rect()).adjusted(8, 22, -8, -12))
                return
            p.fillRect(self.rect(), QColor("#0e151c"))
            if self.scene:
                scale = min(self.width()/WIDTH, self.height()/HEIGHT)
                p.translate((self.width()-WIDTH*scale)/2, (self.height()-HEIGHT*scale)/2)
                p.scale(scale, scale)
                self.scene.paint(p)

    def mousePressEvent(self, event):
        if self.floating and event.button() == Qt.LeftButton:
            self.windowHandle().startSystemMove()
        elif self.floating and event.button() == Qt.RightButton:
            self.close()

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


class Studio(QWidget):
    """Controls are deliberately in a different top-level window from the OBS source."""

    def __init__(self, home=None):
        super().__init__()
        self.home = home
        self.setObjectName("studio")
        self.setWindowTitle("明日方舟桌宠 · 动捕直播间")
        self.setWindowIcon(QIcon(str(APP_ICON)))
        self.setStyleSheet(STYLE)
        self.setAttribute(Qt.WA_QuitOnClose, home is None)
        self.scene = None
        self.preview = View()
        self.outline = OutlineView(self.preview)
        self.obs = View(output=True)
        self.floating = View(floating=True)
        self.capture = MotionCapture(self)
        self.capture.frame.connect(self._frame)
        self.capture.error.connect(self._error)
        self.capture.stopped.connect(self._stopped)
        self.capture.cameras.connect(self._cameras)
        self._scanning = False
        self._camera_notice = ""
        self.timer = QTimer(self, interval=33, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.latest = None
        self.last_seen = self.demo_time = 0.
        self.calibration = Calibration()
        self.colours = {}
        self.outfit_defaults = ({UOFFICIAL: CLOUD_STUDIO}
                                if outfit_available(UOFFICIAL, CLOUD_STUDIO) else {})
        self.preferred = {}
        self._layout()
        area = self.screen().availableGeometry().size()
        self.resize(QSize(1150, 690).boundedTo(area - QSize(16, 48)))

    def _layout(self):
        body = QHBoxLayout(self)
        body.setContentsMargins(18, 18, 18, 18)
        body.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(12)
        body.addLayout(left, 1)
        head = QHBoxLayout()
        head.addWidget(QLabel("动捕直播间", objectName="heading"))
        head.addStretch()
        self.demo = QPushButton("动作演示", checkable=True)
        self.demo.toggled.connect(self._demo)
        self.float_button = QPushButton("桌面悬浮", checkable=True)
        self.float_button.toggled.connect(self._float)
        self.floating.closed.connect(lambda: self.float_button.setChecked(False))
        self.obs_button = QPushButton("OBS 画面", checkable=True)
        self.obs_button.toggled.connect(self._output)
        self.obs.closed.connect(lambda: self.obs_button.setChecked(False))
        for button in (self.demo, self.float_button, self.obs_button):
            head.addWidget(button)
        left.addLayout(head)
        left.addWidget(self.preview, 1)
        self.hint = _note()
        self.hint.setMinimumHeight(38)
        left.addWidget(self.hint)
        self.status = _note("摄像头已关闭。动作演示不会使用摄像头。")
        self.status.setMinimumHeight(36)
        tracking = QHBoxLayout()
        tracking.addWidget(self.status, 1)
        self.show_outline = QCheckBox("人体描线", checked=True)
        self.show_outline.setToolTip("启用摄像头时在预览右下角显示人体关键点，点击可放大。仅自己可见。")
        self.show_outline.toggled.connect(self._outline_visible)
        tracking.addWidget(self.show_outline)
        self.compensate = QCheckBox("窄视野补偿", checked=True)
        self.compensate.setToolTip("靠近上沿或左右边缘时放大伸手幅度。手腕短暂出画时延续姿势，手掌回到画面内才能触发互动。")
        self.compensate.toggled.connect(self._style)
        tracking.addWidget(self.compensate)
        left.addLayout(tracking)
        row = QHBoxLayout()
        left.addLayout(row)
        row.addWidget(QLabel("摄像头"))
        self.device = QComboBox()
        self.device.setAccessibleName("选择摄像头")
        self.device.setPlaceholderText("请选择摄像头")
        self.device.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.device.setMinimumWidth(148)
        self.device.currentIndexChanged.connect(self._device_changed)
        row.addWidget(self.device, 1)
        self.device_number = QSpinBox(minimum=0, maximum=15)
        self.device_number.setAccessibleName("摄像头编号，从 0 开始")
        self.device_number.hide()
        row.addWidget(self.device_number)
        self.refresh_devices = QPushButton("刷新")
        self.refresh_devices.setToolTip("重新查找摄像头，不会开启摄像头")
        self.refresh_devices.clicked.connect(self._refresh_devices)
        row.addWidget(self.refresh_devices)
        self.mirror = QCheckBox("镜像", checked=True)
        row.addWidget(self.mirror)
        row.addSpacing(12)
        self.recenter = QPushButton("重新校准", enabled=False)
        self.recenter.clicked.connect(self._calibrate)
        row.addWidget(self.recenter)
        self.camera = QPushButton("启用摄像头", objectName="camera", checkable=True)
        self.camera.toggled.connect(self._camera)
        row.addWidget(self.camera)

        controls = QWidget(objectName="controls")
        controls.setFixedWidth(308)
        body.addWidget(controls)
        side = QVBoxLayout(controls)
        side.setSpacing(10)
        side.setContentsMargins(16, 16, 16, 16)
        side.addWidget(QLabel("出镜设置", objectName="group"))
        self.mode = QComboBox()
        self.mode.addItems(("小人开播", "隔空互动"))
        self.mode.currentIndexChanged.connect(self._mode)
        self.role = QComboBox()
        self.role.setIconSize(QSize(25, 25))
        self.role.currentIndexChanged.connect(self._outfits)
        self.outfit = QComboBox()
        self.outfit.currentIndexChanged.connect(self._load)
        self.role_label = QLabel("主播")
        self.role_label.setBuddy(self.role)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setSpacing(8)
        form.addRow("玩法", self.mode)
        form.addRow(self.role_label, self.role)
        form.addRow("服装", self.outfit)
        side.addLayout(form)
        picker = QPushButton("选择或安装干员…")
        picker.clicked.connect(self._picker)
        side.addWidget(picker)
        self.guide = _note()
        side.addWidget(self.guide)
        side.addSpacing(3)
        side.addWidget(QLabel("画面设置", objectName="group"))
        self.title = QLineEdit(maxLength=40)
        self.caption = QLineEdit(maxLength=24, placeholderText="欢迎来到我的直播间！")
        self.title.textChanged.connect(self._style)
        self.caption.textChanged.connect(self._style)
        self.background = QComboBox()
        for title, key in (("主题直播间", "theme"), ("绿幕", "green"), ("蓝幕", "blue"), ("品红幕", "magenta")):
            self.background.addItem(title, key)
        self.background.currentIndexChanged.connect(self._style)
        fields = QFormLayout()
        fields.setSpacing(8)
        fields.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        fields.addRow("背景", self.background)
        fields.addRow("标题", self.title)
        fields.addRow("气泡", self.caption)
        side.addLayout(fields)
        palette = QHBoxLayout()
        self.swatch = QPushButton("自选主题色")
        self.swatch.clicked.connect(self._colour)
        self.reset = QPushButton("跟随干员")
        self.reset.clicked.connect(self._reset_colour)
        palette.addWidget(self.swatch)
        palette.addWidget(self.reset)
        side.addLayout(palette)
        self.chat = QCheckBox("右栏预留给 OBS 弹幕")
        self.chat.toggled.connect(self._style)
        side.addWidget(self.chat)
        self.chat_hint = _note()
        side.addWidget(self.chat_hint)
        side.addStretch()
        side.addWidget(_note("动捕仅在本机处理，不录制、不访问麦克风。推流和弹幕源由 OBS 管理。"))

    @property
    def paired(self):
        return self.mode.currentIndex() == 1

    def showEvent(self, event):
        super().showEvent(event)
        if self.timer.isActive():
            return
        self._mode()
        self._refresh_devices()
        self.last_tick = monotonic()
        self.timer.start()

    def _mode(self):
        self.role_label.setText("搭档" if self.paired else "主播")
        default = (DEFAULT_STREAMER, "")
        if self.paired:
            default = (self.home.rig.name if self.home else DEFAULT_STREAMER, None)
        self.guide.setText("你扮演凯尔希。任一只手抬到肩高，手指平伸停一下摸头。画面右手竖掌击掌，左右挥手打招呼。"
                           if self.paired else "跟随头、肩和手臂。把任一只手的手腕靠近鼻尖，稍停一下就能闻手腕。")
        self._roles(self.preferred.get(self.paired, default))

    def _roles(self, selection):
        role, outfit = selection
        available = [n for n in installed_roles() if not (self.paired and n == HOST)]
        if not self.paired:
            available.sort(key=_standard_streamer, reverse=True)
        if role not in available:
            role = DEFAULT_STREAMER if DEFAULT_STREAMER in available else next(
                (name for name in available if self.paired or _standard_streamer(name)), "")
            outfit = None if self.paired else ""
        self.role.blockSignals(True)
        self.role.clear()
        for name in available:
            self.role.addItem(QIcon(portrait(name, self.outfit_defaults.get(name, ""))), name)
        self.role.setCurrentIndex(self.role.findText(role))
        self.role.blockSignals(False)
        self._outfits(chosen=outfit)

    def _outfits(self, index=None, *, chosen=None):
        name = self.role.currentText()
        self.outfit.blockSignals(True)
        self.outfit.clear()
        if name:
            if chosen is None:
                chosen = self.outfit_defaults.get(name)
            if chosen is None and self.paired and self.home:
                chosen = (self.home.rig.outfit if self.home.rig.name == name
                          else saved_outfit(self.home.settings, name))
            for key, label in outfit_choices(name, studio=True):
                if outfit_available(name, key):
                    if name == UOFFICIAL:
                        label = f"{label} · 站姿" if key == CLOUD_STUDIO else "原装 · 电竞椅"
                    self.outfit.addItem(label, key)
            self.outfit.setCurrentIndex(max(0, self.outfit.findData(chosen or "")))
        self.outfit.blockSignals(False)
        self.outfit.setEnabled(self.outfit.count() > 1)
        self._load()

    def _picker(self):
        from deskpet.desktop.role_picker import RolePicker
        need_host = self.paired and not role_available(HOST)
        name = HOST if need_host else self.role.currentText() or DEFAULT_STREAMER
        dialog = RolePicker(name, self.screen().availableGeometry(), self, studio=True, defaults=self.outfit_defaults,
                            outfit="" if need_host else self.outfit.currentData() or "")
        dialog.setWindowTitle("选择直播间干员 · 默认皮肤仅用于本次直播间")
        result = dialog.exec()
        self.outfit_defaults = dict(dialog.defaults)
        selected = (self.role.currentText(), self.outfit.currentData())
        if result == QDialog.Accepted and not (self.paired and dialog.role == HOST):
            selected = (dialog.role, dialog.outfit)
        dialog.deleteLater()
        self._roles(selected)

    def _clear(self):
        for view in (self.preview, self.obs, self.floating):
            view.scene = None
            view.update()
        if self.scene:
            for pet in self.scene.stage.pets:
                pet.rig.close()
        self.scene = None

    def _load(self):
        name, outfit = self.role.currentText(), self.outfit.currentData() or ""
        rigs = []
        try:
            if not name:
                raise RuntimeError("请先选择或安装一位出镜干员。")
            if self.paired:
                if not role_available(HOST):
                    raise RuntimeError("隔空互动需要凯尔希，请点击「选择或安装干员」安装。")
                rigs.append(Rig(HOST))
            rigs.append(Rig(name, outfit=outfit))
            stage = MotionStage(*rigs)
            stage.advance(0., None)
            scene = BroadcastScene(stage, name, outfit, paired=self.paired)
        except (OSError, RuntimeError, ValueError) as error:
            for rig in rigs:
                rig.close()
            self._clear()
            self.camera.setChecked(False)
            self.status.setText(str(error))
            for button in (self.demo, self.camera, self.obs_button, self.float_button):
                button.setEnabled(False)
                button.setChecked(False)
            return
        if self.scene:
            scene.elapsed = self.scene.elapsed
        self._clear()
        self.scene = scene
        self.role.setItemIcon(self.role.currentIndex(), QIcon(portrait(name, outfit)))
        self.preferred[self.paired] = (name, outfit)
        self.demo_time = 0.
        for view in (self.preview, self.obs, self.floating):
            view.scene = scene
        self.floating.setFixedSize(545 if self.paired else 316, 288)
        for button in (self.demo, self.camera, self.obs_button, self.float_button):
            button.setEnabled(True)
        self._device_changed()
        self.title.setPlaceholderText(self._title())
        self._style()

    def _title(self):
        name = self.role.currentText()
        return f"凯尔希与{name}" if self.paired else f"{name}的直播间"

    def _colour(self):
        if self.scene:
            c = QColorDialog.getColor(QColor(self.scene.accent), self, "选择干员主题色")
            if c.isValid():
                self.colours[self.scene.role] = c.name()
                self._style()

    def _reset_colour(self):
        if self.scene:
            self.colours.pop(self.scene.role, None)
            self._style()

    def _style(self):
        scene = self.scene
        if not scene:
            return
        scene.stage.edge_compensation = self.compensate.isChecked()
        scene.background = self.background.currentData()
        themed = scene.background == "theme"
        scene.reserve_chat = self.chat.isChecked()
        scene.title = self.title.text().strip() or self._title()
        scene.caption = self.caption.text().strip() if not self.paired else ""
        scene.accent = self.colours.get(scene.role, ACCENTS.get(scene.role, "#5c95c8"))
        self.swatch.setStyleSheet(f"QPushButton {{border-left: 12px solid {scene.accent};}}")
        for control in (self.swatch, self.reset, self.chat, self.title):
            control.setEnabled(themed)
        self.caption.setEnabled(themed and not self.paired)
        x, y, w, h = CHAT_RECT
        self.chat_hint.setText((f"1280 × 720 画布内，弹幕位置 X {x}，Y {y}，尺寸 {w} × {h}。"
                               if scene.reserve_chat else "右栏显示标题、干员和最近动作。主题色跟随主播或互动搭档。")
                               if themed else "在 OBS 中给窗口采集添加「色度键」，选择相同的背景颜色。")
        self._hint()

    def _output(self, show):
        if show:
            self.obs.showNormal()
            self.obs.raise_()
        else:
            self.obs.hide()
        self._hint()

    def _hint(self):
        self.hint.setText(f"OBS 中选择「窗口采集」→「{OBS_WINDOW}」，勾选客户区并关闭捕获光标。请保持输出窗口打开。"
                          if self.obs_button.isChecked() else
                          "「OBS 画面」会打开独立的 16∶9 窗口。预览和输出同步，设置与摄像头原图不会出现在画面里。")

    def _float(self, show):
        if show:
            area = self.screen().availableGeometry()
            self.floating.move(area.center().x()-self.floating.width()//2, area.bottom()-self.floating.height())
            self.floating.setToolTip("拖动调整位置，右键收起")
        self.floating.setVisible(show)

    def _refresh_devices(self):
        self._scanning = True
        self.refresh_devices.setText("查找中…")
        self._device_changed()
        self.capture.list_cameras()

    def _cameras(self, devices, notice):
        previous = self.device.currentData()
        old_names = Counter(d.name for d in (self.device.itemData(i) for i in range(self.device.count()))
                            if isinstance(d, Camera))
        self.device.blockSignals(True)
        self.device.clear()
        counts = Counter(d.name for d in devices)
        seen = Counter()
        selected = -1 if isinstance(previous, Camera) else 0
        for i, device in enumerate(devices):
            seen[device.name] += 1
            suffix = f"（{seen[device.name]}）" if counts[device.name] > 1 else ""
            label = CAMERA_LABELS.get(device.name.casefold())
            title = f"{label}（{device.name}）" if label else device.name
            self.device.addItem(title + suffix, device)
            if isinstance(previous, Camera) and device.name == previous.name:
                # A sole named camera can change index. Never guess between identical names.
                if old_names[device.name] == counts[device.name] and (counts[device.name] == 1 or device == previous):
                    selected = i
        if not devices:
            self.device.addItem("默认摄像头", 0)
        self.device.addItem("手动指定编号", "manual")
        if previous == "manual":
            selected = self.device.count() - 1
        self.device.setCurrentIndex(selected)
        self.device.blockSignals(False)
        self._scanning = False
        self._camera_notice = notice
        self.refresh_devices.setText("刷新")
        self._device_changed()

    def _device_changed(self):
        editable = not self._scanning and not self.camera.isChecked()
        self.device.setEnabled(editable)
        self.device.setToolTip(self.device.currentText())
        self.device_number.setVisible(self.device.currentData() == "manual")
        self.device_number.setEnabled(editable)
        self.refresh_devices.setEnabled(editable)
        self.camera.setEnabled(self.scene is not None and not self._scanning
                               and self.device.currentIndex() >= 0)
        self._idle_status()

    def _idle_status(self):
        if not self.scene or self.camera.isChecked():
            return
        if self.demo.isChecked():
            self.status.setText("正在演示动作，不使用摄像头。")
        elif self._scanning:
            self.status.setText("正在查找摄像头，设备尚未开启。")
        elif self.device.currentIndex() < 0:
            self.status.setText(self._camera_notice or "摄像头列表已变化，请重新选择设备。")
        else:
            self.status.setText(self._camera_notice or "摄像头已关闭。可随时开启「动作演示」。")

    def _demo(self, enabled):
        if enabled:
            self.camera.setChecked(False)
            self.demo_time = 0.
        self._idle_status()

    def _calibrate(self):
        self.latest = None
        self.calibration = Calibration()
        self.status.setText("摄像头开启中。请面向镜头，放松双肩并保持两秒。")

    def _outline_visible(self):
        visible = self.camera.isChecked() and self.show_outline.isChecked()
        if not visible:
            self.outline.setChecked(False)
            self.outline.set_outline(None)
        self.outline.setVisible(visible)

    def _camera(self, enabled):
        self.camera.setText("关闭摄像头" if enabled else "启用摄像头")
        self._outline_visible()
        self._device_changed()
        self.mirror.setEnabled(not enabled)
        self.recenter.setEnabled(enabled)
        if enabled:
            self.demo.setChecked(False)
            self._calibrate()
            device = self.device.currentData()
            self.capture.start(self.device_number.value() if device == "manual" else device,
                               self.mirror.isChecked())
        else:
            self.capture.stop()
            self.latest = None
            self.calibration = Calibration()

    def _error(self, message):
        self.camera.setChecked(False)
        self.status.setText(message)

    def _stopped(self):
        self.camera.setChecked(False)

    def _frame(self, frame):
        if not self.camera.isChecked():
            return
        self.last_seen = monotonic()
        if self.show_outline.isChecked():
            self.outline.set_outline(frame.outline)
        # Calibration, the stage and OBS only need the compact control values.
        self.latest = self.calibration.apply(replace(frame, outline=None))
        if not frame.tracked:
            self.status.setText("摄像头已开启，正在等待人物入镜。")
        elif self.latest is None:
            self.status.setText("正在校准，请放松双肩并保持两秒。")

    def tick(self):
        now = monotonic()
        dt, self.last_tick = now-self.last_tick, now
        if not self.scene:
            return
        frame = None
        if self.demo.isChecked():
            self.demo_time += dt
            frame = demo_frame(self.demo_time, self.paired)
            self.scene.source = "demo"
        elif self.camera.isChecked():
            if now-self.last_seen < .18:
                frame = self.latest
            elif self.latest is not None and self.latest.tracked:
                self.status.setText("摄像头已开启，正在等待新画面。")
            if now-self.last_seen >= .35 and self.outline.landmarks is not None:
                self.outline.set_outline(None)
            self.scene.source = "camera" if frame and frame.tracked else "idle"
        else:
            self.scene.source = "idle"
        self.scene.advance(dt, frame)
        if self.scene.source == "camera":
            stage = self.scene.stage
            if stage.wrist.active:
                self.status.setText("正在闻手腕。移开手腕即可恢复跟随。")
            elif self.paired and stage.pat_detected:
                if stage.contact_confirmed:
                    self.status.setText(f"摸到{self.scene.role}的头了！放下手即可结束。")
                elif stage.action == "pat":
                    self.status.setText(f"{self.scene.role}正在靠近，保持平掌。")
                else:
                    self.status.setText("已识别平掌，停一下就能摸头。")
            elif self.paired and stage.action == "high_five":
                self.status.setText("击掌成功！" if stage.contact_confirmed else "已识别竖掌，向搭档伸手击掌。")
            elif stage.left.estimated or stage.right.estimated:
                self.status.setText("手腕暂时出画，正在补偿手臂姿势。请让手掌回到画面内再做手势。")
            elif self.paired and not (frame.left_view or frame.right_view):
                self.status.setText("请让双肩入镜，以便定位手势。")
            elif self.paired:
                self.status.setText("任一只手抬到肩膀附近，手指平伸并停一下即可摸头。")
            else:
                self.status.setText("摄像头已开启，正在跟随你的动作。")
        for view in (self.preview, self.obs, self.floating):
            if view.isVisible():
                view.update()

    def closeEvent(self, event):
        self.timer.stop()
        self.capture.cancel_listing()
        for button in (self.camera, self.demo, self.obs_button, self.float_button):
            button.setChecked(False)
        self._clear()
        super().closeEvent(event)
