"""Launch the optional tracker and deliver its newest pose to Qt."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QProcessEnvironment, QTimer, Signal

from deskpet import ROOT
from deskpet.mocap.frame import MotionFrame


MODELS = ("pose_landmarker_lite.task", "face_landmarker.task", "hand_landmarker.task")


@dataclass(frozen=True)
class Camera:
    """An index is meaningful only within the backend that returned it."""
    name: str
    index: int
    backend: int


def _cameras(output):
    data = json.loads(output)
    if not isinstance(data, dict) or not isinstance(data.get("cameras"), list):
        raise ValueError("Missing camera list")
    devices = []
    for entry in data["cameras"]:
        if (not isinstance(entry, dict) or not isinstance(entry.get("name"), str)
                or not entry["name"].strip() or "\0" in entry["name"]
                or type(entry.get("index")) is not int or entry["index"] < 0
                or type(entry.get("backend")) is not int or entry["backend"] <= 0):
            raise ValueError("Invalid camera entry")
        devices.append(Camera(entry["name"], entry["index"], entry["backend"]))
    return devices


def _tracker():
    """Keep the tracker separate from the main PyInstaller environment."""
    frozen = getattr(sys, "frozen", False)
    root = Path(sys.executable).parent if frozen else ROOT
    package = root / "ArknightsMotion"
    exe = package / "ArknightsMotion.exe"
    if exe.is_file() or frozen:
        return exe, [], package / "models"
    python = ROOT / "build/mocap-venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return (Path(os.getenv("DESKPET_MOCAP_PYTHON", python)),
            ["-B", str(Path(__file__).with_name("worker.py"))],
            Path(os.getenv("DESKPET_MOCAP_MODELS", ROOT / "build/mocap-models")))


class MotionCapture(QObject):
    """No camera or ML libraries load in the desktop process."""

    frame = Signal(object)
    error = Signal(str)
    stopped = Signal()
    cameras = Signal(list, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._listing = None
        self._stopping = False
        self._restart = None
        self._quitting = False
        self._timeout = QTimer(self, singleShot=True)
        self._timeout.timeout.connect(self._timed_out)
        app = QCoreApplication.instance()
        if app:
            app.aboutToQuit.connect(self.shutdown)

    @staticmethod
    def availability():
        exe, _, folder = _tracker()
        if not exe.is_file():
            if getattr(sys, "frozen", False):
                return "未安装动捕组件。将 ArknightsMotion 文件夹解压到桌宠程序旁。"
            return "未安装动捕组件。请按开发说明准备 build/mocap-venv 和动捕模型。"
        if not all((folder / name).is_file() for name in MODELS):
            return "动捕模型不完整，请重新安装动捕组件。"
        return ""

    def _child(self):
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        process.setProcessEnvironment(env)
        process.setStandardErrorFile(QProcess.nullDevice())
        return process

    def list_cameras(self):
        """Ask the optional component for device metadata without opening a camera."""
        if self._listing is not None or self._quitting:
            return
        exe, args, _ = _tracker()
        if not exe.is_file():
            self.cameras.emit([], self.availability())
            return
        process = self._listing = self._child()
        process.finished.connect(self._listed)
        process.errorOccurred.connect(self._list_error)
        QTimer.singleShot(10000, process, process.kill)
        process.start(str(exe), [*args, "--list-cameras"])

    def _list_error(self, failure):
        if failure == QProcess.FailedToStart:
            self._listed(-1)

    def _listed(self, exit_code):
        process = self._listing
        if process is None:
            return
        self._listing = None
        process.deleteLater()
        try:
            devices = _cameras(bytes(process.readAllStandardOutput())) if exit_code == 0 else None
        except ValueError:
            devices = None
        if devices is None:
            self.cameras.emit([], "无法读取设备列表。请点「刷新」或更新动捕组件，也可以尝试默认摄像头。")
        else:
            self.cameras.emit(devices, "" if devices else "未发现摄像头。请连接设备后点「刷新」。")

    def cancel_listing(self):
        process, self._listing = self._listing, None
        if process:
            process.kill()
            process.waitForFinished(700)
            process.deleteLater()

    def start(self, camera=0, mirror=True):
        if self._quitting:
            return False
        if self._process is not None:
            if self._stopping:
                # Wait for the old camera handle to close, and keep only the
                # last request when cycling quickly between modes.
                self._restart = (camera, mirror)
            return self._stopping
        message = self.availability()
        if message:
            self.error.emit(message)
            return False
        exe, args, folder = _tracker()
        if isinstance(camera, Camera):
            args.extend(["--camera", str(camera.index), "--backend", str(camera.backend),
                         "--camera-name=" + camera.name])
        else:
            args.extend(["--camera", str(camera)])
        args.extend(["--models", str(folder)])
        if not mirror:
            args.append("--no-mirror")
        process = self._child()
        self._process = process
        self._stopping = False
        process.readyReadStandardOutput.connect(self._read)
        process.errorOccurred.connect(self._failed)
        process.finished.connect(self._finished)
        self._timeout.start(30000)
        process.start(str(exe), args)
        return True

    def _read(self):
        process = self._process
        if process is None or self._stopping:
            return
        latest = None
        while process.canReadLine():
            latest = bytes(process.readLine())
        if latest is None:
            return
        try:
            data = json.loads(latest)
            if isinstance(data, dict) and isinstance(data.get("error"), str):
                self.stop()
                self.error.emit(data["error"])
                return
            frame = MotionFrame.from_dict(data)
        except (ValueError, OverflowError):
            self.stop()
            self.error.emit("动捕组件返回了无法识别的数据，请检查组件版本。")
            return
        self._timeout.start(5000)
        self.frame.emit(frame)

    def _timed_out(self):
        self.stop()
        self.error.emit("动捕组件长时间没有响应，请检查摄像头后重试。")

    def _failed(self, failure):
        if failure == QProcess.FailedToStart:
            self._finished()

    def _finished(self):
        if self._process is None:
            return
        self._read()
        unexpected = not self._stopping
        self._timeout.stop()
        self._process.deleteLater()
        self._process = None
        if self._restart is not None:
            restart, self._restart = self._restart, None
            if self.start(*restart):
                return
        if unexpected:
            self.error.emit("动捕组件启动失败或意外退出，请检查组件及摄像头。")
        self.stopped.emit()

    def stop(self):
        self._restart = None
        process = self._process
        if process is None or self._stopping:
            return
        self._stopping = True
        self._timeout.stop()
        # EOF also stops capture if the desktop process disappears.
        process.closeWriteChannel()
        if process.state() != QProcess.NotRunning:
            QTimer.singleShot(1200, process, process.kill)

    def shutdown(self):
        """Final application teardown cannot rely on the Qt event loop."""
        self._quitting = True
        self.cancel_listing()
        self.stop()
        process = self._process
        if process is not None and process.state() != QProcess.NotRunning:
            if not process.waitForFinished(700) and process.state() != QProcess.NotRunning:
                process.kill()
                process.waitForFinished(1200)
