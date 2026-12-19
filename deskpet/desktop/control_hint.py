"""Right-edge keyboard guide for the desktop pet's manual controls."""
import sys

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.animation.rig import load_library
from deskpet.desktop.window_edges import x11_bypasses_window_manager


_KEY = 26
_KEY_WIDTHS = {Qt.Key_Escape: 42, Qt.Key_Tab: 42, Qt.Key_Space: 2*_KEY+4}
_ROW = 30
_MOVEMENT = (
    ("左移", ((Qt.Key_A, "A"), (Qt.Key_Left, "←"))),
    ("右移", ((Qt.Key_D, "D"), (Qt.Key_Right, "→"))),
    ("走远", ((Qt.Key_W, "W"), (Qt.Key_Up, "↑"))),
    ("走近", ((Qt.Key_S, "S"), (Qt.Key_Down, "↓"))),
    ("跳跃", ((Qt.Key_Space, "空格"),)),
)
_TARGET_WORDS = {
    "拖拉": ("拖拉", ""),
    "推轮椅": ("推着", "的轮椅"),
    "请搭档推轮椅": ("请", "推我"),
    "牵手跑": ("牵着", "跑"),
    "扛上肩": ("把", "扛上肩"),
    "击掌": ("和", "击掌"),
    "拥抱": ("拥抱", ""),
    "请靠近": ("请靠近", "再互动"),
}
# Movement, two five-action groups, exit, and one reserved status row.
_GUIDE = QSize(312, (len(_MOVEMENT)+12)*_ROW + 2*(_KEY+4) + 14)


class ControlHint(QWidget):
    """浮在工作区右侧的操作提示，鼠标可穿透，键盘焦点由控制模式管理。"""

    def __init__(self):
        # Qt's transparent-input flag also blocks key events on X11 and
        # prevents Cocoa panels becoming key. Ignore only the pointer there.
        # XWayland 下房间浮层是非托管窗口，提示也要非托管并压在房间上方。
        flags = (Qt.Window | Qt.X11BypassWindowManagerHint
                 if x11_bypasses_window_manager() else Qt.Tool) \
            | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        native_passthrough = QApplication.platformName() in ("cocoa", "xcb")
        if not native_passthrough:
            flags |= Qt.WindowTransparentForInput
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if not native_passthrough:
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.StrongFocus)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.solo = self.paired = ()
        self.pressed = set()
        self.target_name = ""
        self.active_key = None
        self.seated = self.target_seated = self.fixed_chair = False
        self.out_of_range = False
        self.status = ""
        self.room_view = ""
        self.race = None
        self.furniture_action = self.seat_action = ""
        self.status_timer = QTimer(self)
        self.status_timer.setSingleShot(True)
        self.status_timer.timeout.connect(lambda: self.set_status(""))

    def present(self, area: QRect, solo: tuple[str, ...], paired: tuple[str, ...]):
        """按当前工作区的逻辑坐标靠右居中，给临时反馈预留一行。"""
        guide = self.guide_size()
        size = guide.boundedTo(area.size())
        rect = QRect(area.topLeft(), guide.scaled(size, Qt.KeepAspectRatio))
        rect.moveRight(area.right() - min(16, area.width()-rect.width()))
        rect.moveTop(area.top() + (area.height()-rect.height())//2)
        if rect != self.geometry():
            self.setGeometry(rect)
        if (self.solo, self.paired) != (solo, paired):
            self.solo, self.paired = solo, paired
            self.update()
        if not self.isVisible():
            self.show()
            if QApplication.platformName() == "cocoa":
                load_library().pet_set_mouse_ignored(int(self.winId()), True)
            elif QApplication.platformName() == "xcb":
                from deskpet.desktop.window_edges import ignore_x11_pointer
                ignore_x11_pointer(int(self.winId()))

    def guide_size(self):
        extra = (3 if self.room_view else 0) + (1 if self.race is not None else 0) + (1 if self.race else 0)
        return QSize(_GUIDE.width(), _GUIDE.height()+_ROW*extra)

    def set_pressed(self, keys: set[int]):
        if keys != self.pressed:
            self.pressed = set(keys)
            self.update()

    def set_room(self, view, action, seat=""):
        if (view, action, seat) != (self.room_view, self.furniture_action, self.seat_action):
            self.room_view, self.furniture_action, self.seat_action = view, action, seat
            self.update()

    def set_target(self, name: str, active_key: int | None = None, *, seated=False, target_seated=False,
                   fixed_chair=False, out_of_range=False):
        """预览选中的对象和距离状态，互动期间只标注当前动作。"""
        out_of_range = bool(out_of_range and name and active_key is None)
        if (name, active_key, seated, target_seated, fixed_chair, out_of_range) != (
                self.target_name, self.active_key, self.seated, self.target_seated, self.fixed_chair, self.out_of_range):
            self.target_name, self.active_key = name, active_key
            self.seated, self.target_seated = seated, target_seated
            self.fixed_chair = fixed_chair
            self.out_of_range = out_of_range
            self.update()

    def set_status(self, text: str):
        if text:
            self.status_timer.start(2000)
        else:
            self.status_timer.stop()
        self.status = text
        self.update()

    def hideEvent(self, event):
        self.pressed.clear()
        self.set_target("")
        self.set_status("")
        super().hideEvent(event)

    @staticmethod
    def _outlined_text(painter, rect, text, color):
        """在浅色和深色桌面上都保留清晰的字缘。"""
        align = Qt.AlignRight | Qt.AlignVCenter
        painter.setPen(QColor(0, 0, 0, 155))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (0, 2)):
            painter.drawText(rect.translated(dx, dy), align, text)
        painter.setPen(color)
        painter.drawText(rect, align, text)

    def _caption(self, painter, right, y, text, *, heading=False, target=""):
        font = painter.font()
        font.setPixelSize(13 if heading else 15)
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        rect = QRect(4, y, right-4, _KEY)
        if target:
            prefix, suffix = _TARGET_WORDS.get(text, (text, ""))
            tail_width = metrics.horizontalAdvance(suffix)
            available = rect.width()-metrics.horizontalAdvance(prefix)-tail_width
            name = metrics.elidedText(target, Qt.ElideRight, available)
            head = rect.adjusted(0, 0, -metrics.horizontalAdvance(name)-tail_width, 0)
            self._outlined_text(painter, head, prefix, Qt.white)
            self._outlined_text(painter, rect.adjusted(0, 0, -tail_width, 0), name, QColor("#ff998e"))
            if suffix:
                self._outlined_text(painter, rect, suffix, Qt.white)
            return
        text = metrics.elidedText(text, Qt.ElideRight, rect.width())
        self._outlined_text(painter, rect, text, QColor("#a8e4ff") if heading else Qt.white)

    def _row(self, painter, y, caption, keys, *, target="", disabled=False, right=None):
        if disabled:
            painter.setOpacity(.48)
            target = ""
        x = _GUIDE.width()-4 if right is None else right
        for code, text in reversed(keys):
            width = _KEY_WIDTHS.get(code, _KEY)
            x -= width
            down = code in self.pressed or code == self.active_key
            cap = QRectF(x+.5, y+.5, width-1, _KEY-1)
            painter.setBrush(QColor("#1178b1") if down else QColor(8, 12, 18, 202))
            painter.setPen(QPen(QColor("#b5efff") if down else QColor(255, 255, 255, 176), 1))
            painter.drawRoundedRect(cap, 2, 2)
            font = painter.font()
            font.setBold(True)
            font.setPixelSize(14 if width > _KEY else 16)
            painter.setFont(font)
            painter.setPen(Qt.white)
            painter.drawText(cap, Qt.AlignCenter, text)
            x -= 4
        self._caption(painter, x-6, y, caption, target=target)
        if disabled:
            painter.setOpacity(1.)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setWindow(0, 0, _GUIDE.width(), self.guide_size().height())
        right = _GUIDE.width()-4
        y = 4
        pushing = not self.fixed_chair and self.seated != self.target_seated
        chair = self.seated or self.target_seated
        for caption, keys in _MOVEMENT:
            jumping = keys[0][0] == Qt.Key_Space
            blocked = self.seated or (pushing and self.active_key == Qt.Key_6)
            self._row(painter, y, caption, keys, disabled=jumping and blocked)
            y += _ROW
        for title, digits, actions in (("单人动作", "12345", self.solo),
                                       ("多人动作", "67890", self.paired)):
            y += 4
            if digits == "67890":
                # Share the heading row so small work areas retain the full guide.
                self._row(painter, y, "切换互动对象", ((Qt.Key_Tab, "Tab"),), right=right-108)
            self._caption(painter, right-_KEY-10, y, title, heading=True)
            painter.setPen(QPen(QColor("#a8e4ff"), 2))
            painter.drawLine(right-_KEY, y+_KEY//2, right-1, y+_KEY//2)
            y += _KEY
            for digit, action in zip(digits, actions):
                code = ord(digit)
                if digit == "5" and self.seat_action:
                    action = self.seat_action
                if digit == "6" and chair and not self.fixed_chair:
                    action = "请搭档推轮椅" if self.seated else "推轮椅"
                disabled = ((digit in "45" and self.seated and not (digit == "5" and self.seat_action))
                            or (digit in "78" and chair)
                            or (digit == "6" and (self.fixed_chair or self.seated and self.target_seated)))
                show_name = digit in "67890" and self.active_key in (None, code)
                self._row(painter, y, action, ((code, digit),),
                          target=self.target_name if show_name else "", disabled=disabled)
                y += _ROW
        y += 10
        if self.room_view:
            self._row(painter, y, self.furniture_action or "靠近床、沙发或椅子", ((Qt.Key_F, "F"),),
                      disabled=not self.furniture_action)
            self._row(painter, y+_ROW, "布置家具", ((Qt.Key_E, "E"),))
            self._row(painter, y+2*_ROW, "切换视角 · "+self.room_view, ((Qt.Key_P, "P"),))
            y += 3*_ROW
        if self.race is not None:
            self._row(painter, y, "结束圆凳滑行" if self.race else "全员圆凳滑行", ((Qt.Key_G, "G"),))
            y += _ROW
            if self.race:
                self._row(painter, y, "全员转身", ((Qt.Key_R, "R"),))
                y += _ROW
        self._row(painter, y, "退出控制", ((Qt.Key_Escape, "Esc"),))
        status = self.status
        if not status and self.active_key == Qt.Key_6 and pushing:
            status = "自动推行一段，按数字键提前结束"
        elif not status and self.active_key in (Qt.Key_6, Qt.Key_7, Qt.Key_8):
            status = "松开移动键停步，按数字键结束"
        if status:
            self._caption(painter, right, y+_ROW, status)
        elif self.out_of_range:
            self._caption(painter, right, y+_ROW, "请靠近", target=self.target_name)
        painter.end()
