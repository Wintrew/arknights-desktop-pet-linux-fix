"""Keep all active pets at a given frame rate on the same Qt wake-up."""
from concurrent.futures import ThreadPoolExecutor, wait
from functools import lru_cache
import logging
from logging.handlers import RotatingFileHandler
import math
from pathlib import Path
import sys
from time import perf_counter

from PySide6.QtCore import QMetaMethod, QObject, QStandardPaths, Qt, QTimer, Signal, qWarning

FRAME_RATES = (30, 45, 60, 90, 120)
DEFAULT_FRAME_RATE = 60


@lru_cache(maxsize=1)
def _render_log():
    data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    directory = Path(data) / "ArknightsDesktopPet"
    directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(directory / "render.log", maxBytes=256*1024, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger = logging.Logger("deskpet.render")
    logger.addHandler(handler)
    return logger


def log_render_error(pet, stage, error):
    """窗口版没有终端，保留本机最近的渲染异常用于排查。"""
    display = pet.gpu_display
    backend = display.backend if display and display.available else "QWidget"
    try:
        _render_log().error("%s %s %s %s %s: %s", pet.rig.name, pet.rig.outfit, pet.mode, backend, stage,
                            error, exc_info=error if isinstance(error, Exception) else None)
    except OSError as failure:
        qWarning(f"无法记录绘制异常：{failure}")


@lru_cache(maxsize=1)
def _pose_workers():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix="pet-pose")


class FrameClock(QTimer):
    """同帧更新所有角色，让 Qt 一次处理各个窗口的重绘请求。"""

    frame = Signal()

    def __init__(self, fps):
        super().__init__()
        self.fps = fps
        self.setTimerType(Qt.PreciseTimer)
        self.setSingleShot(True)
        self.timeout.connect(self._advance)
        self.frame_time = None
        self.pending_draws = None
        self.pending_layers = None

    def start(self):
        """从当前时刻重新计时，丢弃暂停前的帧时间。"""
        self._deadline = perf_counter() + 1. / self.fps
        super().start(math.ceil(1000 / self.fps))

    def _advance(self):
        """累加精确帧间隔，抵消整数毫秒舍入误差，长时间停顿后不补帧。"""
        if not self.isSignalConnected(QMetaMethod.fromSignal(self.frame)):
            return
        now = perf_counter()
        period = 1. / self.fps
        if now - self._deadline > period / 2:
            self._deadline = now
        self._deadline += period
        # 在绘制前预约下一帧，把所有角色的绘制耗时计入帧间隔。
        super().start(math.ceil((self._deadline - now) * 1000))
        # A recovering actor may already draw during frame.emit(). Wait for
        # both serial and parallel submissions before composing shared layers.
        previous_layers = self.pending_layers
        layers = self.pending_layers = {}
        try:
            self._render_actors(now)
        finally:
            self.pending_layers = previous_layers
        for compose, timer in layers.items():
            timer.finish_frame(None, compose)
        if sys.platform == "win32" and self._deadline <= perf_counter() and self.isActive():
            # An overdue precise timer can run again before Windows input and paint events.
            # Give those events a turn when animation work has already consumed the budget.
            super().start(2)

    def _render_actors(self, now):
        previous, previous_time = self.pending_draws, self.frame_time
        draws = self.pending_draws = []
        self.frame_time = now
        try:
            self.frame.emit()
        finally:
            self.pending_draws, self.frame_time = previous, previous_time
        if len(draws) > 1:
            # Each job owns a different Spine model and QImage. QWidget and
            # Qt Quick access stays on this thread after all jobs have joined.
            jobs = [_pose_workers().submit(draw) for _, draw, _ in draws]
            wait(jobs)
            for job, (timer, _, present) in zip(jobs, draws):
                timer.finish_frame(job.result, present, worker=True)
        elif draws:
            timer, draw, present = draws[0]
            timer.finish_frame(draw, present)


@lru_cache(maxsize=len(FRAME_RATES))
def _clock(fps):
    """每档只创建一个时钟，无订阅时在下一次唤醒自动停表。"""
    return FrameClock(fps)


class FrameTimer(QObject):
    """每个角色可独立暂停、离场和恢复，时钟不保留对角色的强引用。"""

    timeout = Signal()
    render_failed = Signal(str, object, int)

    def __init__(self, parent):
        super().__init__(parent)
        saved = str(parent.settings.value("frameRate", DEFAULT_FRAME_RATE))
        self.frame_rate = next((fps for fps in FRAME_RATES if str(fps) == saved), DEFAULT_FRAME_RATE)
        self._clock = None
        self._serial_until = 0.
        self._failures = 0
        self._failure_stage = None

    def set_frame_rate(self, fps):
        """切换帧率时保留暂停状态，避免唤醒已出访的角色。"""
        if not isinstance(fps, int) or fps not in FRAME_RATES:
            raise ValueError(f"不支持的帧率：{fps}")
        if fps == self.frame_rate:
            return
        active = self.isActive()
        self.stop()
        self.frame_rate = fps
        if active:
            self.start()

    def isActive(self):
        return self._clock is not None

    def frame_delta(self, fallback):
        """用本次唤醒的高精度时间推进动画，直接调用 tick 时沿用调用方的时间差。"""
        # On Windows with Python 3.12, monotonic() advances in 15.625 ms steps.
        # Sample once per wake-up so earlier pets' work cannot skew later pets.
        if self._clock is None:
            return fallback
        now = self._clock.frame_time
        if now is None:
            self._last_frame_time = perf_counter()
            return fallback
        elapsed = now - self._last_frame_time
        self._last_frame_time = now
        return elapsed

    def render(self, draw, present, *, immediate=False):
        """批量绘制失败后，短时间内仅让这个角色在主线程绘制。"""
        pending = self._clock.pending_draws if self._clock else None
        if pending is not None and not immediate and (not self._serial_until or perf_counter() >= self._serial_until):
            pending.append((self, draw, present))
        else:
            self.finish_frame(draw, present)

    def compose(self, callback):
        """合并同一批角色的共享图层，单独重绘或离场时立即刷新。"""
        layers = self._clock.pending_layers if self._clock else None
        if layers is None:
            callback()
        else:
            layers.setdefault(callback, self)

    def finish_frame(self, draw, present, *, worker=False):
        """在主线程检查绘制结果，只提交完整帧。"""
        stage = "draw"
        try:
            if draw is not None:
                draw()
            stage = "present"
            present()
        except Exception as error:
            if worker and stage == "draw":
                self._serial_until = perf_counter()+10.
            if self._failure_stage != stage:
                self._failure_stage = stage
                self._failures = 0
            self._failures += 1
            self.render_failed.emit("worker" if worker and stage == "draw" else stage, error, self._failures)
            if self._failures == 1:
                sys.excepthook(*sys.exc_info())
        else:
            if self._failures:
                # A successful sprite is not a successful frame until the
                # shared layer has also presented. Keep its retry counter.
                layers = self._clock.pending_layers if self._clock else None
                if not layers or self not in layers.values():
                    self._failures = 0

    def start(self):
        if self._clock is None:
            self._last_frame_time = perf_counter()
            self._clock = _clock(self.frame_rate)
            self._clock.frame.connect(self.timeout)
        if not self._clock.isActive():
            self._clock.start()

    def stop(self):
        if self._clock is not None:
            self._clock.frame.disconnect(self.timeout)
            self._clock = None
