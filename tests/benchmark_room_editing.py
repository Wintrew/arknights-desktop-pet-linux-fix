"""Time the first and subsequent drag previews in two rooms, without changing user settings.

Set ARKNIGHTS_ROOM_PACKS to the local v1 ZIP directory. Run this script with
the same --width and --samples for each checkout. Times include the selection
overlay but not the OS compositor, input events, or character animation.
"""
import argparse
import json
import math
import os
from pathlib import Path
from random import Random
import statistics
import sys
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deskpet import ROOT
from deskpet.rooms import scene, store


def positions(layout, index, width):
    """Choose the same mix of clear and blocked grid cells in each run."""
    item = layout["items"][index]
    w, d = scene._footprint(scene._metadata(item), item["dir"])
    cols, rows = scene._dimensions(layout)
    old = scene._scale(item["y"]+d/2, rows)
    initial = (item["x"]+w/2-cols/2)*old
    targets = {False: [], True: []}
    for y in range(rows-d+1):
        scale = scene._scale(y+d/2, rows)
        dy = width*scene.SPAN*(scene._distance(old)-scene._distance(scale))
        for x in range(cols-w+1):
            if (x, y) == (item["x"], item["y"]):
                continue
            dx = width*scene.NEAR/cols*((x+w/2-cols/2)*scale-initial)
            _, error = scene._drag_position(layout, index, dx, dy, width)
            targets[bool(error)].append((dx, dy))
    rng = Random(617)
    for points in targets.values():
        rng.shuffle(points)
    return targets


def summarize(samples):
    return {"p50_ms": round(statistics.median(samples), 3),
            "p95_ms": round(sorted(samples)[math.ceil(.95*len(samples))-1], 3)}


def measure(theme, index, width, samples):
    layout = scene.default_layout(theme)
    frame = scene.render(layout, width)
    overlay = QImage(frame.image.size(), QImage.Format_RGBA8888_Premultiplied)
    result = {}
    for blocked, points in positions(layout, index, width).items():
        drag = scene.Drag(layout, frame, index)
        times = []
        for i in range(samples+1):
            dx, dy = points[i % len(points)]
            start = perf_counter_ns()
            reason = drag.update(dx, dy, width, width)
            overlay.fill(0)
            painter = QPainter(overlay)
            scene.paint_selection(painter, drag.frame, index, QRectF(overlay.rect()))
            painter.end()
            times.append((perf_counter_ns()-start)/1e6)
            if bool(reason) != blocked:
                raise AssertionError("Unexpected conflict state")
        drag.finish()
        # A gesture may prepare a background on its first changed cell.
        result["blocked" if blocked else "clear"] = dict(first_ms=round(times[0], 3), **summarize(times[1:]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--samples", type=int, default=40)
    parser.add_argument("--packs", type=Path, default=Path(os.getenv("ARKNIGHTS_ROOM_PACKS", ROOT/"room-packs/v1")))
    args = parser.parse_args()
    if args.samples < 2 or not 1 <= args.width <= 3072:
        parser.error("Use at least two samples and a width from 1 to 3072")
    app = QApplication.instance() or QApplication([])
    source = args.packs/"v1" if (args.packs/"v1").is_dir() else args.packs
    with tempfile.TemporaryDirectory() as tmp, patch.object(store, "data_directory", return_value=Path(tmp)):
        for theme, index in (("furni_set_s1_01", 7), ("furniM_set_amiya", 0)):
            store.install(theme, source=source/(theme+".zip"))
            result = measure(theme, index, args.width, args.samples)
            print(json.dumps(dict(theme=theme, width=args.width, samples=args.samples,
                                  platform=app.platformName(), **result)))


if __name__ == "__main__":
    main()
