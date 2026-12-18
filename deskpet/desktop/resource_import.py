"""One offline import queue for startup and both resource pickers."""
from threading import Event

from PySide6.QtCore import QFileSystemWatcher, QObject, QThreadPool, QTimer, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication, QMessageBox

from deskpet import resource_bundles as bundles
from deskpet.animation import role_assets


def imports():
    app = QApplication.instance()
    if not hasattr(app, "_resource_import"):
        app._resource_import = ResourceImport(app)
    return app._resource_import


def summary(result):
    text = f"已导入 {result.operators} 个干员包、{result.rooms} 套宿舍"
    if result.failures:
        text += f"，{len(result.failures)} 项失败。{result.failures[0]}"
    elif result.cancelled:
        text += "，已停止后续安装"
    elif not result.installed:
        text = "资源已刷新，没有缺少的本地资源包"
    return text


class ResourceImport(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    _completed = Signal(object)
    _cleaned = Signal(object)

    def __init__(self, app):
        super().__init__(app)
        self.busy = False
        self.cleaning = False
        self.cancelled = Event()
        self._completed.connect(self._finish, Qt.QueuedConnection)
        self._cleaned.connect(self._after_cleanup, Qt.QueuedConnection)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self._check_copy)
        self.previous = None
        self.observed = {}
        self.watch = None
        self.prompt = None
        app.aboutToQuit.connect(self.cancelled.set)

    def start_watching(self):
        directory = role_assets.pack_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            return  # The pickers also offer a manual retry and an error message.
        self.watch = QFileSystemWatcher([str(directory)], self)
        self.watch.directoryChanged.connect(self._queue_scan)
        QTimer.singleShot(0, self.scan)

    @Slot()
    def _queue_scan(self):
        self.debounce.start(900)

    @staticmethod
    def _snapshot():
        try:
            return {a.path: (a.size, a.mtime_ns) for a in bundles.inbox_archives()}
        except OSError:
            return {}

    def _check_copy(self):
        # Windows may notify us when a copy begins, before its ZIP is readable.
        if self.busy or self.cleaning or self.prompt:
            self._queue_scan()
            return
        current = self._snapshot()
        if all(self.observed.get(p) == stamp for p, stamp in current.items()):
            self.observed = current
            return
        if current != self.previous:
            self.previous = current
            self._queue_scan()
        elif current:
            self.scan()

    def scan(self, source=None):
        if self.busy or self.cleaning or self.prompt or self.cancelled.is_set():
            return False
        if source is None:
            self.observed = self._snapshot()
            if not self.observed or not bundles.has_bundles():
                return False
        self.busy = True
        self.progress.emit(0, 0)

        def run():
            try:
                result = bundles.install_bundles(source, progress=self.progress.emit,
                                                  cancelled=self.cancelled.is_set)
                if source is not None and result.removable and not result.cancelled:
                    bundles.remember_external_archives(result.removable)
            except Exception as error:
                result = bundles.BundleResult(failures=[str(error)])
            if not self.cancelled.is_set():
                self._completed.emit(result)

        QThreadPool.globalInstance().start(run)
        return True

    @Slot(object)
    def _finish(self, result):
        self.busy = False
        # Newly unpacked ZIPs also fire directoryChanged. Leave any other
        # arrivals pending, including a second bundle copied during this run.
        self.observed.update((item.path, (item.size, item.mtime_ns)) for item in result.removable)
        self.finished.emit(result)
        if result.cancelled or self.cancelled.is_set():
            return
        self.offer_cleanup(result)

    def offer_cleanup(self, result):
        files = tuple(result.removable)
        if self.cancelled.is_set() or result.cancelled or (not files and not result.failures):
            return
        parent = QApplication.activeModalWidget()
        if self.watch is None and not parent:
            return
        box = QMessageBox(parent)
        box.setWindowModality(Qt.ApplicationModal)
        self.prompt = box
        box.setWindowTitle("明日方舟桌宠 · 本地资源")
        box.setTextFormat(Qt.PlainText)
        box.setText(summary(result))
        details = list(result.failures)
        remove = None
        if files:
            size = sum(item.size for item in files)/1024**2
            box.setIcon(QMessageBox.Question)
            box.setInformativeText(f"删除已安装的 {len(files)} 个源压缩包，释放约 {size:.1f} MiB？"
                                   "\n已安装的干员、宿舍和个人布置都会保留。可展开详情查看文件。")
            details.extend(str(item.path) for item in files)
            keep = box.addButton("保留压缩包", QMessageBox.RejectRole)
            remove = box.addButton("删除压缩包", QMessageBox.DestructiveRole)
            box.setDefaultButton(keep)
            box.setEscapeButton(keep)
        else:
            box.setIcon(QMessageBox.Warning)
            box.addButton(QMessageBox.Ok)
        box.setDetailedText("\n".join(details))

        def clean():
            try:
                failures = bundles.delete_verified_archives(files, cancelled=self.cancelled.is_set)
            except Exception as error:
                failures = [str(error)]
            self._cleaned.emit(failures)

        def decide(_):
            self.prompt = None
            if remove is not None and box.clickedButton() is remove and not self.cancelled.is_set():
                self.cleaning = True
                QThreadPool.globalInstance().start(clean)
            box.deleteLater()

        box.finished.connect(decide)
        box.show()

    @Slot(object)
    def _after_cleanup(self, failures):
        self.cleaning = False
        if failures and not self.cancelled.is_set():
            QMessageBox.warning(QApplication.activeModalWidget(), "部分压缩包已保留", "\n".join(failures[:5]))
