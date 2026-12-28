"""An opt-in IPv6 conversation, independent of LAN discovery and device trust."""
from pathlib import Path
import re

from PySide6.QtCore import QLocale, Qt, Slot
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from deskpet.network.direct import DirectSession, INVITE_SECONDS, PEER_PORT
from deskpet.network.file_widgets import DIALOG_STYLE, label


EXPIRY = f"{INVITE_SECONDS // 60} 分钟有效"
STYLE = DIALOG_STYLE + """
QLabel#muted {color: #adc1c8;}
QLabel#status {color: #85e7df;}
QLineEdit, QPlainTextEdit {background: #21323b; color: #eff6f8; border: 1px solid #425a64;
                           border-radius: 7px; padding: 7px 10px; font-size: 14px;}
QLineEdit:focus, QPlainTextEdit:focus {border-color: #81e1dc;}
QPushButton {font-size: 14px;}
QPushButton:disabled, QPushButton#accept:disabled, QLineEdit:disabled {
    background: #223139; color: #92a2a5; border: 1px solid #3a494d;}
QWidget#offer {background: #294147; border-radius: 8px;}
QProgressBar {background: #283c45; color: #eff6f8; border: none; border-radius: 4px;
              text-align: center; font-size: 12px; height: 18px;}
QProgressBar::chunk {background: #26736e; border-radius: 4px;}
"""


def button(title, action, primary=False):
    control = QPushButton(title)
    control.setAutoDefault(False)
    if primary:
        control.setObjectName("accept")
    control.clicked.connect(action)
    return control


def wrap_long_words(text):
    """Keep long filenames in both status and consent labels from moving controls off screen."""
    return re.sub(r"(\S{16})(?=\S)", r"\1" + "\u200b", text)


class DirectDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.session = None
        self.pending = None
        self.setWindowTitle("明日方舟桌宠 · IPv6 直连（实验）")
        self.setStyleSheet(STYLE)
        self.resize(580, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(label("IPv6 直连", self, 21, True))
        header.addStretch()
        self.end = button("断开", self.stop)
        header.addWidget(self.end)
        layout.addLayout(header)
        detail = label("服务器只协商连接，消息和文件由两台设备直接传输。双方互见公网 IPv6，"
                       f"至少一方需允许 TCP {PEER_PORT} 入站。请只与可信好友分享邀请码，关闭此窗口即断开。", self, 13)
        detail.setObjectName("muted")
        detail.setWordWrap(True)
        layout.addWidget(detail)

        invite = QHBoxLayout()
        self.create = button("创建邀请", lambda: self.start(), True)
        self.code = QLineEdit()
        self.code.setAccessibleName("邀请码")
        self.code.setPlaceholderText(f"或粘贴好友的邀请码（{EXPIRY}）")
        self.code.textChanged.connect(self.update_join)
        self.code.returnPressed.connect(self.join_peer)
        self.join = button("加入", self.join_peer)
        self.copy = button("复制邀请码", self.copy_code, True)
        invite.addWidget(self.create)
        invite.addWidget(self.code, 1)
        invite.addWidget(self.join)
        invite.addWidget(self.copy)
        layout.addLayout(invite)

        self.status = label("尚未连接", self, 14, True)
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setAccessibleName("本次会话")
        self.log.setPlaceholderText("连接后即可聊天和发送文件。聊天记录仅保留在本窗口。")
        layout.addWidget(self.log, 1)

        self.offer = QWidget()
        self.offer.setObjectName("offer")
        incoming = QHBoxLayout(self.offer)
        self.filename = label("", self, 14)
        self.filename.setWordWrap(True)
        self.decline = button("拒绝", lambda: self.answer(False))
        self.accept_file = button("选择目录并接收", lambda: self.answer(True), True)
        incoming.addWidget(self.filename, 1)
        incoming.addWidget(self.decline)
        incoming.addWidget(self.accept_file)
        layout.addWidget(self.offer)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("文件传输进度")
        layout.addWidget(self.progress)

        compose = QHBoxLayout()
        self.file = button("发送文件", self.send_file)
        self.message = QLineEdit()
        self.message.setAccessibleName("消息")
        self.message.setPlaceholderText("输入消息，按回车发送")
        self.message.returnPressed.connect(self.send_text)
        self.send = button("发送", self.send_text, True)
        compose.addWidget(self.file)
        compose.addWidget(self.message, 1)
        compose.addWidget(self.send)
        layout.addLayout(compose)
        self.finished.connect(self.stop)
        QApplication.instance().aboutToQuit.connect(self.close)
        self.reset()

    def update_join(self):
        self.join.setEnabled(self.session is None and bool(self.code.text().strip()))

    def reset(self):
        self.create.show()
        self.code.show()
        self.code.setReadOnly(False)
        self.copy.hide()
        self.join.show()
        self.update_join()
        self.end.setEnabled(False)
        self.pending = None
        self.offer.hide()
        self.progress.hide()
        self.file.setEnabled(False)
        self.message.clear()
        self.message.setEnabled(False)
        self.send.setEnabled(False)

    def join_peer(self):
        if self.join.isEnabled():
            self.start(self.code.text().strip())

    def start(self, code=""):
        if self.session is not None:
            return
        self.create.hide()
        self.join.hide()
        self.code.hide()
        self.end.setEnabled(True)
        self.status.setText("正在协商连接…")
        self.log.clear()
        try:
            self.session = DirectSession(self)
            self.session.notice.connect(self.on_notice)
            if code:
                self.session.join(code)
            else:
                self.session.create()
        except ValueError as error:
            self.stop()
            self.code.setText(code)
            self.status.setText(wrap_long_words(str(error)))

    def stop(self):
        session, self.session = self.session, None
        if session is not None:
            session.stop()
            session.deleteLater()
        self.code.clear()
        self.reset()
        self.status.setText("已断开")

    def copy_code(self):
        QApplication.clipboard().setText(self.code.text())
        self.copy.setText("已复制")

    def send_text(self):
        text = self.message.text()
        if self.session is None or not text.strip():
            return
        try:
            self.session.send_text(text)
            self.message.clear()
        except ValueError as error:
            self.status.setText(str(error))

    def send_file(self):
        session = self.session
        path, _ = QFileDialog.getOpenFileName(self, "选择要发送的文件")
        if path and self.session is session and self.file.isEnabled():
            try:
                session.send_file(path)
                self.log.appendPlainText(f"已请求发送　{Path(path).name}")
            except ValueError as error:
                self.status.setText(str(error))

    def answer(self, accept):
        # A file picker can run a nested event loop. Never apply consent to a later offer.
        pending = self.pending
        directory = QFileDialog.getExistingDirectory(self, "选择保存目录") if accept else ""
        if pending is None or self.pending is not pending:
            return
        try:
            self.session.answer(bool(directory), directory)
            self.pending = None
            self.offer.hide()
        except ValueError as error:
            self.status.setText(str(error))

    @Slot(str, object)
    def on_notice(self, kind, value):
        if self.session is None or self.sender() is not self.session:
            return
        if kind == "status":
            self.status.setText(wrap_long_words(value))
        elif kind == "code":
            self.code.setText(value)
            self.code.setReadOnly(True)
            self.code.show()
            self.copy.setText("复制邀请码")
            self.copy.show()
            self.status.setText(f"等待好友加入 · 邀请码 {EXPIRY}")
        elif kind == "connected":
            self.code.clear()
            self.code.hide()
            self.copy.hide()
            self.status.setText("已直连")
            self.log.appendPlainText(f"对方设备 ID　{value}")
            self.message.setEnabled(True)
            self.send.setEnabled(True)
            self.file.setEnabled(True)
            self.message.setFocus()
        elif kind == "closed":
            self.stop()
            self.status.setText(wrap_long_words(value))
        elif kind in ("sent", "message"):
            sender = "我" if kind == "sent" else "好友"
            self.log.appendPlainText("\n".join(f"{sender}　{line}" for line in value.splitlines()))
        elif kind == "busy":
            self.file.setEnabled(not value)
            if not value:
                self.pending = None
                self.offer.hide()
                self.progress.hide()
        elif kind == "offer":
            self.pending = object()
            name, size = value
            self.filename.setText(f"好友发来文件 · {QLocale().formattedDataSize(size)}\n{wrap_long_words(name)}")
            self.offer.show()
            self.file.setEnabled(False)
        elif kind == "progress":
            done, total = value
            self.progress.setValue(done * 100 // total if total else 100)
            self.progress.show()
        elif kind == "received":
            self.log.appendPlainText(f"文件已保存至　{value}")
