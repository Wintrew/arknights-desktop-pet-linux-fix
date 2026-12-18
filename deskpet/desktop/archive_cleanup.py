"""Review redundant operator and dormitory downloads without running the installer."""
from pathlib import Path
from threading import Event

from PySide6.QtCore import QSignalBlocker, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QMessageBox,
    QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from deskpet import resource_bundles as bundles
from deskpet.animation.role_assets import pack_directory
from deskpet.network.file_widgets import label


def _size(size):
    return f"{size / 1024**2:.1f} MiB" if size >= 1024**2 else f"{max(1, round(size / 1024))} KiB"


class ArchiveCleanup(QDialog):
    """Keep the folder watcher paused through review, confirmation and revalidation."""

    progress = Signal(int, int)
    scanned = Signal(object)
    deleted = Signal(object)

    def __init__(self, parent, queue):
        super().__init__(parent)
        self.setWindowTitle("清理已安装压缩包")
        self.setWindowModality(Qt.ApplicationModal)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet("""
            QTreeWidget {background: #21323b; border: 1px solid #354951; border-radius: 5px;
                         color: #eff6f8; font-size: 13px; padding: 4px; outline: none;}
            QTreeWidget::item {height: 29px; padding-right: 12px;}
            QTreeWidget::item:selected {background: #32565b; color: white;}
            QHeaderView::section {background: #21323b; color: #adc1c8; padding: 5px 2px;
                                  border: none; border-bottom: 1px solid #415762;}
            QProgressBar {background: #314653; border: none;}
            QProgressBar::chunk {background: #81e1dc;}
            QPushButton#delete:enabled {background: #673a40; color: #ffdedc; border-color: #ad6668;}
            QPushButton#delete:hover:enabled {background: #874449;}
        """)
        self.queue = queue
        self.cancel = Event()
        self.working = False
        self.deleting = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(label("清理已安装压缩包", self, 20, True))
        hint = label("只列出已有完整安装副本的干员和宿舍 ZIP。删除后，干员、服装和宿舍布置都会保留。", self, 13)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        toolbar = QHBoxLayout()
        self.default = QPushButton("检查资源文件夹")
        self.default.clicked.connect(lambda: self.scan(None))
        self.other = QPushButton("选择其他文件夹")
        self.other.clicked.connect(self.choose_folder)
        self.toggle = QPushButton("全选")
        self.toggle.clicked.connect(self.toggle_all)
        toolbar.addWidget(self.default)
        toolbar.addWidget(self.other)
        toolbar.addStretch()
        toolbar.addWidget(self.toggle)
        layout.addLayout(toolbar)
        self.location = label("", self, 12)
        self.location.setWordWrap(True)
        self.location.setObjectName("muted")
        layout.addWidget(self.location)
        self.list = QTreeWidget()
        self.list.setAccessibleName("可清理的压缩包")
        self.list.setHeaderLabels(["压缩包", "大小", "所在文件夹"])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.list.setColumnWidth(0, 292)
        self.list.itemChanged.connect(self.refresh_selection)
        layout.addWidget(self.list, 1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        layout.addWidget(self.bar)
        self.status = label("", self, 13)
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        layout.addWidget(self.status)
        bottom = QHBoxLayout()
        self.details = QPushButton("查看保留原因")
        self.details.clicked.connect(self.show_failures)
        bottom.addWidget(self.details)
        bottom.addStretch()
        self.close_button = QPushButton("关闭")
        self.close_button.clicked.connect(self.reject)
        self.remove = QPushButton("删除所选")
        self.remove.setObjectName("delete")
        self.remove.clicked.connect(self.confirm)
        bottom.addWidget(self.close_button)
        bottom.addWidget(self.remove)
        layout.addLayout(bottom)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        area = parent.screen().availableGeometry()
        self.resize(min(650, area.width()-28), min(510, area.height()-48))
        self.progress.connect(self.report, Qt.QueuedConnection)
        self.scanned.connect(self.review, Qt.QueuedConnection)
        self.deleted.connect(self.complete, Qt.QueuedConnection)
        self.finished.connect(self.release)
        queue.cleaning = True
        self.scan(None)

    def reject(self):
        if self.working:
            if not self.deleting:
                self.cancel.set()
                self.status.setText("正在停止检查…")
            return
        super().reject()

    def release(self):
        self.queue.cleaning = False

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择保存过资源压缩包的文件夹")
        if path:
            self.scan(Path(path))

    def working_state(self, busy):
        self.working = busy
        for widget in (self.default, self.other, self.list):
            widget.setEnabled(not busy)
        self.toggle.setEnabled(not busy and self.list.topLevelItemCount() > 0)
        self.remove.setEnabled(False)
        self.close_button.setEnabled(not self.deleting)
        self.close_button.setText("取消检查" if busy and not self.deleting else "关闭")
        self.bar.setRange(0, 0)
        self.bar.setVisible(busy)
        self.details.setVisible(not busy and bool(self.failures))

    def cancelled(self):
        return self.cancel.is_set() or self.queue.cancelled.is_set()

    def scan(self, directory):
        self.failures = []
        self.list.clear()
        self.working_state(True)
        self.location.setText(f"当前文件夹  {directory}（不含子文件夹）" if directory else
                              "检查资源文件夹和已记录的导入文件。其他位置的 ZIP 需要手动勾选。")
        self.status.setText("正在核对压缩包和已安装资源…")

        def run():
            try:
                result = bundles.find_installed_archives(
                    directory, progress=self.progress.emit, cancelled=self.cancelled)
            except Exception as error:
                result = bundles.BundleResult(failures=[str(error)])
            if not self.queue.cancelled.is_set():
                self.scanned.emit(result)

        QThreadPool.globalInstance().start(run)

    @Slot(int, int)
    def report(self, done, total):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.status.setText(f"正在核对压缩包和已安装资源  {done} / {total}")

    @Slot(object)
    def review(self, result):
        self.failures = result.failures
        if self.cancelled() or result.cancelled:
            self.working = False
            self.reject()
            return
        inbox = pack_directory().absolute()
        with QSignalBlocker(self.list):
            for archive in sorted(result.removable, key=lambda item: -item.size):
                path = archive.path
                row = QTreeWidgetItem(self.list, [path.name, _size(archive.size), str(path.parent)])
                row.setData(0, Qt.UserRole, archive)
                row.setCheckState(0, Qt.Checked if path.parent == inbox else Qt.Unchecked)
                for column in range(3):
                    row.setToolTip(column, str(path))
        self.working_state(False)
        self.refresh_selection()

    def selected(self):
        return tuple(self.list.topLevelItem(i).data(0, Qt.UserRole)
                     for i in range(self.list.topLevelItemCount())
                     if self.list.topLevelItem(i).checkState(0) == Qt.Checked)

    def toggle_all(self):
        count = self.list.topLevelItemCount()
        state = Qt.Unchecked if len(self.selected()) == count else Qt.Checked
        with QSignalBlocker(self.list):
            for i in range(count):
                self.list.topLevelItem(i).setCheckState(0, state)
        self.refresh_selection()

    def refresh_selection(self):
        selected = self.selected()
        total = self.list.topLevelItemCount()
        self.toggle.setText("取消全选" if selected and len(selected) == total else "全选")
        self.remove.setEnabled(bool(selected) and not self.working)
        if not total:
            self.status.setText("没有找到可以安全清理的压缩包。")
        elif not selected:
            self.status.setText(f"找到 {total} 个可清理的压缩包，请勾选要删除的文件。")
        else:
            size = _size(sum(item.size for item in selected))
            self.status.setText(f"已选 {len(selected)} / {total} 个压缩包，预计释放 {size}")

    def show_failures(self):
        box = QMessageBox(self)
        box.setWindowTitle("已保留的压缩包")
        box.setTextFormat(Qt.PlainText)
        box.setText("以下文件或记录未通过检查，已保留。")
        box.setDetailedText("\n".join(self.failures))
        box.exec()

    def confirm(self):
        files = self.selected()
        if not files or self.working:
            return
        size = _size(sum(item.size for item in files))
        if QMessageBox.question(self, "确认清理", f"永久删除所选的 {len(files)} 个压缩包，释放约 {size}？"
                                "\n这些文件不会进入回收站。已安装的资源和个人布置会保留。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.deleting = files
        self.working_state(True)
        self.status.setText("正在复核并删除所选压缩包…")

        def run():
            try:
                failures = bundles.delete_verified_archives(files, cancelled=self.cancelled)
            except Exception as error:
                failures = [str(error)]
            if not self.queue.cancelled.is_set():
                self.deleted.emit(failures)

        QThreadPool.globalInstance().start(run)

    @Slot(object)
    def complete(self, failures):
        files, self.deleting = self.deleting, ()
        if failures:
            self.list.clear()
            self.failures = failures
        else:
            for i in reversed(range(self.list.topLevelItemCount())):
                if self.list.topLevelItem(i).checkState(0) == Qt.Checked:
                    self.list.takeTopLevelItem(i)
        self.working_state(False)
        self.refresh_selection()
        if failures:
            self.status.setText("部分文件未能清理，请查看保留原因或重新检查。")
        else:
            self.status.setText(f"已删除 {len(files)} 个压缩包，共 {_size(sum(item.size for item in files))}。")
