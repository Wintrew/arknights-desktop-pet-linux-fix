"""Check a finished pack with an existing desktop-pet build, without starting the app."""

import argparse
from contextlib import ExitStack, closing
from inspect import signature
from math import ceil, isfinite
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from motion import BPM, HIP, SOLE, STRIDE
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

try:
    from PIL import Image
except ImportError:
    Image = None


def load(base, clip):
    from deskpet.animation import rig
    from deskpet.animation.roster import ROSTER, Character, Gait, Sole, limb

    gait = Gait(1, .25, STRIDE, 0., Sole(-HIP, 0., -SOLE, 0.), Sole(HIP, 0., -SOLE, 0.),
                keep_authored_pose=True)
    profile = Character(base.name, gait, limb("L"), limb("R"), walk=clip, idle="Relax")
    label = f"preview-{base.name}"
    with patch.dict(ROSTER, {label: profile}), patch.object(rig, "role_asset_root", return_value=base.parent):
        return rig.Rig(label)


def sample(rig, dt, **options):
    lift = rig.step(dt, 0, 0., 0., **options)
    if not all(map(isfinite, (*rig.support(), lift))) or rig.paint_rect().isEmpty():
        raise ValueError(f"{rig.name} has an invalid pose")
    if not any(rig.frame.constBits()[3::4]):
        raise ValueError(f"{rig.name} rendered an empty frame")


def check(base, rig):
    # One second per stride. The planted foot cancels the root's forward travel.
    error = 0.
    bounds = QRectF()
    for i in range(121):
        rig.step(1 / 120 if i else 0., 0, 0., 0., redraw=False)
        phase = (i % 120) / 120
        side = int(phase >= .5)
        foot = rig.sole_point(side)
        expected = ((2 * side - 1) * HIP + STRIDE * (.25 - phase + .5 * side)) * .5
        if not (isfinite(foot.x()) and isfinite(foot.y())):
            raise ValueError(f"{base.name} has non-finite sole coordinates")
        error = max(error, abs(foot.x() - expected), abs(foot.y()))
        if i % 5 == 0:
            rig.draw()
            bounds = bounds.united(rig.paint_rect())
    if error > .25 or abs(rig.walk_speed - STRIDE * .5) > .01:
        raise ValueError(f"{base.name} check gait calibration, foot error {error:.3f} px")

    rig.walk(False)
    sample(rig, .5)
    project = {"dance", "tracks", "footwork", "stage"} <= signature(rig.step).parameters.keys()
    if project:
        for beat, weights in ((.5, {"tracks": (0., 0., 1.)}),
                              (1.5, {"footwork": (0., 1.)}),
                              (4.5, {"stage": (0., 1., 0., 0., 0.)})):
            sample(rig, .05, dance=(beat, 1., 1., .65, 0., 0.), **weights)
    rig.walk(True)
    sample(rig, .4)
    if abs(rig.walk_phase() - .4) > .01:
        raise ValueError(f"{base.name} did not resume Move")

    # The native API binds two clips per instance. Bind Dance as the active clip.
    with closing(load(base, "Dance")) as dance:
        for beat in range(1, 9):
            sample(dance, 60 / BPM)
            if beat == 4 and not abs(dance.walk_phase() - .5) < .01:
                raise ValueError(f"{base.name} Dance does not match {BPM} BPM")
    print(f"{base.name}  Move/Relax/Move/Dance OK  foot error {error:.4f} px  "
          f"project steps {'OK' if project else 'skipped (API unavailable)'}")
    return bounds


def previews(out, rigs, boxes):
    top = min(box.top() for box in boxes)
    height = max(box.bottom() for box in boxes) - top
    width = sum(box.width() + 20 for box in boxes)
    canvas = QImage(ceil(width * 2), ceil(height * 2) + 40, QImage.Format_RGBA8888_Premultiplied)

    def draw(i, background):
        canvas.fill(background)
        with QPainter(canvas) as painter:
            painter.scale(2., 2.)
            painter.translate(10., 10. - top)
            for rig, box in zip(rigs, boxes):
                rig.set_walk_phase((.36 + i / 25) % 1.)
                sample(rig, 0.)
                painter.translate(-box.left(), 0.)
                rig.paint(painter)
                painter.translate(box.right() + 20, 0.)

    draw(0, Qt.transparent)
    if not canvas.save(str(out / "native-preview.png")):
        raise OSError("Could not write native-preview.png")
    if Image is None:
        print("Pillow unavailable, skipping walk.gif")
        return
    frames = []
    for i in range(25):
        draw(i, QColor("#f3f6fa"))
        frames.append(Image.frombytes("RGB", (canvas.width(), canvas.height()),
                                      bytes(canvas.constBits()), "raw", "RGBX"))
    frames[0].save(out / "walk.gif", save_all=True, append_images=frames[1:], duration=40, loop=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.out.resolve()
    binary = {"win32": "amiya.dll", "darwin": "libamiya.dylib"}.get(sys.platform, "libamiya.so")
    library = repo / "build" / binary
    if not library.is_file() or not (repo / "deskpet/animation/rig.py").is_file():
        parser.error(f"Expected the project and an existing native library at {library}")
    bases = sorted(p.parent / p.stem for p in out.glob("*/*.skel") if p.parent.name == p.stem)
    if len(bases) not in (1, 2):
        parser.error("Expected one or two <id>/<id>.skel files under --out")
    for base in bases:
        for extension in (".png", ".atlas", ".json"):
            if not base.with_suffix(extension).is_file():
                parser.error(f"Missing {base.with_suffix(extension)}")

    sys.path.insert(0, str(repo))
    from deskpet.animation import rig
    # Bypass the project's automatic rebuild path even if native sources are newer.
    with patch.object(rig, "library_path", return_value=library), ExitStack() as stack:
        rigs = [stack.enter_context(closing(load(base, "Move"))) for base in bases]
        boxes = [check(base, model) for base, model in zip(bases, rigs)]
        previews(out, rigs, boxes)


if __name__ == "__main__":
    main()
