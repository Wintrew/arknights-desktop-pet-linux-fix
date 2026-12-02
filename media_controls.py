import ctypes as ct
import sys

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QProcess
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton

MEDIA_LABELS = ("上一首", "播放 / 暂停", "下一首")
MEDIA_BUTTON_SIZE = 44


class MediaButton(QAbstractButton):
    def __init__(self, index, parent):
        super().__init__(parent)
        self.index = index
        self.pop_progress = 0.
        self.setAccessibleName(MEDIA_LABELS[index])
        self.setToolTip(MEDIA_LABELS[index])
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        # Per-pixel desktop windows need alpha even in the clickable padding.
        painter.fillRect(self.rect(), QColor(0, 0, 0, 2))
        painter.setRenderHint(QPainter.Antialiasing)
        t = self.pop_progress
        u = t - 1.
        size = max(1, round(38*(1. + 2.5*u**3 + 1.5*u**2)))
        offset = (self.width()-size)//2
        painter.setViewport(QRect(offset, offset+round(6*(1.-t)**2), size, size))
        painter.setWindow(0, 0, 40, 40)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 70))
        painter.drawEllipse(QRectF(1, 2, 38, 38))
        painter.setPen(QPen(QColor("#a6a49e"), 1.5))
        painter.setBrush(QColor("#57534e" if self.isDown() else "#373737" if self.underMouse() else "#252526"))
        painter.drawEllipse(QRectF(2, 1.5, 36, 36))
        painter.setPen(Qt.NoPen)
        painter.setBrush(Qt.white)
        if self.index == 1:
            painter.drawPolygon(QPolygonF([QPointF(11, 13), QPointF(11, 26), QPointF(21, 19.5)]))
            for x in (23, 27):
                painter.drawRoundedRect(QRectF(x, 13, 2.8, 13), .6, .6)
        else:
            if self.index == 0:
                painter.translate(40, 0)
                painter.scale(-1, 1)
            painter.drawPolygon(QPolygonF([QPointF(13, 13), QPointF(13, 26), QPointF(23, 19.5)]))
            painter.drawRoundedRect(QRectF(24, 13, 3, 13), .6, .6)
        if self.underMouse():
            painter.setBrush(QColor("#ff871f"))
            painter.drawPolygon(QPolygonF([QPointF(33, 1), QPointF(37, 5), QPointF(33, 9), QPointF(29, 5)]))
        painter.end()


def send_media(index, pet):
    if sys.platform == "darwin":
        result = pet.rig.api.send_media_key(index)
        if result < 0:
            if getattr(sys, "frozen", False):
                return "请在「辅助功能」打开桌宠的开关，然后再点媒体按钮。"
            return "请允许系统提示中列出的启动程序；安装 .app 后会以桌宠自己的身份申请。"
        if not result:
            return "媒体键发送失败，请重试。"
    elif sys.platform == "win32":
        # A top-level window's default procedure routes media commands to the shell.
        dispatch = ct.windll.user32.DefWindowProcW
        dispatch.argtypes = [ct.c_void_p, ct.c_uint, ct.c_size_t, ct.c_ssize_t]
        dispatch.restype = ct.c_ssize_t
        hwnd = int(pet.winId())
        command = (12, 14, 11)[index]  # APPCOMMAND_MEDIA_PREVIOUSTRACK, PLAY_PAUSE, NEXTTRACK
        dispatch(hwnd, 0x0319, hwnd, command << 16)
    elif not QProcess.startDetached("playerctl", [("previous", "play-pause", "next")[index]])[0]:
        return "请安装 playerctl 以控制系统播放器。"
    return None
