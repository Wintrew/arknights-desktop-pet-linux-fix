"""Measure Qt walk animation and physical-pixel silhouette accuracy.

Run the same script twice with --root pointing at each source checkout. Use
the same display, Python, Qt, role list, size and QT_SCALE_FACTOR both times.
For example: python tests/benchmark_rendering.py --root . --roles 阿米娅 缪尔赛思
The paint intervals are Qt paint completions, not compositor presentation times.
"""
import argparse
import ctypes
import json
import math
from pathlib import Path
import platform
import statistics
import sys
from threading import Event
import time
from types import SimpleNamespace

from PySide6.QtCore import QPointF, QTimer, Qt, qVersion
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication


def edge_error(pet, density):
    """Compare the final walk image against area coverage at 4x the target DPR."""
    rig = pet.rig
    actual = pet.frame
    ratio = actual.devicePixelRatio()
    side = max(actual.width(), actual.height()) * 4
    high = QImage(side, side, QImage.Format_RGBA8888_Premultiplied)
    pixels = ctypes.addressof(ctypes.c_ubyte.from_buffer(high.bits()))
    rig.api.model_draw(rig.handle, pixels, side, rig.texture, rig.width, rig.height,
                       rig.scale * ratio * 4 / density,
                       pet.origin.x() * ratio * 4, pet.origin.y() * ratio * 4)
    reference = high.scaled(side // 4, side // 4, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    reference = reference.copy(0, 0, actual.width(), actual.height())
    alpha = bytes(reference.constBits())[3::4]
    rgba = actual.convertToFormat(reference.format())
    result = bytes(rgba.constBits())[3::4]
    # Use a reference-defined band around the 50%-coverage silhouette. A lost
    # or overly sharp edge remains in the sample even if the candidate is blank.
    width = actual.width()
    total = count = 0
    for y in range(1, actual.height() - 1):
        for x in range(1, width - 1):
            i = y * width + x
            inside = alpha[i] >= 128
            if ((alpha[i - 1] >= 128) != inside or (alpha[i + 1] >= 128) != inside
                    or (alpha[i - width] >= 128) != inside or (alpha[i + width] >= 128) != inside):
                total += abs(result[i] - alpha[i])
                count += 1
    if not count:
        raise RuntimeError("Empty reference silhouette")
    return total, count


def times_ms(values):
    if len(values) < 2:
        raise RuntimeError("Too few animation samples. Check that the display is available.")
    ordered = sorted(values)
    return {"samples": len(values), "p50_ms": round(statistics.median(values), 3),
            "p95_ms": round(ordered[math.ceil(.95 * len(values)) - 1], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    roles = parser.add_mutually_exclusive_group()
    roles.add_argument("--roles", nargs="+")
    roles.add_argument("--pair", action="store_true", help="Measure Muelsyse and Ho'olheyak together")
    parser.add_argument("--size", type=int, choices=(60, 80, 100), default=100)
    parser.add_argument("--seconds", type=int, default=5)
    parser.add_argument("--motion", choices=("walk", "rear"), default="walk")
    args = parser.parse_args()
    args.roles = args.roles or (["缪尔赛思", "霍尔海雅"] if args.pair else ["阿米娅"])
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    sys.path.insert(0, str(args.root.resolve()))
    import pet as pet_module
    # Read these from the selected checkout, including pre-package baselines.
    Rhythm, DENSITY, ROSTER = pet_module.Rhythm, pet_module.DENSITY, pet_module.ROSTER

    if any(name not in ROSTER or ROSTER[name].motion_asset for name in args.roles):
        parser.error("--roles must be Spine characters with an atlas")

    class MeasuredPet(pet_module.Amiya):
        def tick(self):
            started = time.perf_counter_ns()
            super().tick()
            elapsed = (time.perf_counter_ns() - started) / 1e6
            rear = self.rig.rear_pose
            self.tick_samples.append((started, elapsed, bool(rear and rear[2] == .5)))

        def paintEvent(self, event):
            super().paintEvent(event)
            self.paint_samples.append(time.perf_counter_ns())

    app = QApplication([])
    area = app.primaryScreen().availableGeometry()
    # Exercise normal hit testing with a fixed cursor outside the pets.
    pet_module.QCursor = SimpleNamespace(pos=lambda: area.topLeft())
    pets = []
    results = []
    try:
        for index, role in enumerate(args.roles):
            pet = MeasuredPet(role=role, size=args.size)
            pets.append(pet)
            pet.timer.stop()
            pet.tick_samples = []
            pet.paint_samples = []
            pet.next_rest = math.inf
            pet.rig.walk(True)
            pet.root = QPointF(area.left() + (index + 1) * area.width() / (len(args.roles) + 1),
                               area.bottom() - 8)
            pet.show()
            app.processEvents()
            error = pixels = 0
            for offset in (0., .25, .5):
                pet.root += QPointF(offset, 0)
                pet.rig.step(.125, pet.side, 0., 0.)
                pet.redraw()
                delta, count = edge_error(pet, DENSITY)
                error += delta
                pixels += count
            results.append({"role": role, "dpr": pet.devicePixelRatioF(), "edge_pixels": pixels,
                            "edge_alpha_mae_0_to_255": round(error / pixels, 3)})
            if index:
                pet.owner = "访客"

        rhythm = Rhythm(audible=math.inf, origin=time.monotonic(), period=.5, locked=True, energy=.8)
        for pet in pets:
            if args.motion == "rear":
                pet.music = SimpleNamespace(state=rhythm, stop_event=Event(), error="")
                pet.dance_choice = "背身踏拍"
            pet.last_time = time.monotonic()
            pet.timer.start()
        start = time.perf_counter_ns() + 1_000_000_000
        end = start + args.seconds * 1_000_000_000
        deadline = QTimer()
        deadline.setTimerType(Qt.PreciseTimer)
        deadline.setSingleShot(True)
        deadline.timeout.connect(app.quit)
        deadline.start((args.seconds + 1) * 1000)
        app.exec()
        for pet, result in zip(pets, results):
            paints = [t for t in pet.paint_samples if start <= t <= end]
            gaps = [(b - a) / 1e6 for a, b in zip(paints, paints[1:])]
            ticks = [(ms, rear) for t, ms, rear in pet.tick_samples if start <= t <= end]
            result["tick_work"] = times_ms([ms for ms, _ in ticks])
            if args.motion == "rear":
                result["fully_rear_tick_work"] = times_ms([ms for ms, rear in ticks if rear])
            result["paint_interval"] = times_ms(gaps)
            result["paints_per_second"] = round(1000 / statistics.mean(gaps), 2)
            result["paint_gaps_over_25ms"] = sum(ms > 25 for ms in gaps)
        print(json.dumps({"system": platform.platform(), "qt": qVersion(), "qpa": app.platformName(),
                          "size_percent": args.size, "seconds": args.seconds, "motion": args.motion,
                          "pets": results}))
    finally:
        for pet in pets:
            pet.timer.stop()
            pet.close()
            pet.rig.close()


if __name__ == "__main__":
    main()
