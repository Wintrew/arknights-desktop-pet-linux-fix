"""Dormitory catalogue, per-theme installation and a mouse-operated layout editor."""
from pathlib import Path
import sys
from threading import Event
from time import monotonic

from PySide6.QtCore import QObject, QRectF, QSignalBlocker, QSize, Qt, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QBoxLayout, QButtonGroup, QComboBox, QDialog, QFileDialog,
    QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
    QMessageBox, QProgressBar, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from deskpet import resource_bundles as bundles
from deskpet.animation import role_assets
from deskpet.desktop.resource_import import imports, summary
from deskpet.desktop.role_cards import icon
from deskpet.network.file_widgets import ACCENT, DIALOG_STYLE, INK, MUTED, font_px
from . import scene, store
from .toolbar import bind_history


STYLE = DIALOG_STYLE + """
QLabel, QPushButton, QLineEdit, QComboBox, QListWidget {font-size: 13px;}
QLabel#heading {font-size: 21px; font-weight: bold;}
QLabel#title {font-size: 18px; font-weight: bold;}
QLabel#muted {color: #adc1c8;}
QLabel#notice {color: #94e4dd;}
QLineEdit, QComboBox {background: #23353f; color: #eff6f8; border: 1px solid #405861;
                     border-radius: 6px; padding: 5px 7px;}
QComboBox QAbstractItemView {color: #eff6f8; background: #21323b; selection-background-color: #32565b;}
QComboBox:focus, QLineEdit:focus {border-color: #81e1dc;}
QPushButton {padding: 6px 10px;}
QPushButton#tab {border: 1px solid transparent; padding: 5px; color: #c1d1da;}
QPushButton#tab:checked {color: #97eee7; background: #20474a; border-color: #4a8e8a;}
QPushButton:disabled, QPushButton#accept:disabled, QComboBox:disabled {
    background: #223139; color: #86999f; border: 1px solid #35464d;}
QFrame#stage {border-radius: 10px; border: 1px solid #374d59;
    background: qradialgradient(cx:.48, cy:.46, radius:.8, fx:.48, fy:.46,
    stop:0 #46596a, stop:.65 #2c3e4c, stop:1 #23333e);}
QProgressBar {border: none; background: #314653;}
QProgressBar::chunk {background: #81e1dc;}
QScrollBar:horizontal {background: transparent; height: 6px;}
QScrollBar::handle:horizontal {background: #4d646b; border-radius: 3px; min-width: 22px;}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {width: 0;}
"""


def _button(text, callback, style=""):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setObjectName(style)
    b.clicked.connect(callback)
    return b


def _label(style="muted"):
    label = QLabel()
    label.setObjectName(style)
    label.setTextFormat(Qt.PlainText)
    label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return label


def _combo(description):
    box = QComboBox()
    box.setAccessibleName(description)
    box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    box.setMinimumWidth(65)
    return box


def _size(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def save_named(parent, layout, initial_name):
    """Both the library and the desktop editor keep named saves separate from Apply."""
    scene.validate_placement(layout)
    name, ok = QInputDialog.getText(parent, "保存方案", "方案名称", text=initial_name)
    name = name.strip()
    if not ok:
        return None
    if name in store.layouts() and QMessageBox.question(
            parent, "保存方案", "同名方案已存在，确认覆盖？", defaultButton=QMessageBox.No) != QMessageBox.Yes:
        return None
    store.save_layout(name, layout)
    return name


class ThemeCard(QStyledItemDelegate):
    """Read the bundled thumbnail only for rows that actually become visible."""

    def sizeHint(self, option, index):
        return QSize(254, 71)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        box = option.rect.adjusted(1, 3, -4, -3)
        active = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        painter.setPen(QPen(ACCENT if active else QColor("#35464c"), 1))
        painter.setBrush(QColor("#26494e" if active else "#2b404b" if hover else "#21313a"))
        painter.drawRoundedRect(QRectF(box), 8, 8)
        theme, _ = index.data(Qt.UserRole)
        image = index.data(Qt.DecorationRole) or QPixmap(str(store.preview_path(theme)))
        width = min(110, box.width() * .40)
        if not image.isNull():
            height = width * image.height() / image.width()
            target = QRectF(box.left()+8, box.center().y()-height/2, width, height)
            painter.drawPixmap(target, image, QRectF(image.rect()))
        text = box.adjusted(int(width)+16, 10, -8, -10)
        for data, size, color, align in (
                (index.data(), 13, INK, Qt.AlignTop),
                (index.data(Qt.AccessibleDescriptionRole), 12, ACCENT if active else MUTED, Qt.AlignBottom)):
            painter.setFont(font_px(option.font, size, size == 13))
            painter.setPen(color)
            painter.drawText(text, align, painter.fontMetrics().elidedText(data, Qt.ElideRight, text.width()))
        painter.restore()


class RoomView(QFrame):
    """All picking and displacement is relative to the rendered image, excluding letterboxing."""

    picked = Signal(int)
    dragged = Signal(float, float, bool)

    def __init__(self):
        super().__init__()
        self.setObjectName("stage")
        self.setAccessibleName("宿舍预览，按住家具拖动调整位置")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setMinimumHeight(110)
        self.image = QImage()
        self.frame = self.press = None
        self.index = -1

    def image_rect(self):
        size = self.image.size().scaled(self.width()-12, self.height()-12, Qt.KeepAspectRatio)
        return QRectF((self.width()-size.width())/2, (self.height()-size.height())/2,
                      size.width(), size.height())

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.image.isNull():
            return
        target = self.image_rect()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        painter.drawImage(target, self.image)
        if self.frame is not None:
            scene.paint_selection(painter, self.frame, self.index, target)
        painter.end()

    def hit(self, point):
        if self.frame is not None:
            rect = self.image_rect()
            if rect.contains(point):
                x = int((point.x()-rect.left())*self.image.width()/rect.width())
                y = int((point.y()-rect.top())*self.image.height()/rect.height())
                if self.image.valid(x, y):
                    return self.frame.pick(x, y)
        return -1

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.frame is not None:
            index = self.hit(event.position())
            self.picked.emit(index)
            if index >= 0:
                # Freeze the projection at press time. A resize or status message
                # must not turn a blocked drag into a different drop on release.
                self.press = event.globalPosition(), self.image_rect().width()
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.press is None:
            self.setCursor(Qt.OpenHandCursor if self.hit(event.position()) >= 0 else Qt.ArrowCursor)
        elif event.buttons() & Qt.LeftButton:
            self.drag(event.globalPosition(), False)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.press is not None:
            self.drag(event.globalPosition(), True)
            self.press = None
            self.unsetCursor()

    def drag(self, point, finished):
        start, width = self.press
        delta = (point-start)*(self.image.width()/width)
        self.dragged.emit(delta.x(), delta.y(), finished)


class InstallJob(QObject):
    progress = Signal(int, int)
    done = Signal(str, str)

    def __init__(self, themes, source):
        super().__init__()
        self.themes, self.source = tuple(themes), source
        self.archive = None
        self.cancelled = Event()

    def run(self):
        try:
            ids = [store.identify(self.source)] if self.source else self.themes
            if self.source:
                try:
                    self.archive = bundles.Archive.capture(self.source)
                except (OSError, ValueError):
                    pass  # An installed resource or link is never a cleanup candidate.
            for i, theme in enumerate(ids):
                if self.cancelled.is_set():
                    break
                self.progress.emit(i, 0)
                store.install(theme, self.source, cancelled=self.cancelled.is_set,
                              progress=lambda n, total: self.progress.emit(i, 100*n//total if total else 0))
            if self.archive and not self.cancelled.is_set():
                bundles.remember_external_archives([self.archive])
        except (store.RoomError, OSError) as error:
            self.done.emit("", str(error))
        else:
            self.done.emit(ids[0], "")


class RoomDialog(QDialog):
    """An edit session keeps its own undo history. Apply and named saves are independent."""

    def __init__(self, parent=None):
        # On X11/XWayland, a transient of the pinned pet can cover the file manager.
        linux = sys.platform.startswith("linux")
        detached = linux and parent is not None and bool(parent.windowFlags() & Qt.WindowStaysOnTopHint)
        super().__init__(None if detached else parent)
        if detached:
            self.setWindowIcon(parent.windowIcon())
            parent.destroyed.connect(self.reject)
        self.setWindowTitle("明日方舟桌宠 · 基建宿舍")
        self.setModal(True)
        self.setStyleSheet(STYLE)
        self.catalog = store.catalog()
        self.offline = imports()
        self.saved = store.layouts()
        self.active = store.selected()
        self.edit_on_desktop = False
        self.installed = {key for key in self.catalog if store.installed(key)}
        self.theme = self.name = self.task = self.requested = None
        self.draft = self.initial = self.drag_preview = None
        self.undo_stack = []
        self.redo_stack = []
        self.missing = []
        self.inventory = {}
        self.thumbnails = {}
        self.resize_timer = QTimer(self)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.timeout.connect(self.resize_frame)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("基建宿舍")
        title.setObjectName("heading")
        header.addWidget(title)
        self.active_label = _label("notice")
        if self.active:
            current = self.catalog[self.active["theme"]]["name"]
            self.active_label.setToolTip("使用中  ·  " + next((n for n, s in self.saved.items()
                                                          if s == self.active), current))
        header.addWidget(self.active_label, 1)
        self.folder = _button("资源文件夹", self.open_pack_directory)
        self.folder.setIcon(icon("目录"))
        self.reload = _button("刷新资源", self.scan_packs)
        self.reload.setIcon(icon("刷新"))
        header.addWidget(self.folder)
        header.addWidget(self.reload)
        self.load_zip = _button("导入 ZIP", self.import_pack)
        header.addWidget(self.load_zip)
        self.off = _button("关闭宿舍", self.disable_room)
        self.off.setVisible(self.active is not None)
        header.addWidget(self.off)
        layout.addLayout(header)
        self.body = QBoxLayout(QBoxLayout.LeftToRight)
        self.body.setSpacing(12)
        self.body.addWidget(self.make_library())
        self.body.addWidget(self.make_editor(), 1)
        layout.addLayout(self.body, 1)
        bottom = QHBoxLayout()
        self.message = _label()
        self.message.setWordWrap(True)
        self.opener = None
        if linux:
            self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bottom.addWidget(self.message, 1)
        self.cancel = _button("取消安装", self.stop_install)
        self.cancel.hide()
        bottom.addWidget(self.cancel)
        self.save_button = _button("保存方案…", self.save)
        bottom.addWidget(self.save_button)
        self.desktop_button = _button("直接布置", self.apply_and_edit, "accept")
        self.desktop_button.setToolTip("应用此布置，直接在桌面上拖动家具")
        bottom.addWidget(self.desktop_button)
        self.apply_button = _button("应用宿舍", self.apply)
        bottom.addWidget(self.apply_button)
        layout.addLayout(bottom)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.finished.connect(self.stop_install)
        QApplication.instance().aboutToQuit.connect(self.stop_install)
        area = (parent or self).screen().availableGeometry()
        width = min(1190, area.width()-32)
        self.fit(width)
        self.resize(width, min(680, area.height()-60))
        self.move(area.center()-self.rect().center())
        if self.active:
            name = next((n for n, s in self.saved.items() if s == self.active), None)
            self.open_layout(self.active["theme"], name, self.active)
            self.focus_entry()
        else:
            self.filter_entries()
        self.search.setFocus()
        self.offline.progress.connect(self.offline_progress)
        self.offline.finished.connect(self.offline_complete)
        if self.offline.busy:
            self.offline_progress(0, 0)

    def make_library(self):
        self.library = QWidget()
        panel = QVBoxLayout(self.library)
        panel.setContentsMargins(0, 0, 0, 0)
        tabs = QHBoxLayout()
        tabs.setSpacing(3)
        self.tabs = QButtonGroup(self)
        for i, title in enumerate(("预设", "已下载", "我的方案")):
            tab = _button(title, self.filter_entries, "tab")
            tab.setCheckable(True)
            self.tabs.addButton(tab, i)
            tab.setChecked(i == 0)
            tabs.addWidget(tab, 1)
        panel.addLayout(tabs)
        self.search = QLineEdit()
        self.search.addAction(icon("搜索"), QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(f"搜索 {len(self.catalog)} 套预设")
        self.search.setAccessibleName("搜索主题或方案")
        self.search.textChanged.connect(self.filter_entries)
        self.search.returnPressed.connect(lambda: self.entries.setCurrentRow(0))
        panel.addWidget(self.search)
        self.entries = QListWidget()
        self.entries.setAccessibleName("宿舍列表")
        self.entries.setMouseTracking(True)
        self.entries.setUniformItemSizes(True)
        self.entries.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.entries.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.entries.setItemDelegate(ThemeCard(self.entries))
        self.entries.currentItemChanged.connect(self.choose)
        panel.addWidget(self.entries, 1)
        self.empty = QLabel(self.entries.viewport())
        self.empty.setObjectName("muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        QVBoxLayout(self.entries.viewport()).addWidget(self.empty)
        return self.library

    def make_editor(self):
        right = QWidget()
        panel = QVBoxLayout(right)
        panel.setContentsMargins(0, 0, 0, 0)
        self.title = _label("title")
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        self.delete_button = _button("删除方案", self.delete)
        head.addWidget(self.delete_button)
        self.undo_button = _button("撤销", self.undo)
        head.addWidget(self.undo_button)
        self.redo_button = _button("恢复", self.redo)
        head.addWidget(self.redo_button)
        bind_history(self.undo_button, self.redo_button)
        self.reset = _button("恢复预设", self.restore)
        head.addWidget(self.reset)
        panel.addLayout(head)
        self.detail = _label()
        panel.addWidget(self.detail)
        self.view = RoomView()
        self.view.picked.connect(self.pick)
        self.view.dragged.connect(self.drag)
        panel.addWidget(self.view, 1)
        self.tools = QWidget()
        actions = QVBoxLayout(self.tools)
        actions.setContentsMargins(0, 0, 0, 0)
        selected = QHBoxLayout()
        selected.addWidget(QLabel("已摆放"))
        self.placed = _combo("选择已摆放的家具")
        self.placed.setPlaceholderText("在画面中点选或拖动家具")
        self.placed.currentIndexChanged.connect(self.pick)
        selected.addWidget(self.placed, 1)
        self.turn = _button("旋转", lambda: self.edit(scene.rotate, self.view.index))
        self.remove = _button("移除", self.take_out)
        selected.addWidget(self.turn)
        selected.addWidget(self.remove)
        actions.addLayout(selected)
        collection = QHBoxLayout()
        collection.addWidget(QLabel("家具库"))
        self.sources = _combo("已下载的同尺寸主题")
        self.sources.currentIndexChanged.connect(self.populate_inventory)
        self.available = _combo("可添加的家具")
        self.available.currentIndexChanged.connect(self.update_add)
        self.add_button = _button("添加", self.add)
        collection.addWidget(self.sources, 1)
        collection.addWidget(self.available, 1)
        collection.addWidget(self.add_button)
        actions.addLayout(collection)
        panel.addWidget(self.tools)
        return right

    def fit(self, width):
        narrow = width < 730
        for button, title in ((self.folder, "资源文件夹"), (self.reload, "刷新资源")):
            button.setText("" if width < 630 else title)
            button.setToolTip(title)
            button.setAccessibleName(title)
        if self.active:
            self.active_label.setText("使用中" if width < 560 else self.active_label.toolTip())
        self.body.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        if narrow:
            self.library.setMinimumWidth(0)
            self.library.setMaximumWidth(16777215)
            self.entries.setFixedHeight(84)
        else:
            self.library.setFixedWidth(min(318, width//3))
            self.entries.setMinimumHeight(80)
            self.entries.setMaximumHeight(16777215)
        self.entries.setFlow(QListView.LeftToRight if narrow else QListView.TopToBottom)
        self.entries.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded if narrow else Qt.ScrollBarAlwaysOff)
        self.entries.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if narrow else Qt.ScrollBarAsNeeded)

    def resizeEvent(self, event):
        self.fit(self.width())
        super().resizeEvent(event)
        self.resize_timer.start(120)

    def frame_width(self):
        # Keep the raster sharp at high DPI without shading invisible pixels on narrow displays.
        return min(1200, max(640, round(self.view.width()*self.view.devicePixelRatioF())))

    def resize_frame(self):
        if self.draft is not None and self.view.press is None and self.frame_width() != self.view.image.width():
            try:
                self.draw(self.draft)
            except store.RoomError as error:
                self.message.setText(str(error))

    def keyPressEvent(self, event):
        if not self.search.hasFocus():
            if event.key() == Qt.Key_Delete and self.remove.isVisible() and self.remove.isEnabled():
                self.take_out()
                return
        super().keyPressEvent(event)

    @property
    def dirty(self):
        return self.draft != self.initial

    def filter_entries(self):
        self.refresh()
        if self.entries.currentItem() or self.dirty:
            return
        if self.entries.count():
            self.entries.setCurrentRow(0)
            return
        self.theme = self.name = self.draft = self.initial = self.requested = None
        self.missing = []
        self.drag_preview = self.view.frame = self.view.press = None
        self.view.image = QImage()
        self.view.update()
        self.title.setText("选择一个主题或方案")
        self.detail.setText("切换到预设列表即可浏览全部主题")
        self.message.clear()
        for button in (self.undo_button, self.redo_button, self.delete_button, self.reset, self.save_button,
                       self.desktop_button, self.tools):
            button.hide()
        self.apply_button.setEnabled(False)
        self.apply_button.setText("应用宿舍")

    def refresh(self):
        tab = self.tabs.checkedId()
        query = self.search.text().strip().casefold()
        self.search.setPlaceholderText((f"搜索 {len(self.catalog)} 套预设", "搜索已下载的主题", "搜索我的方案")[tab])
        with QSignalBlocker(self.entries):
            self.entries.clear()
            rows = ([(s["theme"], n) for n, s in self.saved.items()] if tab == 2 else
                    [(k, None) for k in self.catalog if tab == 0 or k in self.installed])
            for theme, name in rows:
                meta = self.catalog[theme]
                title = name or meta["name"]
                if query not in f"{title} {meta['name']} {theme}".casefold():
                    continue
                status = "已下载" if theme in self.installed else _size(meta["size"])
                desc = (f"{len(self.saved[name]['items'])} 件  ·  {meta['name']}" if name else
                        f"{meta['count']} 种  ·  {status}")
                item = QListWidgetItem(title, self.entries)
                item.setData(Qt.UserRole, (theme, name))
                if name in self.thumbnails:
                    item.setData(Qt.DecorationRole, self.thumbnails[name])
                item.setData(Qt.AccessibleDescriptionRole, desc)
                item.setToolTip(f"{title}（{desc}）")
                if (theme, name) == (self.theme, self.name):
                    self.entries.setCurrentItem(item)
            self.empty.setText("没有匹配的项目" if query else "还没有已下载的主题" if tab == 1 else "保存后可在这里切换方案")
            self.empty.setVisible(not self.entries.count())
        if self.entries.currentItem():
            self.entries.scrollToItem(self.entries.currentItem())

    def focus_entry(self):
        self.tabs.button(2 if self.name else 0).setChecked(True)
        with QSignalBlocker(self.search):
            self.search.clear()
        self.refresh()

    def choose(self, item):
        if not item:
            return
        theme, name = item.data(Qt.UserRole)
        if not self.leave_draft():
            self.focus_entry()
            return
        self.open_layout(theme, name, self.saved.get(name))
        if name and self.draft is not None:
            item.setData(Qt.DecorationRole, self.thumbnails[name])

    def open_layout(self, theme, name=None, layout=None):
        self.theme, self.name, self.requested = theme, name, layout
        self.initial = self.draft = self.drag_preview = self.view.frame = self.view.press = None
        self.view.index = -1
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.view.image = QImage(str(store.preview_path(theme)))
        self.view.update()
        needed = [theme] + ([i["pack"] for i in layout["items"]] if layout else [])
        self.missing = [t for t in dict.fromkeys(needed) if t not in self.installed]
        self.message.clear()
        if not self.missing:
            try:
                draft = layout if layout is not None else scene.default_layout(theme)
                self.draw(draft)
                self.initial = draft
                self.populate_sources()
                if name:
                    self.thumbnail(name)
            except (store.RoomError, OSError) as error:
                self.message.setText(str(error))
                self.missing = list(dict.fromkeys(needed))
        self.controls()

    def thumbnail(self, name):
        thumb = self.view.image.scaledToWidth(220, Qt.SmoothTransformation)
        self.thumbnails[name] = QPixmap.fromImage(thumb)

    def draw(self, draft):
        frame = scene.render(draft, width=self.frame_width())
        self._display(draft, frame)

    def _display(self, draft, frame):
        if self.view.frame is frame and self.draft is draft:
            return
        self.draft = draft
        self.view.image = frame.image
        self.view.frame = frame
        self.view.update()

    def furniture(self, theme):
        if theme not in self.inventory:
            self.inventory[theme] = scene.furniture(theme)
        return self.inventory[theme]

    def populate_sources(self):
        meta = self.catalog[self.theme]
        with QSignalBlocker(self.sources):
            self.sources.clear()
            for theme, entry in self.catalog.items():
                if theme in self.installed and all(entry[k] == meta[k] for k in ("width", "depth")):
                    self.sources.addItem(entry["name"], theme)
            self.sources.setCurrentIndex(self.sources.findData(self.theme))
        self.populate_inventory()

    def populate_inventory(self):
        theme = self.sources.currentData()
        self.available.clear()
        if theme:
            try:
                for fid, item in self.furniture(theme).items():
                    self.available.addItem(item["name"], fid)
            except store.RoomError as error:
                self.message.setText(str(error))
        self.update_add()

    def update_add(self):
        theme, fid = self.sources.currentData(), self.available.currentData()
        self.add_button.setEnabled(bool(fid))
        surface = fid and self.furniture(theme)[fid]["location"] == "NONE"
        self.add_button.setText("替换" if surface else "添加")

    def controls(self, index=-1):
        meta = self.catalog[self.theme]
        title = self.name or meta["name"]
        self.title.setText(title + ("  ·  未保存" if self.dirty else ""))
        self.title.setToolTip(title)
        ready = self.draft is not None
        count = f"{len(self.draft['items'])} 件" if ready else f"{meta['count']} 种"
        self.detail.setText(f"{meta['width']} × {meta['depth']} 格   ·   {count}   ·   " +
                            ("拖动家具调整位置，保存后可随时切换" if ready else "下载资源后可布置和使用"))
        self.tools.setVisible(ready)
        self.save_button.setVisible(ready)
        self.desktop_button.setVisible(ready)
        self.desktop_button.setEnabled(self.task is None)
        self.delete_button.setVisible(bool(self.name))
        self.undo_button.setVisible(ready)
        self.undo_button.setEnabled(bool(self.undo_stack))
        self.redo_button.setVisible(ready)
        self.redo_button.setEnabled(bool(self.redo_stack))
        self.reset.setVisible(ready)
        self.apply_button.setEnabled(self.task is None and (ready or not self.offline.busy))
        self.apply_button.setObjectName("" if ready else "accept")
        self.apply_button.style().unpolish(self.apply_button)
        self.apply_button.style().polish(self.apply_button)
        size = sum(self.catalog[k]["size"] for k in self.missing)
        self.apply_button.setText("应用宿舍" if ready else f"下载资源  ·  {_size(size)}")
        if ready:
            with QSignalBlocker(self.placed):
                self.placed.clear()
                for n, obj in enumerate(self.draft["items"], 1):
                    name = self.furniture(obj["pack"])[obj["id"]]["name"]
                    self.placed.addItem(f"{n:02}   {name}")
            self.pick(index)

    def pick(self, index):
        # Tab followed by an arrow key can change the combo during a mouse grab.
        if self.view.press is not None or self.drag_preview is not None:
            index = self.view.index
        self.view.index = index
        self.view.update()
        with QSignalBlocker(self.placed):
            self.placed.setCurrentIndex(index)
        obj = self.draft["items"][index] if index >= 0 else None
        item = self.furniture(obj["pack"])[obj["id"]] if obj else {}
        self.turn.setEnabled(bool(item.get("rotate")) and item["location"] not in ("WALL", "POSTER", "NONE"))
        self.remove.setEnabled(bool(item) and item["location"] != "NONE")

    def remember(self, previous, index):
        self.undo_stack = self.undo_stack[-39:] + [(previous, self.view.index)]
        self.redo_stack.clear()
        self.controls(index)
        self.message.clear()

    def drag(self, dx, dy, finished):
        if self.drag_preview is None:
            if not self.remove.isEnabled() or self.draft is None:
                return
            self.drag_preview = scene.Drag(self.draft, self.view.frame, self.view.index)
        drag = self.drag_preview
        try:
            feedback = drag.update(dx, dy, self.view.image.width(), self.frame_width())
            # A wrapped conflict warning would push the preview away from the pointer.
            if feedback and self.message.fontMetrics().horizontalAdvance(feedback) > self.message.width():
                feedback = "重叠"
        except store.RoomError as error:
            feedback = str(error)
        if finished:
            drag.finish()
            self.drag_preview = None
        self._display(drag.layout, drag.frame)
        if finished and drag.origin != self.draft:
            self.remember(drag.origin, drag.index)
        if finished and self.frame_width() != self.view.image.width():
            # A resize timer may have fired during the drag. Finish the drop
            # before replacing the cached preview at the new display density.
            self.resize_timer.start(0)
        self.message.setText(feedback)

    def edit(self, operation, *args, index=None):
        if self.view.press is not None or self.drag_preview:
            return
        try:
            previous = self.draft
            draft = operation(previous, *args)
            if draft != previous:
                self.draw(draft)
                self.remember(previous, self.view.index if index is None else index)
        except store.RoomError as error:
            self.message.setText(str(error))

    def take_out(self):
        i = self.view.index
        items = self.draft["items"]
        self.edit(lambda d: dict(d, items=items[:i]+items[i+1:]), index=-1)

    def restore(self):
        self.edit(lambda d: scene.default_layout(self.theme), index=-1)

    def add(self):
        fid, source = self.available.currentData(), self.sources.currentData()
        index = -1 if self.furniture(source)[fid]["location"] == "NONE" else len(self.draft["items"])
        self.edit(scene.add, source, fid, index=index)

    def undo(self):
        self._history_step(self.undo_stack, self.redo_stack)

    def redo(self):
        self._history_step(self.redo_stack, self.undo_stack)

    def _history_step(self, source, target):
        if not source or self.view.press is not None or self.drag_preview:
            return
        draft, index = source[-1]
        current = self.draft, self.view.index
        try:
            self.draw(draft)
        except store.RoomError as error:
            self.message.setText(str(error))
            return
        target.append(current)
        source.pop()
        self.controls(index)
        self.message.clear()

    def save(self, *, switch=True):
        try:
            name = save_named(self, self.draft, self.name or self.title.toolTip())
            if name is None:
                return False
        except store.RoomError as error:
            self.message.setText(str(error))
            return False
        self.saved[name] = self.initial = self.requested = self.draft
        self.name = name
        self.thumbnail(name)
        if switch:
            self.focus_entry()
        self.controls(self.view.index)
        self.message.setText("已保存到「我的方案」")
        return True

    def delete(self):
        if QMessageBox.question(self, "删除方案", "确认删除这个方案和未保存的修改？已下载的资源会保留。",
                                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            store.delete_layout(self.name)
        except store.RoomError as error:
            self.message.setText(str(error))
            return
        del self.saved[self.name]
        self.thumbnails.pop(self.name, None)
        self.open_layout(self.theme)
        self.focus_entry()

    def leave_draft(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(self, "未保存修改", "是否将当前布置保存为方案？",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                                      QMessageBox.Cancel)
        return answer == QMessageBox.Discard or (answer == QMessageBox.Save and self.save(switch=False))

    def reject(self):
        if self.leave_draft():
            super().reject()

    def apply(self):
        if self.missing:
            self.start_install(self.missing)
            return
        self.select(self.draft)

    def apply_and_edit(self):
        if self.draft is None:
            return
        try:
            scene.validate_placement(self.draft)
        except store.RoomError as error:
            self.message.setText(str(error))
            return
        # 直接进入桌面布置，等「完成」时再写入选中的宿舍。
        self.edit_on_desktop = True
        self.accept()

    def disable_room(self):
        if self.leave_draft():
            self.select(None)

    def select(self, draft, *, edit=False):
        try:
            if draft is not None:
                scene.validate_placement(draft)
            store.select(draft)
        except store.RoomError as error:
            self.message.setText(str(error))
            return
        self.edit_on_desktop = edit
        self.accept()

    def open_pack_directory(self):
        directory = role_assets.pack_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            self.message.setText(f"无法创建资源文件夹。{error}")
            return
        if sys.platform.startswith("linux"):
            from deskpet.desktop.role_picker import LinuxDirectoryOpener
            self.message.setText(f"资源文件夹：{directory}")
            self.opener = LinuxDirectoryOpener(directory)
            self.opener.completed.connect(self.directory_opened)
            self.opener.launch()
        else:
            self.directory_opened(str(directory), QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))))

    @Slot(str, bool)
    def directory_opened(self, directory, opened):
        linux = sys.platform.startswith("linux")
        if linux:
            if self.opener is None or self.sender() is not self.opener:
                return
            opener, self.opener = self.opener, None
            # Don't hide a newer status such as an import already in progress.
            if self.message.text() != f"资源文件夹：{directory}" or not self.isVisible():
                return
        if not opened:
            self.message.setText(f"无法打开资源文件夹。可手动打开：{directory}")
            return
        message = "把干员或宿舍 ZIP 放入此文件夹即可自动安装。"
        if linux:
            message += f"\n资源文件夹：{directory}"
            # Some launchers only exit after the user closes the file manager.
            if QApplication.platformName() == "xcb" and monotonic() - opener.requested_at < 3:
                self.lower()
        self.message.setText(message)

    def scan_packs(self):
        if not self.offline.scan():
            self.message.setText("正在清理压缩包，请稍后再试" if self.offline.cleaning else "没有找到待导入的资源包")

    @Slot(int, int)
    def offline_progress(self, done, total):
        if self.task:
            return
        self.load_zip.setEnabled(False)
        self.reload.setEnabled(False)
        if self.missing:
            self.apply_button.setEnabled(False)
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.progress.show()
        self.message.setText(f"正在安装本地资源  {done}/{total}" if total else "正在检查干员和宿舍资源…")

    @Slot(object)
    def offline_complete(self, result):
        if self.task:
            return
        self.load_zip.setEnabled(True)
        self.reload.setEnabled(True)
        self.progress.hide()
        self.installed = {key for key in self.catalog if store.installed(key)}
        if self.missing:
            self.open_layout(self.theme, self.name, self.requested)
        elif self.draft is not None:
            self.populate_sources()
        self.refresh()
        self.message.setText(summary(result))

    def import_pack(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择宿舍主题或资源总包", "", "资源包 (*.zip)")
        if path:
            source = Path(path)
            if bundles.is_bundle(source) or source.name in {role_assets.pack_filename(r) for r in role_assets.ROSTER}:
                if not self.offline.scan(source):
                    self.message.setText("请等待当前资源处理完成后重试")
            else:
                self.start_install([], source)

    def start_install(self, themes, source=None):
        if self.task is not None or self.offline.busy:
            return
        self.task = InstallJob(themes, source)
        self.task.progress.connect(self.show_progress, Qt.QueuedConnection)
        self.task.done.connect(self.install_complete, Qt.QueuedConnection)
        self.load_zip.setEnabled(False)
        self.reload.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.desktop_button.setEnabled(False)
        self.cancel.show()
        self.progress.setRange(0, 0)
        self.progress.show()
        self.message.setText("正在准备资源…")
        QThreadPool.globalInstance().start(self.task.run)

    @Slot(int, int)
    def show_progress(self, number, percent):
        if self.task is None:
            return
        total = len(self.task.themes)
        self.message.setText(f"正在下载 {number+1}/{total}" if total else "正在导入本地资源")
        self.progress.setRange(0, 100)
        self.progress.setValue(percent)

    @Slot(str, str)
    def install_complete(self, theme, error):
        task, self.task = self.task, None
        if task is None:
            return
        self.load_zip.setEnabled(True)
        self.reload.setEnabled(True)
        self.apply_button.setEnabled(bool(self.theme))
        self.desktop_button.setEnabled(bool(self.draft))
        self.cancel.hide()
        self.progress.hide()
        self.installed = {key for key in self.catalog if store.installed(key)}
        if task.cancelled.is_set():
            error = "已取消安装"
        dependency = theme in self.missing
        if self.missing:
            self.open_layout(self.theme, self.name, self.requested)
        elif self.draft is not None:
            self.populate_sources()
        if not error and task.source and not dependency and not self.dirty and self.theme != theme:
            self.open_layout(theme)
            self.focus_entry()
        else:
            self.refresh()
        if error or not self.missing or not self.message.text():
            self.message.setText(error or f"已安装 {self.catalog[theme]['name']}")
        if not error and task.archive:
            self.offline.offer_cleanup(bundles.BundleResult(rooms=1, removable=[task.archive]))
        if self.offline.busy:
            self.offline_progress(0, 0)

    @Slot()
    def stop_install(self):
        if not getattr(self, "_disconnected", False):
            self.offline.progress.disconnect(self.offline_progress)
            self.offline.finished.disconnect(self.offline_complete)
            self._disconnected = True
        if self.task:
            self.task.cancelled.set()
