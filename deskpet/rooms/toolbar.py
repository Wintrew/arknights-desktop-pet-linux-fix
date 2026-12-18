"""Floating controls for editing the room directly on the desktop."""
from functools import partial

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QComboBox, QFrame, QMenu, QPushButton

from deskpet.network.file_widgets import DIALOG_STYLE
from . import scene, store


_STYLE = DIALOG_STYLE + """
QFrame#editBar {background: #19262d; border: 1px solid #45606a; border-radius: 12px;}
QPushButton, QComboBox, QMenu {font-size: 13px;}
QPushButton {padding: 5px 7px;}
QPushButton::menu-indicator {subcontrol-position: right center; right: 4px;}
QComboBox {color: #eff6f8; background: #23353f; border: 1px solid #405861;
           border-radius: 6px; padding: 4px 6px;}
QComboBox:focus {border-color: #81e1dc;}
QComboBox QAbstractItemView {color: #eff6f8; background: #21323b; selection-background-color: #32565b;}
QPushButton:disabled {color: #86999f; background: #223139; border-color: #35464d;}
QMenu {color: #eff6f8; background: #21323b; padding: 4px; border: 1px solid #405861;
       menu-scrollable: 1;}
QMenu::item {padding: 6px 25px 6px 10px; border-radius: 4px;}
QMenu::item:selected {background: #32565b; color: #97eee7;}
QMenu::item:disabled {color: #adc1c8;}
"""


def bind_history(undo, redo):
    """Window shortcuts also work with a furniture combo focused. Text inputs
    keep their native shortcut handling. Qt maps Ctrl to Command on macOS."""
    for button, standard, extras in ((undo, QKeySequence.Undo, ("Ctrl+Z",)),
                                     (redo, QKeySequence.Redo, ("Shift+Z", "Ctrl+Shift+Z"))):
        keys = QKeySequence.keyBindings(standard)
        for extra in extras:
            key = QKeySequence(extra)
            if key not in keys:
                keys.append(key)
        shortcut = QShortcut(button)
        shortcut.setKeys(keys)
        shortcut.activated.connect(button.click)
    key = QKeySequence(QKeySequence.Undo).toString(QKeySequence.NativeText)
    undo.setToolTip(f"撤销上一步 · {key}")
    redo.setToolTip("恢复已撤销的操作 · Shift+Z")


class EditBar(QFrame):
    action = Signal(str)
    picked = Signal(int)
    added = Signal(str, str)

    def __init__(self, parent, layout):
        super().__init__(parent)
        self.setObjectName("editBar")
        self.setAccessibleName("宿舍布置工具栏")
        self.setAttribute(Qt.WA_NoMousePropagation)
        self.setStyleSheet(_STYLE)
        self.placed = QComboBox(self)
        self.placed.setAccessibleName("已摆放的家具")
        self.placed.setPlaceholderText("选择已摆放的家具")
        self.placed.currentIndexChanged.connect(self.picked)
        self.buttons = {}
        for key, text in (("rotate", "旋转"), ("remove", "移除"), ("undo", "撤销"), ("redo", "恢复"),
                          ("library", "家具库"), ("reset", "恢复预设"), ("save", "保存方案…"),
                          ("cancel", "取消"), ("done", "完成")):
            button = QPushButton(text, self)
            button.setAutoDefault(False)
            if key != "library":
                button.clicked.connect(lambda checked=False, key=key: self.action.emit(key))
            self.buttons[key] = button
        self.buttons["done"].setObjectName("accept")
        bind_history(self.buttons["undo"], self.buttons["redo"])
        self.library = QMenu(self)
        self.buttons["library"].setMenu(self.library)
        self.library.aboutToShow.connect(self._list_themes)
        self._inventory = {}
        self._items = ()
        self._theme = layout["theme"]
        self.refresh(layout, -1, False)
        self.fit(parent.width() if parent else 1080)

    def _furniture(self, theme):
        if theme not in self._inventory:
            self._inventory[theme] = scene.furniture(theme)
        return self._inventory[theme]

    def _list_themes(self):
        # Avoid opening every ZIP during startup. Each submenu reads its own pack on demand.
        if not self.library.isEmpty():
            return
        catalog = store.catalog()
        room = catalog[self._theme]
        for theme in sorted(catalog, key=lambda tid: tid != self._theme):
            meta = catalog[theme]
            if any(meta[k] != room[k] for k in ("width", "depth")) or not store.installed(theme):
                continue
            menu = self.library.addMenu(meta["name"].replace("&", "&&"))
            menu.aboutToShow.connect(partial(self._list_furniture, theme, menu))
        if self.library.isEmpty():
            self.library.addAction("暂无已安装的同尺寸主题").setEnabled(False)

    def _list_furniture(self, theme, menu):
        if not menu.isEmpty():
            return
        try:
            furniture = self._furniture(theme)
        except store.RoomError as error:
            menu.addAction(str(error)).setEnabled(False)
            return
        for fid, meta in furniture.items():
            label = meta["name"].replace("&", "&&")
            if meta["location"] == "NONE":
                label = "替换 · " + label
            action = menu.addAction(label)
            action.triggered.connect(lambda checked=False, fid=fid: self.added.emit(theme, fid))

    def refresh(self, layout, index, can_undo, can_redo=False):
        items = tuple((obj["pack"], obj["id"]) for obj in layout["items"])
        if not 0 <= index < len(items):
            index = -1
        with QSignalBlocker(self.placed):
            if items != self._items:
                self.placed.clear()
                for n, (theme, fid) in enumerate(items, 1):
                    self.placed.addItem(f"{n:02}   {self._furniture(theme)[fid]['name']}")
                self._items = items
            self.placed.setCurrentIndex(index)
        self.placed.setToolTip(self.placed.currentText() or "也可以直接点击画面中的家具")
        if index >= 0:
            theme, fid = items[index]
            meta = self._furniture(theme)[fid]
            movable = meta["location"] != "NONE"
            rotatable = movable and meta["rotate"] and meta["location"] not in scene.WALL
        else:
            movable = rotatable = False
        self.buttons["rotate"].setEnabled(bool(rotatable))
        self.buttons["remove"].setEnabled(movable)
        self.buttons["undo"].setEnabled(can_undo)
        self.buttons["redo"].setEnabled(can_redo)

    def fit(self, width):
        """Fit the available width, wrapping whole control groups on smaller screens."""
        margin, gap, height = 8, 5, 32
        edit = [self.buttons[k] for k in ("rotate", "remove", "undo", "redo")]
        room = [self.buttons[k] for k in ("library", "reset")]
        finish = [self.buttons[k] for k in ("save", "cancel", "done")]
        sizes = {button: max(46, button.sizeHint().width()) for button in self.buttons.values()}
        sizes[self.placed] = 118

        def needed(row):
            return sum(sizes[widget] for widget in row) + (len(row)-1)*gap

        first, second = [self.placed, *edit], room + finish
        available = max(1, min(width, 1080) - 2*margin)
        if available >= needed(first + second):
            rows = [first + second]
            available = min(available, needed(rows[0])+160)
        else:
            rows = [first] if available >= needed(first) else [[self.placed], edit]
            rows += [second] if available >= needed(second) else [room, finish]
        self.setFixedSize(available + 2*margin, 2*margin + len(rows)*(height+gap) - gap)
        y = margin
        for row in rows:
            extra = available - needed(row)
            x = margin
            for i, widget in enumerate(row):
                if self.placed in row:
                    bonus = extra if widget is self.placed else 0
                else:
                    bonus = extra*(i+1)//len(row) - extra*i//len(row)
                widget.setGeometry(x, y, sizes[widget]+bonus, height)
                x += widget.width() + gap
            y += height + gap
        return self.height()
